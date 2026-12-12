#!/usr/bin/env python3
"""Report elapsed delivery checkpoints and enforce requested output files on Stop."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time

WORKSPACE = Path("/workspace")
CHECKPOINTS = (30, 60)


def state_path(session_id):
    identity = hashlib.sha256(session_id.encode()).hexdigest()
    return Path("/tmp") / f"h0-delivery-{os.getuid()}-{identity}.json"


def requested_files(prompt):
    if "/workspace/start.sh" not in prompt or not re.search(
        r"\b(deliverables?|generate|produce|create|must)\b", prompt, re.IGNORECASE
    ):
        return []
    files = ["start.sh"]
    if re.search(r"\bREADME\.md\b", prompt):
        files.append("README.md")
    return files


def missing_files(files):
    absent = []
    for name in files:
        path = WORKSPACE / name
        if not path.is_file() or not path.stat().st_size:
            absent.append(name)
    return absent


def main():
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0
    if not isinstance(data, dict) or data.get("cwd") != str(WORKSPACE):
        return 0
    event = data.get("hook_event_name")
    session = data.get("session_id")
    if not isinstance(session, str) or not session or event not in {"UserPromptSubmit", "PostToolUse", "Stop"}:
        return 0
    path = state_path(session)
    now = time.monotonic()
    if event == "UserPromptSubmit":
        files = requested_files(data.get("prompt") or "")
        if not files:
            return 0
        try:
            with open(path, "x", opener=private_opener) as handle:
                json.dump(dict(started=now, files=files, checkpoint=0, blocked=False), handle)
        except FileExistsError:
            pass
        return 0
    if not path.is_file() or event == "Stop" and data.get("stop_hook_active"):
        return 0

    with path.open("r+") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        state = json.load(handle)
        code = 0
        if event == "PostToolUse":
            elapsed = int((now - state["started"]) / 60)
            reached = max((minute for minute in CHECKPOINTS if elapsed >= minute), default=0)
            if reached <= state["checkpoint"]:
                return 0
            state["checkpoint"] = reached
            if "start.sh" in missing_files(["start.sh"]):
                print(json.dumps({"hookSpecificOutput": {
                    "hookEventName": "PostToolUse",
                    "additionalContext": (
                        f"{elapsed} minutes elapsed and the requested /workspace/start.sh is missing. "
                        "Complete the first runnable page and local smoke check, then create and "
                        "verify the launcher before another visual refinement pass."
                    )
                }}))
        else:
            missing = missing_files(state["files"])
            if not missing or state["blocked"]:
                return 0
            state["blocked"] = True
            print("Required delivery files are missing or empty: " + ", ".join(missing) +
                  ". Finish the requested delivery steps and verify any new launcher.", file=sys.stderr)
            code = 2
        handle.seek(0)
        json.dump(state, handle)
        handle.truncate()
        return code


def private_opener(path, flags):
    return os.open(path, flags, 0o600)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, TypeError, KeyError):
        # Missing or stale session data must leave the CLI able to continue and stop.
        raise SystemExit(0)
