"""Deploy a generated webpage and capture the three native viewport sizes."""
import asyncio
import os
from pathlib import Path
import socket
import tempfile

from common import VIEWPORTS
from openai_adapter import ResponsesAdapter, openai_key
from scheduler import atomic_json
from vision2web.core.sandbox import SandboxManager
from vision2web.core.utils import evaluation_command


def failure_hint(text):
    """Persist only known diagnostic categories, never raw provider/CLI text."""
    text = text.lower()
    for hint, signals in (
        ("task_limit", ("resource temporarily unavailable", "pthread_create", "eagain", "newosproc",
                        "unavailable thread resources", "failed to create a thread")),
        ("storage_full", ("no space left", "disk quota exceeded")),
        ("out_of_memory", ("cannot allocate memory", "out of memory")),
        ("container_name_in_use", ("name is already in use", "name is in use")),
        ("dependency_network", ("enotfound", "econnrefused", "eai_again", "enetunreach")),
        ("missing_executable", ("command not found", "executable file not found")),
        ("timeout", ("command timed out",)),
    ):
        if any(signal in text for signal in signals):
            return hint
    return "unknown"


def pid_denials(pid=None):
    """Read the sandbox leaf counter, or host counters up to the limiting ancestor."""
    counters = {}
    try:
        task = pid or "self"
        group = next(line[3:] for line in Path(f"/proc/{task}/cgroup").read_text().splitlines()
                     if line.startswith("0::/"))
        root = Path("/sys/fs/cgroup")
        directory = root / group.lstrip("/")
        for path in ((directory,) if pid else (directory, *directory.parents)):
            if path == root or not path.is_relative_to(root):
                break
            events = path / "pids.events"
            if events.is_file() and (path == directory or (path / "pids.max").read_text().strip() != "max"):
                counters[str(path)] = int(dict(line.split() for line in events.read_text().splitlines())["max"])
    except (OSError, StopIteration, KeyError, ValueError):
        pass
    return counters


CAPTURE = """
import sys
from playwright.sync_api import sync_playwright

width, height = map(int, sys.argv[1:3])
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=True, executable_path="/usr/bin/chromium",
                                         args=["--no-sandbox"])
    page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
    page.goto("http://localhost:3000", wait_until="load", timeout=60000)
    page.screenshot(path="/tmp/v2w-viewport.png", full_page=True, timeout=45000)
    browser.close()
"""


class CheckedSandbox(SandboxManager):
    async def _exec_docker_command(self, cmd, error_msg, timeout=None):
        code, stdout, stderr = await super()._exec_docker_command(cmd, error_msg, timeout)
        if code:
            raise RuntimeError(f"docker {cmd[1]} failed (exit {code}, {failure_hint(stderr)})")
        return code, stdout, stderr

    async def start_container(self, workspace):
        container = self.get_container_id(workspace)
        await self.command("start", container, timeout=120)
        await self.command("cp", str(workspace) + "/.", container + ":/workspace", timeout=300)

    async def stop_container(self, workspace):
        container = self.get_container_id(workspace)
        if container:
            options = ["--ignore", "--time", "0"] if os.environ.get("V2W_CONTAINER_ENGINE") == "podman" else []
            await self.command("rm", "-f", *options, container, timeout=120)
            del self._containers[str(workspace)]

    async def command(self, *args, timeout=60):
        _, stdout, _ = await self._exec_docker_command(["docker", *args], args[0], timeout)
        return stdout

    async def exec(self, container, *args, detached=False, timeout=60):
        options = ["-d"] if detached else []
        return await self.command("exec", *options, "-w", "/workspace", container,
                                  *evaluation_command(*args), timeout=timeout)


class DeploymentFailed(Exception):
    """The deployment ran inside a working sandbox and did not serve a page."""


def increased_denials(before, after):
    return {key: value - before[key] for key, value in after.items()
            if key in before and value > before[key]}


class VisualEngine:
    def __init__(self, image, scorer):
        self.sandbox = CheckedSandbox(image_name=image)
        self.scorer = scorer

    async def close(self):
        await self.scorer.client.close()

    async def deploy(self, container):
        box = self.sandbox
        await box.exec(container, "bash", "-c",
                       "bash start.sh > /tmp/deploy.log 2>&1; echo $? > /tmp/v2w-deploy.exit",
                       detached=True)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 600
        while loop.time() < deadline:
            # A failed HTTP probe is expected during startup. Failure to exec is not.
            probe = await box.exec(container, "sh", "-c",
                                  "command -v curl >/dev/null || exit 127; "
                                  "if curl --max-time 5 -s http://localhost:3000 -o /tmp/v2w-http "
                                  "2>/dev/null && test -s /tmp/v2w-http; then echo ready; "
                                  "else cat /tmp/v2w-deploy.exit 2>/dev/null || true; fi", timeout=15)
            probe = probe.strip()
            if probe == "ready":
                return
            if probe.isdecimal() and int(probe) != 0:
                break
            await asyncio.sleep(5)
        log = await box.exec(container, "sh", "-c",
                             "tail -c 8192 /tmp/deploy.log 2>/dev/null || true", timeout=20)
        hint = failure_hint(log)
        if hint in ("task_limit", "storage_full", "out_of_memory", "dependency_network"):
            raise RuntimeError(f"Sandbox deployment failed ({hint})")
        raise DeploymentFailed

    async def capture(self, original, workspace, views):
        box = self.sandbox
        name = f"webpage_{original.name}_visual"
        host_before = pid_denials()
        leaf, leaf_before = None, {}
        record = dict(status="success", host=socket.gethostname(), capture_errors={})
        stage = "create"
        try:
            container = await box.create_container(original, container_name=name)
            if not container:
                raise RuntimeError("Sandbox creation failed")
            stage = "start_or_copy"
            await box.start_container(original)
            if os.environ.get("V2W_CONTAINER_ENGINE") == "podman":
                leaf = int(await box.command("inspect", "--format", "{{.State.Pid}}", container, timeout=30))
                leaf_before = pid_denials(leaf)
            stage = "deploy"
            await self.deploy(container)
            images = workspace / "test_results/prototypes"
            images.mkdir(parents=True, exist_ok=True)
            for view in views:
                try:
                    width, height = map(str, VIEWPORTS[view])
                    await box.exec(container, "python3", "-c", CAPTURE, width, height, timeout=120)
                    with tempfile.TemporaryDirectory(dir=images) as scratch:
                        capture = Path(scratch) / "capture.png"
                        await box.command("cp", container + ":/tmp/v2w-viewport.png", str(capture), timeout=90)
                        with capture.open("rb") as stream:
                            if stream.read(8) != b"\x89PNG\r\n\x1a\n":
                                raise RuntimeError("Invalid screenshot")
                        capture.replace(images / f"{view}_actual.png")
                except (OSError, RuntimeError):
                    record["capture_errors"][view] = "screenshot_execution_error"
        except DeploymentFailed:
            record["status"] = "deployment_failed"
        except (OSError, RuntimeError, ValueError):
            record.update(status="execution_error", stage=stage)
        finally:
            denials = increased_denials(leaf_before, pid_denials(leaf)) if leaf else {}
            denials.update(increased_denials(host_before, pid_denials()))
            if denials:
                record["pid_denials"] = denials
                if record["status"] != "success" or record["capture_errors"]:
                    record.update(status="execution_error", stage="task_limit")
            try:
                await box.stop_container(original)
            except (OSError, RuntimeError):
                record.update(status="execution_error", stage="cleanup")
        return record

    async def score(self, project, workspace, views):
        images = workspace / "test_results/prototypes"
        for view in views:
            prototype = project / "prototypes" / f"{view}.jpg"
            capture = images / f"{view}_actual.png"
            prototype_b64 = await asyncio.to_thread(self.scorer._encode_image, prototype)
            capture_b64 = await asyncio.to_thread(self.scorer._encode_image, capture)
            scores = await self.scorer.compare_prototype(prototype_b64, capture_b64)
            await asyncio.to_thread(atomic_json, images / f"{view}_scores.json", scores)



def make_engine(image, visual):
    from vision2web.evaluation.visual_scorer import VisualScorer

    scorer = VisualScorer(api_key=openai_key(), base_url=visual["base_url"], visual_model=visual["model"])
    scorer.client = ResponsesAdapter(scorer.client, visual)
    return VisualEngine(image, scorer)
