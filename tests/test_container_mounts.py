import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / 'actor/local_qwen38/portable_l1/bin/docker'


class MountTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.binary = self.root / 'engine'
        self.binary.write_text(f'#!{sys.executable}\nimport json, sys\nprint(json.dumps(sys.argv[1:]))\n')
        self.binary.chmod(0o700)

    def create(self, engine, harness='', evaluation=False):
        env = {'PATH': os.defpath, 'V2W_CONTAINER_ENGINE': engine, 'V2W_CONTAINER_BIN': str(self.binary),
               'V2W_PODMAN_ROOT': str(self.root / 'storage'), 'V2W_PODMAN_RUNROOT': str(self.root / 'run')}
        if evaluation:
            env['V2W_EVAL_CPU_LIST'] = '0,1'
        else:
            env.update(V2W_BIND_WORKSPACE=str(self.root / 'workspace'), V2W_H0_DIR=str(harness),
                       V2W_STREAM_LOG_DIR=str(self.root / 'attempt'), V2W_H_PIP_CACHE=str(self.root / 'pip'))
        result = subprocess.run([WRAPPER, 'create', '--name', 'fixture', 'sandbox'],
                                capture_output=True, text=True, env=env, check=True)
        return json.loads(result.stdout)

    def test_formal_h_read_only_and_dependency_cache(self):
        h = ROOT / 'harnesses/H0'
        for engine in ('docker', 'podman'):
            with self.subTest(engine=engine):
                args = self.create(engine, h)
                for source, dest in [('orchestrator.md', '/workspace/CLAUDE.md'),
                                     ('capabilities', '/workspace/.claude/skills'),
                                     ('settings.json', '/root/.claude/settings.json'),
                                     ('hooks', '/workspace/.claude/hooks'),
                                     ('agents', '/workspace/.claude/agents')]:
                    self.assertIn(f'{h / source}:{dest}:ro', args)
                self.assertIn(f'{self.root / "pip"}:/var/cache/v2w-h-pip:rw', args)
                self.assertNotIn('V2W_NO_CUSTOM_H=1', args)

    def test_baseline_has_no_harness_mounts(self):
        args = self.create('podman')
        self.assertIn('V2W_NO_CUSTOM_H=1', args)
        self.assertFalse(any('/.claude/' in arg or 'CLAUDE.md:' in arg for arg in args))
        self.assertFalse(any('h-pip' in arg for arg in args))

    def test_optional_harness_mounts_can_be_absent(self):
        h = self.root / 'H'
        (h / 'capabilities').mkdir(parents=True)
        (h / 'orchestrator.md').touch()
        args = self.create('docker', h)
        self.assertIn(f'{h / "capabilities"}:/workspace/.claude/skills:ro', args)
        self.assertFalse(any('settings.json' in arg or '/hooks:' in arg for arg in args))

    def test_docker_evaluation_cpu_limit_and_clean_mounts(self):
        args = self.create('docker', evaluation=True)
        self.assertIn('--cpuset-cpus', args)
        self.assertEqual(args[args.index('--cpuset-cpus') + 1], '0,1')
        self.assertNotIn('--volume', args)
