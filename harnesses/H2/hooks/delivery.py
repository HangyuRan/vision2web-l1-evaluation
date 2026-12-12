#!/usr/bin/env python3
"""Keep requested deployment files on the task's critical path."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import sys
import time

WORKSPACE = Path("/workspace")
VISUAL = ".claude/skills/visual-inspection/scripts/visual.py"
BROWSER = ".claude/skills/browser-check/scripts/check.py"
EVENTS = {"UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop"}
PREVIEW_READY = "Responsive preview ready: desktop, tablet, mobile"
PREVIEW_REFINEMENT_SECONDS = 12 * 60
MESSAGES = {
    "build": "Complete the responsive first pass and its local checks, then create and verify /workspace/start.sh.",
    "launch": "Review the comparison boards and exercise the required controls, then create and verify /workspace/start.sh before further visual tuning.",
    "verify": "Free the preview port and verify /workspace/start.sh, then finish the requested delivery files.",
    "document": "The launcher served the page from an idle port. Write the requested README.md now.",
    "finish": "Use the remaining tool calls for checks and repairs that affect delivery, then finish.",
}


def state_path(session_id):
    identity = hashlib.sha256(session_id.encode()).hexdigest()
    return Path("/tmp") / f"delivery-{os.getuid()}-{identity}.json"


def requested_files(prompt):
    if not isinstance(prompt, str) or "/workspace/start.sh" not in prompt or not re.search(
        r"\b(deliverables?|generate|produce|create|must)\b", prompt, re.IGNORECASE
    ):
        return []
    return ["start.sh", "README.md"] if re.search(r"\bREADME\.md\b", prompt) else ["start.sh"]


def signature(name):
    path = WORKSPACE / name
    try:
        if path.is_file():
            stat = path.stat()
            if stat.st_size:
                return [stat.st_ino, stat.st_size, stat.st_mtime_ns]
    except FileNotFoundError:
        pass
    return None


def image_measurement(source):
    return bool(isinstance(source, str) and "Image.open(" in source
                and re.search(r"(?:prototypes/|site-preview[^/]*/|(?:desktop|tablet|mobile)\.png)", source)
                and not re.search(r"\b(os|subprocess|shutil)\b|\b(save|write\w*|exec|eval)\s*\(|(?<!\.)\bopen\s*\(", source))


def scratch_script(path):
    return (path.suffix == ".py" and ".." not in path.parts
            and any(path.is_relative_to(parent) for parent in (Path("/tmp"), WORKSPACE / ".scratch")))


def pure_inspection(command, preview_done):
    """Recognize standalone image measurements and full visual preview reruns."""
    command = command.strip()
    inline = re.fullmatch(
        r"(?:cd /(?:tmp|workspace)(?:/[\w.-]+)* && )?python3?\s+-?\s*<<\s*['\"]?(\w+)['\"]?\n(.*)\n\1",
        command, re.DOTALL,
    )
    if inline:
        return image_measurement(inline[2])
    if "$" in command or "\x60" in command:
        return False

    command = re.sub(r"(?<=\s)2>&1(?=\s|$)", "", command)
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|<>\n")
        lexer.whitespace = " \t\r"
        lexer.whitespace_split = True
        lexer.commenters = ""
        words = list(lexer)
    except ValueError:
        return False
    cwd = WORKSPACE
    if words[:1] == ["cd"] and words[2:3] == ["&&"]:
        cwd = WORKSPACE / words[1]
        words = words[3:]
    if "|" in words:
        pipe = words.index("|")
        if words[pipe + 1:pipe + 2] not in (["tail"], ["head"]) or not all(
                re.fullmatch(r"-?\d+|-n", word) for word in words[pipe + 2:]):
            return False
        words = words[:pipe]
    if any(word and set(word) <= set(";&|<>\n") for word in words):
        return False
    if words[:1] == ["timeout"] and len(words) > 2 and words[1].isdigit():
        words = words[2:]
    if len(words) < 2 or words[0] not in {"python", "python3"}:
        return False
    program, args = cwd / words[1], words[2:]
    if program == WORKSPACE / VISUAL:
        return bool(args and args[0] in {"crop", "compare"})
    if program == WORKSPACE / BROWSER:
        flags = {arg.split("=", 1)[0] for arg in args if arg.startswith("--")}
        return (preview_done and "--reference" in flags and bool(flags & {"--root", "--url"})
                and not flags & {"--start", "--actions", "--reveal", "--selector", "--wait-for", "--help"}
                and ("--view" not in flags or all(name in args or f"--view={name}" in args
                                                  for name in ("desktop", "tablet", "mobile"))))
    if words[1] == "-c" and len(args) == 1:
        return image_measurement(args[0])
    if scratch_script(program) and program.is_file() and scratch_script(program.resolve()):
        with program.open() as handle:
            return image_measurement(handle.read(16384))
    return False


def response(event, **fields):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, **fields}}))


def remember_checks(data, state, launcher, now):
    command = (data.get("tool_input") or {}).get("command", "")
    result = data.get("tool_response")
    if isinstance(result, dict):
        if result.get("interrupted"):
            return
        result = result.get("stdout")
    if not isinstance(result, str) or not isinstance(command, str) or BROWSER not in command:
        return
    lines = result.splitlines()
    if PREVIEW_READY in lines and ("--root" in command or "--url" in command):
        if state["previewed_at"] is None:
            state["previewed_at"] = now
    if launcher and "--start" in command and f"Launcher verified: {WORKSPACE / 'start.sh'}" in lines:
        state["verified"] = launcher


def process_event(data, state, now):
    event = data["hook_event_name"]
    files = {name: signature(name) for name in state["files"]}
    missing = [name for name, stamp in files.items() if not stamp]
    if event == "Stop":
        if missing and not state["blocked"]:
            state["blocked"] = True
            print("Required delivery files are missing or empty: " + ", ".join(missing) +
                  ". Finish the requested delivery steps.", file=sys.stderr)
            return 2
        return 0

    launcher = files.get("start.sh")
    if event == "PostToolUse" and data.get("tool_name") == "Bash":
        remember_checks(data, state, launcher, now)
    minute = int((now - state["started"]) / 60)
    preview = state["previewed_at"]
    budget_spent = now - preview >= PREVIEW_REFINEMENT_SECONDS if preview is not None else minute >= 60
    current = ""
    if not launcher:
        if preview is not None:
            current = "launch"
        elif minute >= 30:
            current = "build"
    elif missing:
        if state["verified"] == launcher:
            current = "document"
        elif preview is not None or minute >= 60:
            current = "verify"
    elif minute >= 105:
        current = "finish"

    gated = current in {"document", "finish"} or bool(missing and current and budget_spent)
    if event == "PreToolUse" and gated:
        inputs = data.get("tool_input") or {}
        tool = data.get("tool_name")
        if tool == "Bash":
            command = inputs.get("command")
            inspect = isinstance(command, str) and pure_inspection(command, preview is not None)
        else:
            path = inputs.get("file_path")
            inspect = (tool == "Write" and isinstance(path, str) and scratch_script(WORKSPACE / path)
                       and image_measurement(inputs.get("content")))
        if inspect:
            response(event, permissionDecision="deny", permissionDecisionReason=MESSAGES[current])

    if event == "PostToolUse" and current:
        checkpoint = current + ("-60" if current == "build" and minute >= 60 else "")
        if checkpoint not in state["notified"]:
            state["notified"].append(checkpoint)
            response(event, additionalContext=f"{minute} minutes elapsed. {MESSAGES[current]}")
    return 0


def private_opener(path, flags):
    return os.open(path, flags, 0o600)


def main():
    data = json.load(sys.stdin)
    if not isinstance(data, dict) or data.get("cwd") != str(WORKSPACE):
        return 0
    event, session = data.get("hook_event_name"), data.get("session_id")
    if event not in EVENTS or not isinstance(session, str) or not session:
        return 0
    path = state_path(session)
    now = time.monotonic()
    if event == "UserPromptSubmit":
        files = requested_files(data.get("prompt"))
        if not files:
            return 0
        try:
            with open(path, "x", opener=private_opener) as handle:
                fcntl.flock(handle, fcntl.LOCK_EX)
                json.dump(dict(started=now, files=files, notified=[], blocked=False, verified=None,
                               previewed_at=None), handle)
                handle.flush()
        except FileExistsError:
            pass
        return 0
    if event == "Stop" and data.get("stop_hook_active"):
        return 0
    with path.open("r+") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        state = json.load(handle)
        before = json.dumps(state)
        code = process_event(data, state, now)
        if json.dumps(state) != before:
            handle.seek(0)
            json.dump(state, handle)
            handle.truncate()
        return code


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        # Missing or unusable session data leaves the CLI able to continue and stop.
        raise SystemExit(0)
