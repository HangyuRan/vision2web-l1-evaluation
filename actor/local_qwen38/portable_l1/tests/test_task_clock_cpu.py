"""Run the portable CPU worker against the local SSE fixture, with an intentional Actor timeout.

Run with the benchmark Python interpreter and a preloaded Actor image. Select the
Podman storage using V2W_PODMAN_ROOT / V2W_PODMAN_RUNROOT. --h accepts the same
mapped directory as V2W_H0_DIR. This smoke test never contacts a model provider.
"""
import argparse
import http.server
import json
import math
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

PORTABLE = Path(__file__).resolve().parents[1]
from sse_fixture import API

INSTRUCTIONS = """## Runtime Environment

Task timing information is available at /workspace/.runtime/task_clock.json.
The file contains start_timestamp, deadline_timestamp, and time_budget_seconds.
All timestamps are Unix timestamps in seconds."""
CLOCK_PATH = '/workspace/.runtime/task_clock.json'


class ClockAPI(API):
    """Drive real Read/Bash tools from instructions observed on the API wire."""

    def response_block(self, request):
        state = self.server.observations
        messages = request['messages']
        if not any(tool['name'] == 'Read' for tool in request.get('tools', [])):
            return {'type': 'text', 'text': 'CPU fixture'}

        blocks = [block for msg in messages if isinstance(msg['content'], list)
                  for block in msg['content'] if isinstance(block, dict)]
        previous = {b['tool_use_id']: b for b in blocks if b.get('type') == 'tool_result'}
        received = time.time()
        try:
            if 'toolu_clock_read' not in previous:
                state['first_request_timestamp'] = received
                instructions = next((b['text'] for b in blocks
                                     if b.get('type') == 'text' and INSTRUCTIONS in b['text']), '')
                source_line = instructions.partition(INSTRUCTIONS)[0].rstrip().split('\n')[-1]
                source = re.search(r'(?:~|/root)/\.claude/CLAUDE\.md[^\n]*', source_line)
                assert source, 'First Actor request did not contain the user-level instructions'
                state['source_in_first_request'] = source.group()
                state['instructions_in_first_request'] = INSTRUCTIONS
                path = re.search(r'available at (\S+\.json)\.', instructions).group(1)
                return {'type': 'tool_use', 'id': 'toolu_clock_read', 'name': 'Read',
                        'input': {'file_path': path}}

            if 'toolu_clock_compute' not in previous:
                read = previous['toolu_clock_read']
                assert not read.get('is_error'), read
                state['read_result'] = read['content']
                deadline = re.search(r'"deadline_timestamp"\s*:\s*([0-9.]+)',
                                     str(read['content'])).group(1)
                program = ('import json, time, math; now=time.time(); '
                           f'print(json.dumps(dict(unix_seconds=now, remaining_seconds=math.floor({deadline}-now))))')
                state['bash_requested_timestamp'] = received
                return {'type': 'tool_use', 'id': 'toolu_clock_compute', 'name': 'Bash',
                        'input': {'command': 'python -c ' + shlex.quote(program),
                                  'description': 'Calculate remaining seconds from the task deadline'}}

            computed = previous['toolu_clock_compute']
            assert not computed.get('is_error'), computed
            content = computed['content']
            if isinstance(content, list):
                content = '\n'.join(b.get('text', '') for b in content)
            state['bash_result'] = json.loads(content)
            state['bash_result_timestamp'] = received
            # Keep the last model request open until the actual timeout kills the CLI.
            # EOF at the host endpoint independently timestamps the in-container teardown.
            self.connection.settimeout(self.server.budget + 10)
            try:
                assert self.connection.recv(1) == b'', 'Unexpected data after final request'
            except ConnectionResetError:
                pass
            state['client_disconnect_timestamp'] = time.time()
            return None
        except (AssertionError, AttributeError, ValueError, socket.timeout) as error:
            state['fixture_error'] = str(error)
            return {'type': 'text', 'text': 'CPU fixture stopped'}


def run(output, budget, h):
    evidence = {}
    output.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix='cpu-', dir=output))
    project = 'clock-fixture'
    data = run_dir / 'dataset/webpage' / project
    (data / 'prototypes').mkdir(parents=True)
    (data / 'workflow.json').write_text('[]\n')
    workspace = run_dir / 'webpage/claude_code/Qwen3.8-27B' / project
    workspace.mkdir(parents=True)
    for directory in ['trace', 'file-history', 'tmp']:
        (run_dir / directory).mkdir(mode=0o700)

    with tempfile.TemporaryDirectory() as temp, http.server.ThreadingHTTPServer(('127.0.0.1', 0), ClockAPI) as server:
        key = Path(temp) / 'dummy-key'
        key.write_text('local-cpu-test-token')
        server.observations, server.budget = evidence, budget
        threading.Thread(target=server.serve_forever, daemon=True).start()
        env = dict(os.environ, V2W_CONTAINER_ENGINE='podman', V2W_CONTAINER_BIN=shutil.which('podman'),
                   V2W_SANDBOX_IMAGE=os.getenv('V2W_SANDBOX_IMAGE', 'localhost/vision2web-l1:cc2.1.221'),
                   V2W_DATASETS_DIR=str(run_dir / 'dataset'), V2W_BIND_WORKSPACE=str(workspace),
                   V2W_BIND_TRACE=str(run_dir / 'trace'), V2W_STREAM_LOG_DIR=str(run_dir),
                   V2W_API_KEY_FILE=str(key), V2W_ACTOR_HOST='10.0.2.2',
                   V2W_CONTAINER_SUFFIX=f'clock-{os.getpid()}', V2W_H0_DIR=str(h) if h else '',
                   PATH=str(PORTABLE / 'bin') + os.pathsep + os.environ['PATH'])
        for name in ['no_proxy', 'NO_PROXY']:
            env[name] = ','.join(filter(None, [env.get(name), '127.0.0.1', '10.0.2.2']))
        worker_receipt = run_dir / 'worker.json'
        with (run_dir / 'worker.log').open('w') as log:
            result = subprocess.run([sys.executable, '-u', str(PORTABLE / 'worker.py'), '--project', project,
                                     '--results', str(run_dir), '--port', str(server.server_port),
                                     '--timeout', str(budget), '--receipt', str(worker_receipt)],
                                    env=env, cwd=PORTABLE.parents[1], stdout=log, stderr=subprocess.STDOUT,
                                    timeout=budget + 240)
        server.shutdown()

    evidence['worker_returncode'] = result.returncode
    evidence['run_directory'] = str(run_dir)
    evidence['model_transport'] = 'local scripted SSE fixture; real Claude Code CLI and container tools'
    (run_dir / 'observations.json').write_text(json.dumps(evidence, indent=2) + '\n')
    assert 'fixture_error' not in evidence, evidence
    worker = json.loads(worker_receipt.read_text())
    assert worker['status'] == 'timeout' and result.returncode == 1, (worker.get('error'), run_dir)
    clock = json.loads((workspace / CLOCK_PATH.removeprefix('/workspace/')).read_text())
    start, deadline = clock['start_timestamp'], clock['deadline_timestamp']
    assert clock['time_budget_seconds'] == budget and math.isclose(deadline-start, budget, rel_tol=0, abs_tol=1e-5)
    assert start <= evidence['first_request_timestamp'] < deadline
    prompt, = (run_dir / 'tmp').glob('v2w_prompt_*.txt')
    assert CLOCK_PATH not in prompt.read_text()
    preflight = run_dir / 'dependency-preflight.log'
    assert 'Exit code: 0' in preflight.read_text() and preflight.stat().st_mtime <= start
    assert abs(worker['actor_seconds'] - budget) < 0.5
    container = 'webpage_' + project + '_claude_code_Qwen3.8-27B-' + env['V2W_CONTAINER_SUFFIX']
    container_status = subprocess.run([str(PORTABLE / 'bin/docker'), 'container', 'exists', container], env=env)
    assert container_status.returncode == 1, 'Timed-out container was not removed'
    read = str(evidence['read_result'])
    for name, value in clock.items():
        assert float(re.search(r'"' + name + r'"\s*:\s*([0-9.]+)', read).group(1)) == value
    now, remaining = evidence['bash_result']['unix_seconds'], evidence['bash_result']['remaining_seconds']
    before, after = evidence['bash_requested_timestamp'], evidence['bash_result_timestamp']
    assert before <= now <= after < deadline
    assert math.floor(deadline-after) <= remaining <= math.floor(deadline-before)
    assert remaining == math.floor(deadline-now)
    offset = evidence['client_disconnect_timestamp'] - deadline
    assert -0.1 <= offset < 3, f'Actor disconnect {offset:.3f}s from deadline'
    evidence.update(clock=clock, host_remaining_seconds_at_reply=deadline-after,
                    timeout_disconnect_offset_seconds=offset, worker_status=worker['status'],
                    actor_seconds=worker['actor_seconds'], dependency_seconds=worker['dependency_seconds'],
                    preflight_log_timestamp=preflight.stat().st_mtime, container_removed=True,
                    task_prompt_contains_clock_path=False, h_mount=str(h), passed=True)
    report = json.dumps(evidence, indent=2) + '\n'
    (output / 'receipt.json').write_text(report)
    print(report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--h', type=Path)
    parser.add_argument('--budget', type=int, default=20)
    options = parser.parse_args()
    run(options.output.resolve(), options.budget, options.h.resolve() if options.h else None)
