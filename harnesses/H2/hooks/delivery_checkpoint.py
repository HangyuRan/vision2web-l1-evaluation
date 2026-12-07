"""Prompt-aware delivery checkpoints for an explicitly requested workspace launcher."""
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sys
import time

WORKSPACE = Path("/workspace")
START_REQUEST = re.compile(
    r"\b(?:generate|create|write|provide|produce|deliver)\s+"
    r"(?:[*`]|(?:a|an|the|deployment|launch|launcher|script|self-contained|standalone|"
    r"executable|returning|root|workspace)\s+){0,12}(?:\./|/workspace/)?start\.sh\b",
    re.IGNORECASE,
)
LOCAL_CURL = re.compile(r"\bcurl\b[^\n]*https?://(?:localhost|127\.0\.0\.1)(?=[:/\s'\"]|$)")
HTTP_OK = re.compile(r"(?:^|[\s:=])(?:HTTP/\S+\s+)?2\d\d(?:$|[\s\r\n])")
PREVIEW = (
    "A local preview is responding. Finish the task's initial verification now: "
    "compare each required viewport, check assets, and exercise required interactions. "
    "Then write and test start.sh in the requested order. Reserve further polish for after the launch test."
)
LATE = (
    "The last fifth of the task budget has begun and the requested start.sh is missing. "
    "Get the page running and finish the required initial local checks now. Then write start.sh, "
    "test it on the requested port, and complete the handoff."
)
STOP = (
    "The task explicitly requires /workspace/start.sh and it is missing or empty. "
    "Complete any outstanding initial local verification, then write and test the launcher before finishing."
)


def mark(state, name):
    try:
        (state / name).touch(exist_ok=False)
    except FileExistsError:
        return False
    return True


def launcher_present():
    launcher = WORKSPACE / "start.sh"
    return launcher.is_file() and launcher.stat().st_size > 0


def late():
    try:
        clock = json.loads((WORKSPACE / ".runtime/task_clock.json").read_text())
        budget = float(clock["time_budget_seconds"])
        remaining = float(clock["deadline_timestamp"]) - time.time()
        return math.isfinite(budget) and 0 < remaining <= budget / 5
    except (OSError, ValueError, KeyError, TypeError):
        return False


def preview_responded(event):
    if event.get("tool_name") != "Bash":
        return False
    command = event.get("tool_input", {}).get("command", "")
    response = event.get("tool_response", {})
    if not isinstance(response, dict) or response.get("interrupted"):
        return False
    stdout = response.get("stdout", "")
    stderr = response.get("stderr", "")
    return isinstance(stdout, str) and bool(
        (LOCAL_CURL.search(command) and HTTP_OK.search(stdout))
        or ("probe_page.py" in command and re.search(r"^\S+ http://(?:localhost|127\.0\.0\.1):\d+/\S* HTTP 2\d\d\b", f"{stdout}\n{stderr}", re.M))
    )


def run(event):
    session = event.get("session_id")
    if not isinstance(session, str) or not session:
        return 0
    key = sha256(session.encode()).hexdigest()
    state = Path(f"/tmp/harness-delivery-{key}")
    kind = event.get("hook_event_name")
    if kind == "UserPromptSubmit":
        prompt = event.get("prompt", "")
        request = START_REQUEST.search(prompt)
        if request and not re.search(r"\b(?:do not|never|don.t)\s+$", prompt[:request.start()], re.I):
            state.mkdir(mode=0o700, exist_ok=True)
        return 0
    if not state.is_dir() or launcher_present():
        return 0
    if kind == "Stop":
        if not event.get("stop_hook_active") and mark(state, "stop"):
            print(STOP, file=sys.stderr)
            return 2
        return 0
    if kind == "PostToolUse":
        feedback = None
        if not (state / "late").exists() and late() and mark(state, "late"):
            mark(state, "preview")
            feedback = LATE
        elif preview_responded(event) and mark(state, "preview"):
            feedback = PREVIEW
        if feedback:
            print(json.dumps({"hookSpecificOutput": {
                "hookEventName": kind, "additionalContext": feedback
            }}))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(run(json.load(sys.stdin)))
    except (OSError, ValueError, TypeError, AttributeError):
        pass
