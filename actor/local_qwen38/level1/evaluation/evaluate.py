"""CPU-only wrapper around the unchanged upstream Level-1 evaluation pipeline."""
import csv
import fcntl
import json
import math
import shutil
import sys
import time
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
from scheduler import atomic_json
from vision2web.analyze.analyzer import ResultAnalyzer


def artifact_eligible(source, project, relative):
    # Match upstream discover_result_projects: artifacts, not agent exit status.
    workspace = source/relative/project.name
    return (workspace/'start.sh').is_file() and (workspace/'prototypes').is_dir()


def read_json(path):
    return json.loads(Path(path).read_text())


@contextmanager
def locked(path, existing=False):
    if existing and not path.is_file():
        raise ValueError(f'Missing inference lock: {path}')
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('r+' if existing else 'a+') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError(f'Another inference/evaluation process holds {path}') from None
        yield


def valid_scores(path):
    try:
        items = read_json(path)
        return isinstance(items, list) and bool(items) and all(
            isinstance(x, dict) and isinstance(x.get('score'), (int,float))
            and not isinstance(x['score'], bool) and math.isfinite(x['score'])
            and 0 <= x['score'] <= 1 for x in items)
    except (OSError, ValueError):
        return False


def judge_gaps(workspace, project):
    directory = workspace/'test_results/prototypes'
    return [p.stem for p in project.prototypes_dir.glob('*.jpg')
            if (directory/f'{p.stem}_actual.png').is_file()
            and not valid_scores(directory/f'{p.stem}_scores.json')]


def summarize(output, projects, state, datasets, relative):
    analyzer = ResultAnalyzer(str(output))
    rows, gaps, unfinished, screenshot_errors = [], {}, [], {}
    for project in projects:
        workspace = output/relative/project.name
        marker = workspace/'evaluation_result.json'
        result = read_json(marker) if marker.exists() else {}
        if not result:
            unfinished.append(project.name)
        missing = judge_gaps(workspace, project)
        if result.get('status') == 'success':
            if missing:
                gaps[project.name] = missing
            absent=[p.stem for p in project.prototypes_dir.glob('*.jpg') if not (workspace/'test_results/prototypes'/f'{p.stem}_actual.png').is_file()]
            if absent:
                screenshot_errors[project.name]=absent
        try:
            native = analyzer._process_project(workspace, 'webpage', project.name, Path(datasets))
            scores = native['prototypes']
        except (TypeError, ValueError, AttributeError):
            if not missing:
                raise
            scores = {p.stem:0.0 for p in project.prototypes_dir.glob('*.jpg')}
        scores = {name:0.0 if name in missing else score for name,score in scores.items()}
        rows.append({'project':project.name, 'inference_status':state[project.name]['status'],
                     'evaluation_status':result.get('status', 'pending'),
                     'artifact_present':(workspace/'start.sh').is_file(),
                     'judge_errors':','.join(missing),
                     **{n:100*scores.get(n,0) for n in ('desktop','tablet','mobile')},
                     'visual_score':100*sum(scores.values())/len(scores) if scores else 0.0})
    complete = not unfinished and not gaps and not screenshot_errors
    averages = {k:sum(r[k] for r in rows)/len(rows) for k in ('desktop','tablet','mobile','visual_score')}
    summary = {'total':len(projects),'inference_counts':dict(Counter(r['status'] for r in state.values())),
               'evaluation_counts':dict(Counter(r['evaluation_status'] for r in rows)),
               'all_evaluation_records_present':not unfinished, 'judge_errors':gaps,
               'screenshot_errors':screenshot_errors,
               'complete':complete, 'scores_0_to_100':averages if complete else None,
               'provisional_scores_with_missing_as_zero':averages,
               'denominator_projects':len(projects),'denominator_prototypes':sum(len(list(p.prototypes_dir.glob('*.jpg'))) for p in projects),
               'protocol':'Upstream start.sh artifact eligibility, screenshots, visual prompt and component-score means; configured task set and task budget. Inference timeouts retained.',
               'artifact_count':sum(r['artifact_present'] for r in rows),
               'artifact_only_visual_score':(sum(r['visual_score'] for r in rows if r['artifact_present'])/sum(r['artifact_present'] for r in rows)) if complete and any(r['artifact_present'] for r in rows) else None,
               'projects':rows}
    atomic_json(output/'summary.json', summary)
    with (output/'scores.csv').open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader(); writer.writerows(rows)
    return summary


async def retry_judge(engine, workspace, project, gaps):
    directory = workspace/'test_results/prototypes'
    for name in gaps:
        path = directory/f'{name}_scores.json'
        if path.exists():
            path.rename(path.with_name(path.name+f'.before-retry-{time.time_ns()}'))
        await engine.visual_scorer.score_all_prototypes(
            workflow_item={'prototype':{name:{}}}, workflow_idx=0,
            dataset_path=str(project.path), output_dir=workspace,
            actual_pages={name:(directory/f'{name}_actual.png').read_bytes()})


async def evaluate(output, source, projects, state, engine, relative, retry_errors=False):
    try:
        for project in projects:
            workspace = output/relative/project.name
            marker = workspace/'evaluation_result.json'
            if marker.exists():
                if retry_errors and read_json(marker).get('status') == 'success':
                    await retry_judge(engine, workspace, project, judge_gaps(workspace, project))
                continue
            if not artifact_eligible(source, project, relative):
                workspace.mkdir(parents=True, exist_ok=True)
                atomic_json(marker, {'project':project.name,'task_type':'webpage','framework':'claude_code',
                    'model':relative.name,'status':'error','error':'No start.sh/prototypes artifact available for upstream evaluation',
                    'inference_status':state[project.name]['status'],'evaluation_not_attempted':True})
            else:
                if workspace.exists():
                    archive = output/'_control/interrupted'/f'{project.name}-{time.time_ns()}'
                    archive.parent.mkdir(parents=True, exist_ok=True)
                    workspace.rename(archive)
                shutil.copytree(source/relative/project.name, workspace, symlinks=True)
                # Treat pre-existing generated evaluator files as model output, never as scores.
                for generated_name in ('evaluation_result.json', 'test_results'):
                    p = workspace/generated_name
                    if p.is_symlink() or p.is_file(): p.unlink()
                    elif p.is_dir(): shutil.rmtree(p)
                await engine.evaluate_single_project(
                    {'name':project.name,'task_type':'webpage','framework':'claude_code',
                     'model':relative.name,'path':workspace,'workspace':workspace}, project)

    finally:
        await engine.visual_scorer.client.close()
