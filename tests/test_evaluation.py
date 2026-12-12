import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "actor/local_qwen38/level1/evaluation"))
import evaluate as ev


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.site = ev.read_json(ROOT / "configs/site.example.json")

    def write(self, path, obj):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj))

    def capture(self, workspace, view, scores=None):
        path = workspace / "test_results/prototypes" / f"{view}_scores.json"
        self.write(path, scores)
        path.with_name(f"{view}_actual.png").write_bytes(b"png")

    def test_aggregation_counts_100_tasks_and_300_viewports_including_zero_deliveries(self):
        names = (ROOT / "configs/tasks_100.txt").read_text().splitlines()
        rows = []
        for index, name in enumerate(names):
            workspace = self.root / name
            if index < 98:
                for view in ev.VIEWPORTS:
                    self.capture(workspace, view, [{"score": 1}, {"score": 0.5}])
            status = "success" if index < 98 else "no_artifact" if index == 98 else "deployment_failed"
            rows.append(ev.project_row(workspace, {"status": status}, "timeout"))
        report = ev.save_report(self.root, rows, self.site["judge"]["visual"])
        self.assertEqual(report["denominator_projects"], 100)
        self.assertEqual(report["denominator_prototypes"], 300)
        self.assertEqual(report["evaluation_counts"], {"success": 98, "no_artifact": 1, "deployment_failed": 1})
        self.assertEqual(report["inference_counts"], {"timeout": 100})
        self.assertTrue(report["complete"])
        self.assertEqual(report["scores_0_to_100"]["visual_score"], 73.5)
        self.assertEqual(len((self.root / "scores.csv").read_text().splitlines()), 101)
        self.assertEqual(ev.read_json(self.root / "summary.json"), report)

    def test_errors_remain_separate_and_prevent_final_score(self):
        workspace = self.root / "broken"
        self.capture(workspace, "desktop", [{"score": True}])
        self.capture(workspace, "tablet", [{"score": 1}])
        row = ev.project_row(workspace, {"status": "success"}, "success")
        self.assertEqual(row["visual_judge_errors"], ["desktop"])
        self.assertEqual(row["screenshot_errors"], ["mobile"])
        self.assertEqual(ev.retry_action(row), "project")
        report = ev.aggregate([row])
        self.assertIsNone(report["scores_0_to_100"])
        self.assertAlmostEqual(report["provisional_scores_with_missing_as_zero"]["visual_score"], 100 / 3)

    def test_timed_out_delivery_retries_only_visual_gap_using_capture(self):
        source, output = self.root / "inference", self.root / "evaluation"
        name = "saskatoon"
        workspace = output / ev.RELATIVE / name
        original = source / ev.RELATIVE / name
        original.mkdir(parents=True)
        (original / "start.sh").touch()
        (original / "prototypes").mkdir()
        project = SimpleNamespace(name=name, path=self.root / "dataset")
        state = {name: {"status": "timeout"}}
        engine = SimpleNamespace(capture=AsyncMock(return_value={"status": "success"}),
                                 score=AsyncMock(), close=AsyncMock())

        async def capture(original_path, output_path, requested):
            self.assertEqual(original_path, original)
            self.assertEqual(set(requested), set(ev.VIEWPORTS))
            for view in requested:
                self.capture(output_path, view)
            return {"status": "success"}

        async def score(project_path, output_path, views):
            for view in views:
                if view != "mobile" or engine.score.await_count > 1:
                    self.capture(output_path, view, [{"score": 1}])

        engine.capture.side_effect = capture
        engine.score.side_effect = score

        def run(retry):
            return asyncio.run(ev.run_projects(source, output, [project], state,
                                               self.site["judge"]["visual"], self.site, retry))[0]

        with patch("runtime.make_engine", return_value=engine):
            self.assertEqual(run(False)["visual_judge_errors"], ["mobile"])
            self.assertEqual(run(False)["visual_judge_errors"], ["mobile"])
            self.assertEqual(run(True)["visual_judge_errors"], [])
        engine.capture.assert_awaited_once()
        self.assertEqual([list(call.args[-1]) for call in engine.score.await_args_list],
                         [list(ev.VIEWPORTS), ["mobile"]])
        self.assertEqual(ev.read_json(output / "_control/projects/saskatoon.json")["status"], "success")
        self.assertEqual(ev.aggregate([ev.project_row(workspace, {"status": "success"}, "timeout")])
                         ["scores_0_to_100"]["visual_score"], 100)

    def test_execution_error_retries_and_deployment_failure_is_terminal(self):
        source, output = self.root / "inference", self.root / "evaluation"
        project = SimpleNamespace(name="demo", path=self.root / "dataset")
        original = source / ev.RELATIVE / project.name
        (original / "prototypes").mkdir(parents=True)
        (original / "start.sh").touch()
        state = {project.name: {"status": "failed"}}
        engine = SimpleNamespace(capture=AsyncMock(side_effect=[
            {"status": "execution_error"}, {"status": "deployment_failed"}]),
            score=AsyncMock(), close=AsyncMock())
        options = self.site["judge"]["visual"]

        def run(retry):
            return asyncio.run(ev.run_projects(source, output, [project], state, options, self.site, retry))[0]

        with patch("runtime.make_engine", return_value=engine):
            self.assertFalse(ev.aggregate([run(False)])["complete"])
            self.assertTrue(ev.aggregate([run(True)])["complete"])
            self.assertEqual(run(True)["evaluation_status"], "deployment_failed")
        self.assertEqual(engine.capture.await_count, 2)
        engine.score.assert_not_awaited()

    def test_project_staging_error_does_not_abort_other_projects(self):
        source, output = self.root / "inference", self.root / "evaluation"
        projects = [SimpleNamespace(name=name, path=self.root / "dataset") for name in ("unreadable", "ok")]
        state = {project.name: {"status": "timeout"} for project in projects}
        for project in projects:
            original = source / ev.RELATIVE / project.name
            self.write(original / "test_results/generated.json", {})
            (original / "start.sh").touch()
        engine = SimpleNamespace(capture=AsyncMock(return_value={"status": "deployment_failed"}),
                                 score=AsyncMock(), close=AsyncMock())
        copy_workspace = ev.copy_workspace

        def copy(source, target):
            if source.name == "unreadable":
                raise PermissionError("fixture")
            copy_workspace(source, target)

        with patch("runtime.make_engine", return_value=engine), patch.object(ev, "copy_workspace", side_effect=copy):
            rows = asyncio.run(ev.run_projects(source, output, projects, state, self.site["judge"]["visual"],
                                               self.site, False))
        self.assertEqual(rows[0]["evaluation_status"], "execution_error")
        self.assertEqual(rows[0]["execution_stage"], "prepare_or_capture")
        self.assertEqual(rows[1]["evaluation_status"], "deployment_failed")
        self.assertEqual(ev.retry_action(rows[0]), "project")
        self.assertIsNone(ev.retry_action(rows[1]))

    def test_generated_scores_are_excluded_from_the_deployment_copy(self):
        original = self.root / "source"
        self.write(original / "app/script", {})
        (original / "app/bin").symlink_to("script")
        self.write(original / "test_results/generated.json", {})
        self.write(original / "evaluation_result.json", {})
        with ev.project_input(original, self.root) as staged:
            self.assertEqual(set(staged.iterdir()), {staged / "app"})
            self.assertEqual((staged / "app/bin").readlink(), Path("script"))

    def test_strict_full_set_denominator(self):
        with self.assertRaises(ValueError):
            ev.validate_totals([SimpleNamespace(name="only-one")])


class ResponsesJudgeTests(unittest.TestCase):
    def setUp(self):
        self.site = ev.read_json(ROOT / "configs/site.example.json")

    def test_key_aliases_and_actor_isolation(self):
        from openai_adapter import openai_key
        from shards import clean_env

        for name in ("OPENAI_API_KEY", "V2W_OPENAI_API_KEY"):
            with self.subTest(name=name), patch.dict(os.environ, {name: "fixture"}, clear=True):
                self.assertNotIn(name, clean_env())
                self.assertEqual(clean_env(scoring=True)[name], openai_key())
                self.assertNotIn("fixture", json.dumps(ev.judge_settings(self.site, True)))
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, "OPENAI_API_KEY"):
                ev.judge_settings(self.site, True)
            ev.judge_settings(self.site, False)

    def test_visual_responses_payload_and_incomplete_response(self):
        from openai_adapter import ResponsesAdapter
        visual = self.site["judge"]["visual"]
        client = AsyncMock()
        adapter = ResponsesAdapter(client, visual)
        completed = SimpleNamespace(status="completed", output_text='[{"score":1}]')
        client.responses.create.return_value = completed
        parts = [{"type": "text", "text": "compare"},
                 {"type": "image_url", "image_url": {"url": "data:image/png;base64,/9j/fixture"}},
                 {"type": "image_url", "image_url": {"url": "data:image/png;base64,iVBORfixture"}}]
        kwargs = dict(model=visual["model"], messages=[{"role": "user", "content": parts}], max_tokens=64000)
        result = asyncio.run(adapter.create(**kwargs))
        self.assertEqual(result.choices[0].message.content, completed.output_text)
        client.responses.create.assert_awaited_once_with(
            model="gpt-6-luna", input=[{"role": "user", "content": [
                {"type": "input_text", "text": "compare"},
                {"type": "input_image", "image_url": "data:image/jpeg;base64,/9j/fixture", "detail": "auto"},
                {"type": "input_image", "image_url": "data:image/png;base64,iVBORfixture", "detail": "auto"}]}],
            max_output_tokens=16384, reasoning={"effort": "low"}, store=False)
        completed.status = "incomplete"
        with self.assertRaisesRegex(ValueError, "incomplete"):
            asyncio.run(adapter.create(**kwargs))

    def test_runtime_scores_captured_image_pair_and_writes_components(self):
        from runtime import VisualEngine
        import base64

        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "dataset"
            workspace = Path(tmp) / "output"
            prototype = project / "prototypes/desktop.jpg"
            capture = workspace / "test_results/prototypes/desktop_actual.png"
            for image, data in ((prototype, b"prototype"), (capture, b"capture")):
                image.parent.mkdir(parents=True)
                image.write_bytes(data)
            scores = [{"score": 0.75}, {"score": 1.0}]
            scorer = SimpleNamespace(_encode_image=lambda p: base64.b64encode(p.read_bytes()).decode(),
                                     compare_prototype=AsyncMock(return_value=scores))
            engine = VisualEngine("unused", scorer)
            asyncio.run(engine.score(project, workspace, ["desktop"]))
            scorer.compare_prototype.assert_awaited_once_with("cHJvdG90eXBl", "Y2FwdHVyZQ==")
            self.assertEqual(ev.read_json(capture.with_name("desktop_scores.json")), scores)
            capture.unlink()
            with self.assertRaises(FileNotFoundError):
                asyncio.run(engine.score(project, workspace, ["desktop"]))

    def test_affinity_applies_to_sandbox_exec(self):
        from vision2web.core.utils import evaluation_command
        with patch.dict(os.environ, {"V2W_EVAL_CPU_LIST": "4,5,6,7"}):
            self.assertEqual(evaluation_command("bash", "-c", "bash start.sh"),
                             ["taskset", "-c", "4,5,6,7", "bash", "-c", "bash start.sh"])


if __name__ == "__main__":
    unittest.main()
