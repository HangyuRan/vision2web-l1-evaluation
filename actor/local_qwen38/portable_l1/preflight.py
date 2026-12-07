"""Prepare one real CPU task container, using the Actor's workspace and H preflight."""
import argparse
import asyncio
import hashlib
import json
import os
import shlex
from pathlib import Path

from common import load_settings
from inference import container_env, inspect_image
from worker import Config, DatasetManager, DurableSandbox, InferenceEngine


HERE = Path(__file__).resolve().parent

# Run inside the live task container so the receipt reflects the mounts visible
# to Claude Code, including its image-provided, user-scope Playwright skill.
MOUNT_PROBE = """
import hashlib, json
from pathlib import Path

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None

skills = Path('/workspace/.claude/skills')
settings = Path('/root/.claude/settings.json')
hooks = Path('/workspace/.claude/hooks')
native = Path('/root/.claude/skills/playwright-cli/SKILL.md')
instructions = Path('/root/.claude/CLAUDE.md')
orchestrator = Path('/workspace/CLAUDE.md')
mount_points = {fields[4]: fields[5].split(',') for fields in
                (line.split() for line in Path('/proc/self/mountinfo').read_text().splitlines())}
print(json.dumps({
    'orchestrator_sha256': digest(orchestrator),
    'settings_sha256': digest(settings),
    'hooks_sha256': {str(p.relative_to(hooks)): digest(p) for p in hooks.rglob('*') if p.is_file()},
    'project_skills_present': skills.is_dir(),
    'contracts_sha256': {p.parent.name: digest(p) for p in sorted(skills.glob('*/contract.json'))},
    'native_playwright_skill_path': str(native),
    'native_playwright_skill_sha256': digest(native),
    'runtime_instructions_path': str(instructions),
    'runtime_instructions_sha256': digest(instructions),
    'read_only_mounts': sorted(str(p) for p in (skills, instructions, orchestrator, settings, hooks)
                               if 'ro' in mount_points.get(str(p), []))
}))
"""


async def check_mounts(sandbox, workspace, harness):
    code, stdout, stderr = await sandbox.exec_command(workspace, 'python -c ' + shlex.quote(MOUNT_PROBE))
    if code:
        raise RuntimeError(stderr or stdout)
    observed = json.loads(stdout)
    read_only = {'/root/.claude/CLAUDE.md'}
    orchestrator_digest = None
    contracts = {}
    hook_digests = {}
    expected = {}
    if harness:
        root = Path(harness)
        orchestrator, skills = root / 'orchestrator.md', root / 'capabilities'
        if not orchestrator.is_file():
            orchestrator, skills = root / 'CLAUDE.md', root / 'skills'
        orchestrator_digest = hashlib.sha256(orchestrator.read_bytes()).hexdigest()
        contracts = {p.parent.name: hashlib.sha256(p.read_bytes()).hexdigest()
                     for p in skills.glob('*/contract.json')}
        read_only.update(['/workspace/CLAUDE.md', '/workspace/.claude/skills'])
        if (root / 'settings.json').is_file():
            expected['settings_sha256'] = hashlib.sha256((root / 'settings.json').read_bytes()).hexdigest()
            read_only.add('/root/.claude/settings.json')
        hooks = root / 'hooks'
        if hooks.is_dir():
            hook_digests = {str(p.relative_to(hooks)): hashlib.sha256(p.read_bytes()).hexdigest()
                            for p in hooks.rglob('*') if p.is_file()}
            read_only.add('/workspace/.claude/hooks')
    expected.update({
        'hooks_sha256': hook_digests,
        'orchestrator_sha256': orchestrator_digest,
        'project_skills_present': bool(harness),
        'contracts_sha256': contracts,
        'runtime_instructions_sha256': hashlib.sha256((HERE / 'runtime-claude.md').read_bytes()).hexdigest(),
        'read_only_mounts': sorted(read_only),
    })
    for field, value in expected.items():
        if observed[field] != value:
            raise RuntimeError(f'Unexpected Actor container {field}: expected {value}, found {observed[field]}')
    if not observed['native_playwright_skill_sha256']:
        raise RuntimeError('Actor image is missing the native Playwright CLI skill')
    return {**observed, 'contract_count': len(contracts)}


async def prepare(project_name, output):
    settings = load_settings()
    cfg = Config()
    cfg.datasets_dir = settings['datasets']
    cfg.results_dir = output
    cfg.inference.framework = 'claude_code'
    cfg.inference.model = settings['config']['model']
    cfg.sandbox.image = settings['image']
    engine = InferenceEngine(cfg)
    project = DatasetManager(cfg.datasets_dir).get_project(project_name, 'webpage')
    if project is None:
        raise ValueError(f'Unknown webpage task: {project_name}')
    workspace = engine._get_project_workspace(project)
    workspace.mkdir(parents=True, exist_ok=False)
    engine._copy_project_files(project, workspace)
    logs = output / '_preflight' / project_name
    for child in ['trace', 'file-history', 'tmp']:
        (logs / child).mkdir(parents=True)
    env = container_env(settings)
    inspect_image(settings, env)
    os.environ.update(env, V2W_BIND_WORKSPACE=str(workspace), V2W_BIND_TRACE=str(logs / 'trace'),
                      V2W_STREAM_LOG_DIR=str(logs), V2W_CONTAINER_SUFFIX=f'preflight-{os.getpid()}')
    sandbox = DurableSandbox(image_name=settings['image'], logger=engine.logger)
    try:
        if not await sandbox.create_container(workspace, container_name=engine._generate_container_name(project)):
            raise RuntimeError('Could not create the task container')
        await sandbox.start_container(workspace)
        code, stdout, stderr = await sandbox.exec_command(
            workspace, "python -c 'import sys, PIL, numpy; print(sys.executable, PIL.__version__, numpy.__version__)'")
        if code:
            raise RuntimeError(stderr or stdout)
        mounts = await check_mounts(sandbox, workspace, os.getenv('V2W_H0_DIR'))
        receipt = {'task': project_name, 'mounts': mounts, 'status': 'ready', 'workspace': str(workspace),
                   'h': os.getenv('V2W_H0_DIR') or None, 'python_pillow_numpy': stdout.strip(),
                   'dependency_seconds': sandbox.dependency_seconds, 'log': str(logs / 'dependency-preflight.log')}
        (logs / 'receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
        print(json.dumps(receipt, indent=2))
    finally:
        if sandbox.get_container_id(workspace):
            await sandbox.stop_container(workspace)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    asyncio.run(prepare(args.project, args.output.resolve()))
