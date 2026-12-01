"""Exercise both L1 denominators with local score records, without a judge."""
import importlib.util
import asyncio
import json
import os
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

PORTABLE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('portable_eval', PORTABLE / 'evaluate.py')
evaluate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evaluate)


class EvaluationTests(unittest.TestCase):
    def test_official_judge_through_configured_https_endpoint(self):
        settings = {'judge_model': 'gemini-3-pro-preview',
                    'judge_base_url': 'https://judge.example.test/v1'}
        with patch.dict(os.environ, {'V2W_VISUAL_API_KEY': 'fixture'}, clear=True):
            values, options = evaluate.judge_settings(settings, required=True)
            self.assertEqual(values['V2W_VISUAL_MODEL'], 'gemini-3-pro-preview')
            self.assertEqual(values['V2W_VISUAL_API_KEY'], 'fixture')
            self.assertEqual(values['V2W_VISUAL_BASE_URL'], settings['judge_base_url'])
            self.assertEqual(options, {'api_style': 'chat_completions', 'max_tokens': 64000})
            with self.assertRaisesRegex(ValueError, 'HTTPS'):
                evaluate.judge_settings(dict(settings, judge_base_url='http://judge.example.test'), required=True)
            with self.assertRaisesRegex(ValueError, 'judge'):
                evaluate.judge_settings(dict(settings, judge_model='other-model'), required=True)
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'unrelated'}, clear=True):
            with self.assertRaisesRegex(ValueError, 'V2W_VISUAL_API_KEY'):
                evaluate.judge_settings(settings, required=True)

    def test_pre_inference_check_validates_dataset_without_key_or_container(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            task_file = root / 'tasks.txt'
            task_file.write_text('sample\n')
            project = root / 'datasets/webpage/sample'
            prototypes = project / 'prototypes'
            prototypes.mkdir(parents=True)
            views = {'desktop': (1920, 1080), 'tablet': (1024, 768), 'mobile': (375, 812)}
            workflows = []
            for name, (width, height) in views.items():
                (prototypes / f'{name}.jpg').touch()
                workflows.append({'resolution': {'width': width, 'height': height}, 'content': [],
                                  'prototype': {name: {'fullpage': True, 'idx': 0}}})
            (project / 'workflow.json').write_text(json.dumps(workflows))
            args = ['--tasks', str(task_file), '--input', str(root / 'inference'), '--check']
            result = StringIO()
            env = {'V2W_DATASETS_DIR': str(root / 'datasets')}
            with patch.dict(os.environ, env, clear=True), patch.object(evaluate, 'prepare_sandbox', side_effect=AssertionError):
                with redirect_stdout(result):
                    self.assertEqual(evaluate.main(args), 0)
                plan = json.loads(result.getvalue())
                self.assertEqual(plan['target_screenshots'], 3)
                self.assertTrue(plan['inference_not_started'])
                self.assertFalse(plan['ready'])
                self.assertFalse((root / 'inference').exists())
                (prototypes / 'mobile.jpg').unlink()
                with self.assertRaisesRegex(ValueError, 'screenshot'):
                    evaluate.main(args)

    def test_eligible_workspace_reaches_deployment_with_actor_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, output = root / 'inference', root / 'evaluation'
            relative = Path('webpage/claude_code/qwen-test')
            project = SimpleNamespace(name='deliverable')
            workspace = source / relative / project.name
            (workspace / 'prototypes').mkdir(parents=True)
            (workspace / 'start.sh').touch()
            (workspace / 'test_results').mkdir()
            (workspace / 'evaluation_result.json').write_text('{"status":"success"}')
            engine = SimpleNamespace(evaluate_single_project=AsyncMock(),
                                     visual_scorer=SimpleNamespace(client=AsyncMock()))
            state = {project.name: {'status': 'timeout'}}
            asyncio.run(evaluate.legacy.evaluate(output, source, [project], state, engine, relative))
            result, selected = engine.evaluate_single_project.await_args.args
            self.assertIs(selected, project)
            self.assertEqual(result['model'], 'qwen-test')
            self.assertFalse((result['workspace'] / 'evaluation_result.json').exists())
            self.assertFalse((result['workspace'] / 'test_results').exists())
            self.assertTrue((workspace / 'evaluation_result.json').is_file())
            engine.visual_scorer.client.close.assert_awaited_once()

    def test_present_and_absent_workspaces(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, output, datasets = (root / name for name in ['inference', 'evaluation', 'datasets'])
            relative = Path('webpage/claude_code/qwen-test')
            projects = []
            state = {}
            for name in ['delivered', 'no-start-script', 'absent']:
                project = datasets / 'webpage' / name
                prototypes = project / 'prototypes'
                prototypes.mkdir(parents=True)
                views = ['desktop', 'tablet', 'mobile']
                for view in views:
                    (prototypes / f'{view}.jpg').touch()
                (project / 'workflow.json').write_text('[]')
                entry = SimpleNamespace(name=name, prototypes_dir=prototypes)
                projects.append(entry)
                state[name] = {'status': 'timeout'}
                workspace = output / relative / name
                workspace.mkdir(parents=True)
                if name != 'absent':
                    (source / relative / name).mkdir(parents=True)
                if name == 'delivered':
                    (workspace / 'start.sh').touch()
                    scoring = workspace / 'test_results/prototypes'
                    scoring.mkdir(parents=True)
                    for view in views:
                        (scoring / f'{view}_scores.json').write_text('[{"score": 0.5}, {"score": 1}]')
                        (scoring / f'{view}_actual.png').touch()
                status = 'success' if name == 'delivered' else 'error'
                (workspace / 'evaluation_result.json').write_text(json.dumps({'status': status}))
            evaluate.save_native_analysis(output, source, datasets, projects, relative)
            upstream = json.loads((output / 'upstream-analysis.json').read_text())
            stats = upstream['statistics']['webpage:claude_code:qwen-test']
            self.assertEqual(set(stats['projects']), {'delivered', 'no-start-script'})
            self.assertEqual(sorted(stats['desktop_scores']), [0, 0.75])
            fixed = evaluate.legacy.summarize(output, projects, state, datasets, relative)
            self.assertEqual(fixed['denominator_projects'], 3)
            self.assertEqual(fixed['scores_0_to_100']['visual_score'], 25)
            scoring = output / relative / 'delivered/test_results/prototypes'
            (scoring / 'mobile_actual.png').unlink()
            incomplete = evaluate.legacy.summarize(output, projects, state, datasets, relative)
            self.assertEqual(incomplete['screenshot_errors'], {'delivered': ['mobile']})
            self.assertFalse(incomplete['complete'])
            self.assertIsNone(incomplete['scores_0_to_100'])
            (scoring / 'mobile_actual.png').touch()
            (scoring / 'desktop_scores.json').write_text('[]')
            incomplete = evaluate.legacy.summarize(output, projects, state, datasets, relative)
            self.assertEqual(incomplete['judge_errors'], {'delivered': ['desktop']})
            self.assertFalse(incomplete['complete'])
            self.assertIsNone(incomplete['scores_0_to_100'])


if __name__ == '__main__':
    unittest.main()
