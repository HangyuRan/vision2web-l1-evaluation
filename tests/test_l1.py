"""Exercise the four-condition controller with local files and simulated Slurm receipts."""
from contextlib import redirect_stdout
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
from subprocess import run as run_command
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
loader = SourceFileLoader('l1_controller', str(ROOT / 'l1'))
controller = module_from_spec(spec_from_loader(loader.name, loader))
loader.exec_module(controller)


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


class ControllerTests(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.site = Path(temporary) / 'site.json'
        settings = controller.read_json(ROOT / 'configs/site.example.json')
        settings['storage_root'] = temporary
        write_json(self.site, settings)
        self.enterContext(redirect_stdout(StringIO()))
        self.launch = self.enterContext(patch.object(controller.subprocess, 'run', autospec=True))
        self.launch.side_effect = AssertionError('Unexpected subprocess')
        self.queue = self.enterContext(patch.object(controller.subprocess, 'check_output', autospec=True))
        self.queue.side_effect = AssertionError('Unexpected squeue')

    def cli(self, *args):
        with patch.object(sys, 'argv', ['l1', '--site', str(self.site), *args]):
            controller.main()

    def test_modes_freeze_one_protocol_and_use_independent_harnesses_and_outputs(self):
        runs = [controller.Run(self.site, mode) for mode in ('no-h', 'h0', 'h1', 'h2')]
        for run in runs:
            with controller.controller_lock(run.base):
                self.assertEqual(run.freeze_inference(), run.base / 'site.env')
            self.assertEqual(run.env['V2W_OUTPUT'], run.base / 'inference')
            self.assertEqual(run.env['V2W_CONFIG'], run.protocol / 'actor.json')
            self.assertEqual(run.env['V2W_TASK_LIST'], run.protocol / 'tasks.txt')
            self.assertEqual(run.settings()['evaluation'], str(run.base / 'evaluation'))
            if run.mode == 'no-h':
                self.assertEqual(run.env['V2W_H0_DIR'], '')
                self.assertFalse((run.base / 'h-used').exists())
                self.assertEqual(run.settings()['harness_mounts'], [])
            else:
                snap = run.base / 'h-used'
                self.assertEqual(run.env['V2W_H0_DIR'], snap)
                self.assertEqual((snap / 'orchestrator.md').read_bytes(),
                                 (run.h / 'orchestrator.md').read_bytes())
                self.assertTrue((snap / 'capabilities').is_dir())
        self.assertEqual(len({r.protocol for r in runs}), 1)
        self.assertEqual(len({r.output for r in runs}), 4)
        protocol = runs[0].protocol
        self.assertEqual((protocol / 'tasks.txt').read_bytes(), controller.TASKS.read_bytes())
        self.assertEqual((protocol / 'actor.json').read_bytes(), controller.CONFIG.read_bytes())
        self.assertEqual((protocol / 'evaluation-prompts.py').read_bytes(),
                         (controller.ACTOR / 'vision2web/evaluation/prompts.py').read_bytes())
        self.assertEqual(controller.read_json(protocol / 'judge.json'), runs[0].site['judge'])
        h0, h1, h2 = runs[1:]
        mounts = [['orchestrator.md', '/workspace/CLAUDE.md', 'ro'],
                  ['capabilities', '/workspace/.claude/skills', 'ro']]
        for run in (h0, h1):
            self.assertEqual(run.settings()['harness_mounts'], mounts)
        self.assertEqual(h2.settings()['harness_mounts'], mounts + [
            ['settings.json', '/root/.claude/settings.json', 'ro'],
            ['hooks', '/workspace/.claude/hooks', 'ro']])
        for file in ('settings.json', 'hooks/delivery_checkpoint.py'):
            self.assertEqual((h2.base / 'h-used' / file).read_bytes(), (ROOT / 'harnesses/H2' / file).read_bytes())
        self.assertEqual((protocol / 'runtime-claude.md').read_bytes(),
                         (controller.PORTABLE / 'runtime-claude.md').read_bytes())
        (h0.base / 'h-used/orchestrator.md').write_text('changed snapshot')
        with self.assertRaisesRegex(ValueError, 'Saved harness'):
            h0.freeze_inference()
        self.assertEqual((h1.base / 'h-used/orchestrator.md').read_bytes(),
                         (h1.h / 'orchestrator.md').read_bytes())

    def test_hook_mount_boundary_survives_inference_snapshot(self):
        run = controller.Run(self.site, 'h2')
        run.h = self.site.parent / 'H'
        hooks = run.h / 'hooks'
        hooks.mkdir(parents=True)
        (run.h / 'orchestrator.md').touch()
        (run.h / 'capabilities').mkdir()
        (run.h / 'settings.json').symlink_to(self.site)
        (hooks / 'checkpoint.py').symlink_to('../orchestrator.md')
        with controller.controller_lock(run.base):
            run.freeze_inference()
        snapshot = run.base / 'h-used'
        env = dict(os.environ, V2W_CONTAINER_ENGINE='docker', V2W_CONTAINER_BIN='/bin/echo',
                   V2W_STREAM_LOG_DIR=str(self.site.parent), V2W_H0_DIR=str(snapshot))

        def create():
            return run_command([controller.PORTABLE / 'bin/docker', 'create', 'image'],
                               env=env, capture_output=True, text=True)

        result = create()
        self.assertEqual(result.returncode, 2)
        self.assertIn('H mount source must resolve inside H', result.stderr)
        (snapshot / 'settings.json').unlink()
        result = create()
        self.assertEqual(result.returncode, 2)
        self.assertIn('Hook symlink must stay inside', result.stderr)
        (snapshot / 'hooks/checkpoint.py').unlink()
        result = create()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f'{snapshot}/hooks:/workspace/.claude/hooks:ro', result.stdout)

    def test_allocation_deadline_resubmits_then_reuses_terminal_report(self):
        run = controller.Run(self.site, 'no-h')
        results = iter([75, 0])

        def submit(command, **kwargs):
            self.assertEqual(command, [str(controller.PORTABLE / 'submit.sh'), str(run.base / 'site.env'), '--wait'])
            rc = next(results)
            if rc == 75:
                write_json(run.output / 'progress.json', {'stop_reason': 'allocation_deadline'})
            else:
                write_json(run.output / 'report.json', [{'id': name, 'status': 'timeout'} for name in run.tasks])
            return subprocess.CompletedProcess(command, rc)

        self.launch.side_effect = submit
        self.cli('infer', 'no-h')
        self.assertEqual(self.launch.call_count, 2)
        self.cli('infer', 'no-h')
        self.assertEqual(self.launch.call_count, 2)
        self.queue.assert_not_called()

    def test_infrastructure_errors_stop_without_resubmission(self):
        run = controller.Run(self.site, 'no-h')
        for rc, reason in [(75, 'infrastructure_error'), (2, 'allocation_deadline'), (0, 'incomplete')]:
            with self.subTest(rc=rc, reason=reason):
                write_json(run.output / 'progress.json', {'stop_reason': reason})
                self.launch.reset_mock()
                self.launch.side_effect = [subprocess.CompletedProcess([], rc)]
                with self.assertRaisesRegex(RuntimeError, 'Submission exited'):
                    self.cli('infer', 'no-h')
                self.launch.assert_called_once()

    def test_joined_failed_allocation_stops_without_submitting_a_new_job(self):
        run = controller.Run(self.site, 'no-h')
        control = run.output / '_control'
        (control / 'submissions').mkdir(parents=True)
        (control / 'slurm-job-id').write_text('12345;fixture')
        (control / 'submissions/12345.exit').write_text('75')
        write_json(run.output / 'progress.json', {'stop_reason': 'infrastructure_error'})
        self.queue.side_effect = ['12345\n', '']
        with self.assertRaisesRegex(RuntimeError, 'Recorded job'):
            self.cli('infer', 'no-h')
        self.launch.assert_not_called()

    def test_terminal_receipts_rebuild_missing_report_before_gpu_submission(self):
        run = controller.Run(self.site, 'no-h')
        control = run.output / '_control'
        state = {}
        for index, name in enumerate(reversed(run.tasks)):
            status = ('success', 'failed', 'timeout')[index % 3]
            state[name] = {'status': status, 'attempts': [{'number': 1}]}
            attempt = control / 'attempts' / name / '1'
            write_json(attempt / 'receipt.json', {'status': status})
            (attempt / 'actor-stream.jsonl').write_text('{"type":"result","usage":{"output_tokens":5}}\n')
            (attempt / 'actor-seconds.txt').write_text('1\n')
            workspace = run.output / 'webpage/claude_code' / run.actor['model'] / name
            write_json(workspace / 'results' / (name + '.json'), {'status': status})
            if status == 'success':
                (workspace / 'start.sh').touch()
        write_json(control / 'state.json', {'projects': state})
        report = run.output / 'report.json'
        self.assertFalse(report.exists())
        self.cli('infer', 'no-h')
        rows = controller.read_json(report)
        self.assertEqual([r['id'] for r in rows], run.tasks)
        self.assertEqual([r['status'] for r in rows], [state[n]['status'] for n in run.tasks])
        self.assertTrue(all(r['attempts'][0]['usage']['tokens'] == {'output_tokens': 5} for r in rows))
        self.launch.assert_not_called()
        self.queue.assert_not_called()

    def test_evaluate_checks_frozen_environment_judge_and_prompt(self):
        run = controller.Run(self.site, 'no-h')
        with controller.controller_lock(run.base):
            run.freeze_inference()
        for key, field in [('judge', 'base_url'), ('paths', 'datasets')]:
            with self.subTest(key=key):
                changed = controller.read_json(self.site)
                changed[key][field] += '/changed'
                write_json(self.site, changed)
                with self.assertRaisesRegex(ValueError, 'saved comparison'):
                    self.cli('evaluate', 'h1', '--check')
                write_json(self.site, run.site)
        (run.protocol / 'evaluation-prompts.py').write_text('changed prompt')
        with self.assertRaisesRegex(ValueError, 'Evaluation prompt'):
            self.cli('evaluate', 'no-h', '--check')
        self.launch.assert_not_called()

    def test_judge_credential_only_reaches_scoring_for_selected_mode(self):
        run = controller.Run(self.site, 'h1')
        environment = {'V2W_VISUAL_API_KEY': 'fixture', 'OPENAI_API_KEY': 'unrelated'}
        with patch.dict(os.environ, environment):
            self.launch.side_effect = None
            self.cli('evaluate', 'h1', '--check')
            self.cli('evaluate', 'h1', '--retry-judge-errors')
        check, score = self.launch.call_args_list
        for call in (check, score):
            command, = call.args
            self.assertEqual(command[command.index('--input') + 1], run.output)
            self.assertEqual(command[command.index('--output') + 1], run.base / 'evaluation')
            self.assertNotIn('OPENAI_API_KEY', call.kwargs['env'])
        self.assertIn('--check', check.args[0])
        self.assertNotIn(controller.JUDGE_KEY, check.kwargs['env'])
        self.assertIn('--run', score.args[0])
        self.assertIn('--retry-judge-errors', score.args[0])
        self.assertEqual(score.kwargs['env'][controller.JUDGE_KEY], 'fixture')


if __name__ == '__main__':
    unittest.main()
