"""Score the frozen Vision2Web Level 1 task set with the official visual scorer."""
import argparse
import asyncio
import csv
import fcntl
import hashlib
import json
import logging
import math
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ACTOR = HERE.parents[2]
ROOT = ACTOR.parent
sys.path[:0] = [str(ACTOR), str(HERE.parent), str(HERE.parent.parent / "portable_l1")]
from openai_adapter import openai_key
from scheduler import TERMINAL, atomic_json
from common import VIEWPORTS, webpage_projects

RELATIVE = Path("webpage/claude_code/Qwen3.8-27B")
EXPECTED = (100, 300)
RUNTIME_VERSION = 1
RESULT_ENTRIES = {"evaluation_result.json", "test_results"}


def read_json(path):
    return json.loads(path.read_text())


def result_json(path):
    try:
        return read_json(path)
    except (OSError, ValueError):
        return None


def validate_totals(projects):
    actual = (len(projects), len(projects) * len(VIEWPORTS))
    if actual != EXPECTED:
        raise ValueError(f"Expected {EXPECTED} projects and viewports, got {actual}")


def load_dataset(datasets, task_file):
    names = task_file.read_text().splitlines()
    if names != (ROOT / "configs/tasks_100.txt").read_text().splitlines() or len(set(names)) != EXPECTED[0]:
        raise ValueError("Task list must match the frozen 100 webpage projects")
    projects = webpage_projects(datasets, names)
    validate_totals(projects)
    return projects


def prototype_score(path):
    components = result_json(path)
    if not isinstance(components, list) or not components:
        return None
    scores = []
    for part in components:
        value = part.get("score") if isinstance(part, dict) else None
        if type(value) not in (int, float) or not 0 <= value <= 1 or not math.isfinite(value):
            return None
        scores.append(value)
    return sum(scores) / len(scores)


def captured(workspace, view):
    path = workspace / "test_results/prototypes" / f"{view}_actual.png"
    return path.is_file() and path.stat().st_size > 0


def project_row(workspace, record, inference_status):
    status = record["status"]
    row = dict(project=workspace.name, inference_status=inference_status, evaluation_status=status,
               prototype_count=len(VIEWPORTS), visual_judge_errors=[], screenshot_errors=[],
               execution_stage=record.get("stage"), pids_denied=sum(record.get("pid_denials", {}).values()))
    values = dict.fromkeys(VIEWPORTS, 0.0)
    if status in ("success", "execution_error"):
        for view in VIEWPORTS:
            if not captured(workspace, view):
                row["screenshot_errors"].append(view)
                continue
            score = prototype_score(workspace / "test_results/prototypes" / f"{view}_scores.json")
            if score is None:
                row["visual_judge_errors"].append(view)
            else:
                values[view] = 100 * score
    row.update(values)
    row["visual_score"] = sum(values.values()) / len(VIEWPORTS)
    return row


def retry_action(row):
    if row["evaluation_status"] in ("no_artifact", "deployment_failed"):
        return None
    if row["evaluation_status"] != "success" or row["screenshot_errors"]:
        return "project"
    return "visual" if row["visual_judge_errors"] else None


def aggregate(rows):
    averages = {key: sum(r[key] for r in rows) / len(rows) for key in (*VIEWPORTS, "visual_score")}
    errors = {r["project"]: retry_action(r) for r in rows if retry_action(r)}
    visual = {r["project"]: r["visual_judge_errors"] for r in rows if r["visual_judge_errors"]}
    execution = {r["project"]: {"stage": r["execution_stage"], "viewports": r["screenshot_errors"]}
                 for r in rows if retry_action(r) == "project"}
    return dict(total=len(rows), complete=not errors, denominator_projects=len(rows),
                denominator_prototypes=sum(r["prototype_count"] for r in rows),
                inference_counts=dict(Counter(r["inference_status"] for r in rows)),
                evaluation_counts=dict(Counter(r["evaluation_status"] for r in rows)),
                scores_0_to_100=None if errors else averages,
                provisional_scores_with_missing_as_zero=averages,
                visual_judge_errors=visual, execution_errors=execution, errors=errors, projects=rows)


def judge_settings(site, required):
    src = site["judge"]["visual"]
    endpoint = urlsplit(src["base_url"])
    if (endpoint.scheme not in ("http", "https") or not endpoint.hostname or endpoint.username is not None
            or endpoint.password is not None or endpoint.query or endpoint.fragment or not src["model"].strip()):
        raise ValueError("Set judge.visual.model and a credential-free HTTP(S) base_url")
    if src.get("api_style") != "responses" or src.get("image_detail") not in ("auto", "low", "high"):
        raise ValueError("Invalid visual Responses settings")
    if src.get("reasoning_effort") not in ("low", "medium", "high"):
        raise ValueError("Invalid visual reasoning effort")
    if type(src.get("max_output_tokens")) is not int or src["max_output_tokens"] < 1:
        raise ValueError("Invalid visual token budget")
    if type(site["judge"].get("workers")) is not int or site["judge"]["workers"] < 1:
        raise ValueError("judge.workers must be a positive integer")
    if required:
        openai_key()
    keys = ("model", "base_url", "reasoning_effort", "max_output_tokens", "api_style", "image_detail")
    return {key: src[key] for key in keys}


def eligible(source, name):
    return (source / RELATIVE / name / "start.sh").is_file()


def inference_state(source, names):
    experiment = read_json(source / "_control/experiment.json")
    state = read_json(source / "_control/state.json")["projects"]
    if (experiment.get("projects") != names or set(state) != set(names)
            or experiment.get("model") != RELATIVE.name or experiment.get("task") != "webpage"):
        raise ValueError("Inference experiment and state must match the frozen webpage task set and actor")
    return experiment, state


@contextmanager
def lock(path, existing=False):
    if not existing:
        path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("r" if existing else "a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError(f"Another process holds {path.name}") from None
        yield


def prepare_image(site, site_path):
    image = site["container"]["image"]
    def inspect():
        return subprocess.run(["docker", "image", "inspect", image], capture_output=True, text=True, timeout=60)
    result = inspect()
    if result.returncode:
        root = site_path.parent / site["storage_root"]
        archive = Path(os.environ.get("V2W_IMAGE_ARCHIVE") or root / site["paths"]["image_archive"])
        if not archive.is_file():
            raise ValueError("Sandbox image and configured archive are unavailable")
        subprocess.run(["docker", "load", "-i", str(archive)], capture_output=True, check=True, timeout=1200)
        result = inspect()
    if result.returncode:
        raise ValueError("Configured sandbox image could not be inspected")
    info = json.loads(result.stdout)[0]
    host = {"x86_64": "amd64", "aarch64": "arm64"}.get(os.uname().machine, os.uname().machine)
    if info["Architecture"] != host:
        raise ValueError("Sandbox image architecture differs from the host")
    return info["Id"]


def copy_workspace(original, workspace):
    def ignore_results(path, entries):
        return RESULT_ENTRIES.intersection(entries) if Path(path) == original else set()

    shutil.copytree(original, workspace, symlinks=True, ignore=ignore_results)


@contextmanager
def project_input(original, scratch):
    # The sandbox copies its input into a private container. Most collected
    # artifacts can be read directly without duplicating node_modules per retry.
    if RESULT_ENTRIES.isdisjoint(p.name for p in original.iterdir()):
        yield original
        return
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        staged = Path(tmp) / original.name
        copy_workspace(original, staged)
        yield staged


async def run_projects(source, output, projects, state, visual, site, retry):
    count = min(site["judge"]["workers"], len(projects))
    queue = iter(projects)
    (output / "_control").mkdir(parents=True, exist_ok=True)
    async with asyncio.TaskGroup() as group:
        workers = [group.create_task(run_worker(source, output, queue, state, visual, site, retry))
                   for _ in range(count)]
    by_name = {row["project"]: row for worker in workers for row in worker.result()}
    return [by_name[project.name] for project in projects]


async def run_worker(source, output, projects, state, visual, site, retry):
    from runtime import make_engine

    engine = None
    rows = []
    try:
        for project in projects:
            name = project.name
            workspace = output / RELATIVE / name
            marker = output / "_control/projects" / f"{name}.json"
            record = result_json(marker)
            inference = state[name]["status"]
            if isinstance(record, dict) and record.get("runtime_version") == RUNTIME_VERSION:
                row = project_row(workspace, record, inference)
                action = retry_action(row) if retry else None
            else:
                action = "project"
            if action and not eligible(source, name):
                record = {"status": "no_artifact"}
            elif action:
                if engine is None:
                    engine = make_engine(site["container"]["image"], visual)
                stage = "prepare_or_capture"
                try:
                    workspace.mkdir(parents=True, exist_ok=True)
                    if action == "project":
                        marker.unlink(missing_ok=True)
                        views = [view for view in VIEWPORTS if not captured(workspace, view)]
                        with project_input(source / RELATIVE / name, output / "_control") as original:
                            record = await engine.capture(original, workspace, views)
                    if record["status"] == "success":
                        stage = "visual_input"
                        row = project_row(workspace, record, inference)
                        if row["visual_judge_errors"]:
                            await engine.score(project.path, workspace, row["visual_judge_errors"])
                except OSError:
                    record = {**(record or {}), "status": "execution_error", "stage": stage}
            row = project_row(workspace, record, inference)
            if action:
                atomic_json(marker, {**record, "runtime_version": RUNTIME_VERSION,
                                     "visual_judge_errors": row["visual_judge_errors"],
                                     "screenshot_errors": row["screenshot_errors"],
                                     "scores_0_to_100": {key: row[key] for key in (*VIEWPORTS, "visual_score")}})
            rows.append(row)
            print(f"{name}: {row['evaluation_status']}" + (" (retryable gaps)" if retry_action(row) else ""), flush=True)
    finally:
        if engine is not None:
            await engine.close()
    return rows


def save_report(output, rows, visual):
    report = aggregate(rows)
    report["judge"] = visual
    report["protocol"] = ("100 frozen webpage tasks and 300 viewport prototypes. "
                          "Visual Score averages component means over all prototypes.")
    if len(rows) == 1:
        report["protocol"] = "Single-project verification across the three frozen viewports."
    temp = output / "scores.csv.tmp"
    with temp.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    temp.replace(output / "scores.csv")
    atomic_json(output / "summary.json", report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("site", "input", "output", "datasets", "tasks"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--retry-errors", action="store_true", help="Retry tasks with execution or judge gaps")
    parser.add_argument("--project", help="Score a single frozen project in a separate directory")
    args = parser.parse_args(argv)
    source, output = args.input.resolve(), args.output.resolve()
    site = read_json(args.site)
    projects = load_dataset(args.datasets, args.tasks)
    names = [project.name for project in projects]
    if output == source or output in source.parents or source in output.parents:
        raise ValueError("Inference and evaluation directories must be separate")
    with lock(source / "_control/run.lock", existing=True), lock(output / "_control/evaluation.lock"):
        experiment, state = inference_state(source, names)
        if not all(s["status"] in TERMINAL for s in state.values()):
            raise ValueError("Inference has unfinished tasks")
        if args.project:
            projects = [project for project in projects if project.name == args.project]
            if not projects:
                raise ValueError("Verification requires a frozen project")
            names = [args.project]
        has_artifacts = any(eligible(source, n) for n in names)
        visual = judge_settings(site, required=has_artifacts)
        image_id = prepare_image(site, args.site) if has_artifacts else None
        if image_id and experiment.get("sandbox_image_id") and (
                image_id.removeprefix("sha256:") != experiment["sandbox_image_id"].removeprefix("sha256:")):
            raise ValueError("Sandbox image differs from inference")
        manifest = dict(source=str(source), datasets=str(args.datasets.resolve()), judge=visual, image_id=image_id,
                        inference_hash=hashlib.sha256((source / "_control/experiment.json").read_bytes()).hexdigest(),
                        state_hash=hashlib.sha256((source / "_control/state.json").read_bytes()).hexdigest(),
                        projects=names)
        path = output / "_control/experiment.json"
        if path.exists() and read_json(path) != manifest:
            raise ValueError("Evaluation inputs or judges changed; use a new output directory")
        atomic_json(path, manifest)
        # Upstream logs can include provider response bodies or arbitrary Claude output.
        logging.disable(logging.CRITICAL)
        rows = asyncio.run(run_projects(source, output, projects, state, visual, site, args.retry_errors))
        report = save_report(output, rows, visual)
        print(json.dumps({k: v for k, v in report.items() if k != "projects"}, indent=2))
        return 0 if report["complete"] else 2


if __name__ == "__main__":
    def terminate(signum, frame):
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, terminate)
    try:
        raise SystemExit(main())
    except (FileNotFoundError, ValueError) as exc:
        print(f"Evaluation stopped: {exc}", file=sys.stderr)
        raise SystemExit(2)
    except Exception as exc:
        print(f"Evaluation stopped ({type(exc).__name__})", file=sys.stderr)
        raise SystemExit(2)
