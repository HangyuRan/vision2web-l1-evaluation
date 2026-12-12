"""Check the Slurm spool entry point and its lifetime for node-local files."""
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest


class BatchScratch(unittest.TestCase):
    @unittest.skipIf(os.geteuid() == 0, 'Actor batch requires rootless execution')
    def test_cleanup_only_owns_generated_job_directory(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as tmp:
            base = Path(tmp)
            sentinel = base / 'other-job'
            sentinel.touch()
            spool = base / 'slurm_script'
            script = Path(__file__).resolve().parents[1] / 'actor/local_qwen38/portable_l1/batch.sh'
            shutil.copyfile(script, spool)
            portable = base / 'actor/local_qwen38/portable_l1'
            portable.mkdir(parents=True)
            (portable / 'inference.py').write_text(
                "import os\nfrom pathlib import Path\n"
                "root = Path(os.environ['V2W_SCRATCH'])\n"
                "assert root.parent == Path(os.environ['SLURM_TMPDIR'])\n"
                "assert Path(os.environ['V2W_PODMAN_ROOT']).parent == root\n"
                "(root / 'compiled-file').touch()\n"
                "Path('scratch-used').write_text(str(root))\n"
                "raise SystemExit(75)\n")
            site = base / 'shard.env'
            values = {'V2W_ROOT': base / 'actor', 'V2W_OUTPUT': base / 'out',
                      'V2W_PYTHON': sys.executable, 'V2W_CONTAINER_BIN': '/bin/false'}
            site.write_text('\n'.join(f'{key}={shlex.quote(str(value))}' for key, value in values.items()))
            result = subprocess.run(['bash', spool, site],
                                    env=dict(os.environ, SLURM_JOB_ID='42', SLURM_TMPDIR=tmp),
                                    capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 75, result.stderr)
            self.assertEqual((base / 'out/_control/submissions/42.exit').read_text(), '75\n')
            self.assertFalse(Path((base / 'actor/scratch-used').read_text()).exists())
            self.assertTrue(sentinel.exists())


class ServeCommand(unittest.TestCase):
    def test_qwen_seed_and_frozen_serving_flags(self):
        import json

        portable = Path(__file__).resolve().parents[1] / 'actor/local_qwen38/portable_l1'
        settings = json.loads((portable / 'config.json').read_text())
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            python = base / 'python'
            python.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
            python.chmod(0o700)
            key = base / 'fixture'
            key.write_text('fixture')
            options = {'model': 'ACTOR_MODEL', 'dtype': 'DTYPE', 'seed': 'SEED',
                       'max_num_batched_tokens': 'MAX_NUM_BATCHED_TOKENS', 'reasoning_parser': 'REASONING_PARSER',
                       'tool_call_parser': 'TOOL_CALL_PARSER', 'reasoning_effort_map': 'REASONING_EFFORT_MAP',
                       'limit_mm_per_prompt': 'LIMIT_MM_PER_PROMPT'}
            env = {'PATH': os.defpath, 'V2W_MODEL_DIR': str(base / 'model'), 'V2W_API_KEY_FILE': str(key),
                   'V2W_VLLM_PYTHON': str(python), 'CUDA_HOME': str(base)}
            for field, name in options.items():
                value = settings[field]
                env['V2W_' + name] = json.dumps(value) if isinstance(value, dict) else str(value)
            result = subprocess.run(['bash', portable / 'serve.sh'], env=env, capture_output=True, text=True, check=True)
            args = result.stdout.splitlines()
        for flag, value in {'--seed': '20261117', '--dtype': 'bfloat16', '--max-model-len': '262144',
                            '--tensor-parallel-size': '1', '--reasoning-parser': 'qwen3',
                            '--tool-call-parser': 'qwen3_coder'}.items():
            self.assertEqual(args[args.index(flag) + 1], value)
        effort = json.loads(args[args.index('--reasoning-effort-map') + 1])
        self.assertEqual(effort, {'high': 'xhigh', 'max': 'xhigh'})
        self.assertIn('--enable-auto-tool-choice', args)
