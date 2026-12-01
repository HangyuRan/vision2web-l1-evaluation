"""Portable CPU evaluation using the preserved Level-1 evaluator and score rules."""
import argparse
import asyncio
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LEGACY_DIR = ROOT / "local_qwen38/level1/evaluation"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(LEGACY_DIR))
spec = importlib.util.spec_from_file_location("_portable_legacy_evaluation", LEGACY_DIR / "evaluate.py")
legacy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(legacy)
from vision2web.core.dataset import DatasetManager

TERMINAL = {"success", "failed", "timeout"}
OFFICIAL_MODEL = "gemini-3-pro-preview"
OFFICIAL_API = "chat_completions"
VIEWPORTS = {"desktop": (1920, 1080), "tablet": (1024, 768), "mobile": (375, 812)}


def task_names(path):
    names = [line.strip() for line in Path(path).read_text().splitlines()
             if line.strip() and not line.lstrip().startswith("#")]
    if not names or len(names) != len(set(names)):
        raise ValueError("Task list must contain distinct nonempty project names")
    if any(Path(name).name != name or name in {".", ".."} for name in names):
        raise ValueError("Task list contains an invalid project name")
    return names


def dataset_projects(settings):
    names = task_names(settings["task_list"])
    discovered = {p.name: p for p in DatasetManager(settings["datasets"]).discover_projects("webpage")}
    absent = [n for n in names if n not in discovered]
    if absent:
        raise ValueError("Missing Level-1 dataset projects: " + ", ".join(absent))
    projects = [discovered[n] for n in names]
    for project in projects:
        workflows = legacy.read_json(project.workflow_path)
        if not workflows or any(w.get("content") or not w.get("prototype") for w in workflows):
            raise ValueError(f"{project.name}: requires functional testing; this entry point supports screenshot-only Level 1")
        captures = []
        for workflow in workflows:
            resolution = workflow.get("resolution", {})
            size = (resolution.get("width"), resolution.get("height"))
            for view, options in workflow["prototype"].items():
                if size != VIEWPORTS.get(view) or not options.get("fullpage", True):
                    raise ValueError(f"{project.name}: unexpected Level-1 viewport for {view}")
                captures.append(view)
        if sorted(captures) != sorted(VIEWPORTS):
            raise ValueError(f"{project.name}: expected one workflow capture per Level-1 viewport")
        if {p.stem for p in project.prototypes_dir.glob("*.jpg") if p.is_file()} != VIEWPORTS.keys():
            raise ValueError(f"{project.name}: expected the three Level-1 target screenshots")
    return projects


def source_plan(source, settings):
    projects = dataset_projects(settings)
    names = [p.name for p in projects]
    experiment = legacy.read_json(source / "_control/experiment.json")
    if experiment.get('profile', 'vision2web') != 'vision2web':
        raise ValueError('Official evaluation requires Vision2Web L1 benchmark inputs')
    if experiment.get('model') and experiment['model'] != settings['config']['model']:
        raise ValueError('Actor model in evaluation settings differs from the inference run')
    state = legacy.read_json(source / "_control/state.json")["projects"]
    if set(experiment["projects"]) != set(names) or set(state) != set(names):
        raise ValueError("Inference task set differs from the explicit task list; refusing to change the denominator")
    return projects, state, {
        "total": len(names), "ready": all(s["status"] in TERMINAL for s in state.values()),
        "target_screenshots": len(names) * len(VIEWPORTS),
        "inference_counts": dict(Counter(s["status"] for s in state.values())),
        "eligible_artifacts": sum(legacy.artifact_eligible(source, p, Path('webpage/claude_code') / settings['config']['model']) for p in projects),
        "functional_api_required": False, "evaluation_started": False,
    }


def judge_settings(settings, required):
    model = settings["judge_model"]
    base = settings["judge_base_url"]
    if model != OFFICIAL_MODEL or os.environ.get("V2W_VISUAL_API_STYLE", OFFICIAL_API) != OFFICIAL_API:
        raise ValueError("The official L1 judge requires gemini-3-pro-preview through Chat Completions")
    endpoint = urlsplit(base)
    if (endpoint.scheme != "https" or not endpoint.hostname or endpoint.username is not None
            or endpoint.query or endpoint.fragment):
        raise ValueError("Set a credential-free HTTPS judge API base URL")
    key = os.environ.get("V2W_VISUAL_API_KEY", "").strip()
    if required and not key:
        raise ValueError("Set V2W_VISUAL_API_KEY for the configured visual judge endpoint")
    options = {"api_style": OFFICIAL_API, "max_tokens": 64000}
    return {"V2W_VISUAL_API_KEY": key, "V2W_VISUAL_MODEL": model, "V2W_VISUAL_BASE_URL": base}, options


def prepare_sandbox(settings):
    if not shutil.which("docker"):
        raise ValueError("Container CLI is unavailable; run through portable_l1/evaluate.sh")
    command = ["docker", "image", "inspect", settings["image"]]
    result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    if result.returncode:
        archive = os.environ.get("V2W_IMAGE_ARCHIVE", os.environ.get("V2W_SANDBOX_ARCHIVE", ""))
        if not archive or not Path(archive).is_file():
            raise ValueError("Sandbox image missing; build it or set V2W_IMAGE_ARCHIVE to a same-architecture archive")
        subprocess.run(["docker", "load", "-i", archive], check=True, timeout=600)
        result = subprocess.run(command, check=True, capture_output=True, text=True, timeout=30)
    images = json.loads(result.stdout)
    info = images[0] if isinstance(images, list) else images
    architecture = info.get("Architecture", "unknown")
    host = {"aarch64": "arm64", "x86_64": "amd64"}.get(os.uname().machine, os.uname().machine)
    if architecture not in {host, "unknown"}:
        raise ValueError(f"Sandbox architecture {architecture} differs from CPU {host}; rebuild it on this machine")
    return {"name": settings["image"], "id": info.get("Id", "unknown"), "architecture": architecture}


def make_engine(settings, output, values):
    # Readiness checks and score aggregation do not use the OpenAI SDK.
    from vision2web.core.config import Config
    from vision2web.core.logger import setup_logger
    from vision2web.evaluation.engine import EvaluationEngine

    config = Config()
    config.datasets_dir = settings["datasets"]
    config.results_dir = output
    config.sandbox.image = settings["image"]
    config.evaluation.visual_model = values["V2W_VISUAL_MODEL"]
    config.evaluation.base_url = values["V2W_VISUAL_BASE_URL"]
    config.evaluation.api_key = values["V2W_VISUAL_API_KEY"] or "unused-no-artifact"
    config.evaluation.functional_api_key = None
    config.evaluation.functional_base_url = None
    setup_logger("vision2web", level="INFO")
    return EvaluationEngine(config)


def save_native_analysis(output, source, datasets, projects, relative):
    # Upstream scans every task directory, even if deployment was skipped. Expose
    # exactly those which existed in the inference run; keep control directories
    # and the fixed-list wrapper's markers for absent workspaces outside this view.
    with tempfile.TemporaryDirectory(dir=output, prefix='.native-analysis-') as tmp:
        view = Path(tmp) / relative
        view.mkdir(parents=True)
        for project in projects:
            if (source / relative / project.name).is_dir():
                (view / project.name).symlink_to((output / relative / project.name).resolve(),
                                                 target_is_directory=True)
        analysis = legacy.ResultAnalyzer(tmp).analyze(str(datasets))
    legacy.atomic_json(output / 'upstream-analysis.json', analysis)


async def run_evaluation(settings, options, output, source, projects, state, values, retry):
    workers = int(settings.get("judge_workers", 2))
    if workers < 1:
        raise ValueError("Judge worker count must be positive")
    relative = Path('webpage/claude_code') / settings['config']['model']
    semaphore = asyncio.Semaphore(workers)

    async def one(project):
        async with semaphore:
            engine = make_engine(settings, output, values)
            await legacy.evaluate(output, source, [project], state, engine, relative, retry)

    await asyncio.gather(*(one(p) for p in projects))
    save_native_analysis(output, source, settings['datasets'], projects, relative)
    summary = legacy.summarize(output, projects, state, settings["datasets"], relative)
    summary.update(aggregation="fixed_selected_task_list", upstream_analysis="upstream-analysis.json")
    summary["judge"] = {"model": values["V2W_VISUAL_MODEL"], "api_style": options["api_style"]}
    summary["protocol"] = (
        "Vision2Web L1 screenshot evaluation and ResultAnalyzer component means, "
        "averaged over the explicit task set including missing artifacts. "
        "Judge or screenshot gaps leave the final scores incomplete."
    )
    legacy.atomic_json(output / "summary.json", summary)
    return summary


def manifest(settings, options, source, projects, state, values, sandbox):
    return {
        "source": str(source), "projects": [p.name for p in projects],
        "inference_experiment": legacy.read_json(source / "_control/experiment.json"),
        "inference_statuses": {p.name: state[p.name]["status"] for p in projects},
        "visual_model": values["V2W_VISUAL_MODEL"], "visual_base_url": values["V2W_VISUAL_BASE_URL"],
        "judge_settings": options, "sandbox": sandbox,
        "judge_protocol_note": "Upstream gemini-3-pro-preview through Chat Completions.",
        "artifact_selection_policy": "start.sh plus prototypes, independent of inference exit status",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--tasks", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Read-only readiness check; no API calls or containers")
    mode.add_argument("--run", action="store_true")
    parser.add_argument("--retry-judge-errors", action="store_true")
    args = parser.parse_args(argv)
    sys.path.insert(0, str(HERE))
    from common import load_settings
    settings = load_settings(args.config)
    if args.tasks:
        settings["task_list"] = args.tasks.resolve()
    source = (args.input or settings["output"]).resolve()
    if args.check:
        judge_settings(settings, required=False)
    if args.check and not (source / "_control/experiment.json").exists():
        projects = dataset_projects(settings)
        print(json.dumps({"ready": False, "inference_not_started": True, "evaluation_started": False,
                          "total": len(projects), "target_screenshots": len(projects) * len(VIEWPORTS)}))
        return 0
    if args.check:
        _, _, plan = source_plan(source, settings)
        print(json.dumps(plan, indent=2))
        return 0
    output = (args.output or source.with_name(source.name + "-evaluation")).resolve()
    if output == source or source in output.parents or output in source.parents:
        raise ValueError("Evaluation output must be separate from inference output")
    with legacy.locked(source / "_control/run.lock", existing=True):
        projects, state, plan = source_plan(source, settings)
        if not plan["ready"]:
            raise ValueError("Inference is incomplete; refusing evaluation: " + json.dumps(plan["inference_counts"]))
        values, options = judge_settings(settings, required=bool(plan["eligible_artifacts"]))
        with legacy.locked(output / "_control/evaluation.lock"):
            sandbox = prepare_sandbox(settings) if plan["eligible_artifacts"] else {"not_required": True}
            current = manifest(settings, options, source, projects, state, values, sandbox)
            path = output / "_control/experiment.json"
            if path.exists() and legacy.read_json(path) != current:
                raise ValueError("Evaluation inputs, judge settings or sandbox changed; use a new output directory")
            legacy.atomic_json(path, current)
            summary = asyncio.run(run_evaluation(settings, options, output, source, projects, state,
                                                values, args.retry_judge_errors))
            print(json.dumps({k: v for k, v in summary.items() if k != "projects"}, indent=2))
            return 0 if summary["complete"] else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        # Do not print server response bodies, request headers or environment values.
        print(f"Evaluation stopped ({type(exc).__name__}): {exc}", file=sys.stderr)
        raise SystemExit(2)
