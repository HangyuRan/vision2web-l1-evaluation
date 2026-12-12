#!/usr/bin/env python3
"""Protect the delivery milestones for prompts requesting a workspace launcher."""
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
MESSAGES = {
    "build": "Complete the responsive first pass and its local checks, then create and verify /workspace/start.sh.",
    "verify": "Verify /workspace/start.sh from an idle port, then complete the requested README.md.",
    "document": "The launcher served the page from an idle port. Write the requested README.md now.",
    "finish": "Use the remaining tool calls for checks and repairs that affect delivery, then finish.",
}


def state_path(session_id):
    identity = hashlib.sha256(session_id.encode()).hexdigest()
    return Path("/tmp") / f"h1-delivery-{os.getuid()}-{identity}.json"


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


def phase(state, minute, launcher, missing):
    if not launcher and minute >= 30:
        return "build"
    if "README.md" in missing and launcher:
        if state["verified"] == launcher:
            return "document"
        if minute >= 60:
            return "verify"
    if minute >= 105:
        return "finish"
    return ""


def pure_inspection(command):
    """Recognize standalone visual inspection. Leave mixed work and custom tools available."""
    command = command.strip()
    # Common inline read-only pixel scans. Only accept a single complete heredoc.
    inline = re.fullmatch(
        r"(?:cd /(?:tmp|workspace) && )?python3? - <<\s*['\"]?(\w+)['\"]?\n(.*)\n\1",
        command, re.DOTALL,
    )
    if inline:
        source = inline[2]
        return ("Image.open(" in source and "prototypes/" in source
                and not re.search(r"\b(os|subprocess|shutil)\b|\b(save|write\w*|exec|eval)\s*\(|(?<!\.)\bopen\s*\(", source))
    if "$" in command or "`" in command:
        return False
    # Allow a directory prefix and output trimming around a mounted visual command.
    command = re.sub(r"(?<=\s)2>&1(?=\s|$)", "", command)
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|<>")
        lexer.whitespace_split = True
        words = list(lexer)
    except ValueError:
        return False
    if "&&" in words and words.index("&&") == 2 and words[0] == "cd":
        words = words[3:]
    if "|" in words:
        pipe = words.index("|")
        if words[pipe + 1:pipe + 2] not in (["tail"], ["head"]):
            return False
    else:
        pipe = len(words)
    return (len(words) >= 3 and words[0] in {"python", "python3"}
            and words[1] in {VISUAL, "./" + VISUAL, str(WORKSPACE / VISUAL)}
            and words[2] in {"crop", "compare"}
            and not any(word and set(word) <= set(";&|<>") and word != "|" for word in words[3:])
            and words.count("|") <= 1)


def response(event, **fields):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, **fields}}))


def remember_launcher(data, state, launcher):
    inputs = data.get("tool_input") or {}
    command = inputs.get("command", "")
    result = data.get("tool_response")
    if isinstance(result, dict):
        if result.get("interrupted"):
            return
        result = result.get("stdout")
    if (launcher and isinstance(result, str) and BROWSER in command and "--start" in command
            and f"Launcher verified: {WORKSPACE / 'start.sh'}" in result.splitlines()):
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
        remember_launcher(data, state, launcher)
    minute = int((now - state["started"]) / 60)
    current = phase(state, minute, launcher, missing)
    if event == "PreToolUse" and current and data.get("tool_name") == "Bash":
        command = (data.get("tool_input") or {}).get("command", "")
        if isinstance(command, str) and pure_inspection(command):
            response(event, permissionDecision="deny", permissionDecisionReason=MESSAGES[current])
    if event == "PostToolUse" and current:
        # Repeat the build checkpoint at 60 minutes if the launcher is still absent.
        checkpoint = current + ("-60" if current == "build" and minute >= 60 else "")
        if checkpoint not in state["notified"]:
            state["notified"].append(checkpoint)
            response(event, additionalContext=f"{minute} minutes elapsed. {MESSAGES[current]}")
    return 0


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
                json.dump(dict(started=now, files=files, notified=[], blocked=False, verified=None), handle)
        except FileExistsError:
            pass
        return 0
    if event == "Stop" and data.get("stop_hook_active"):
        return 0
    with path.open("r+") as handle_file:
        fcntl.flock(handle_file, fcntl.LOCK_EX)
        state = json.load(handle_file)
        before = json.dumps(state)
        code = process_event(data, state, now)
        if json.dumps(state) != before:
            handle_file.seek(0)
            json.dump(state, handle_file)
            handle_file.truncate()
        return code


def private_opener(path, flags):
    return os.open(path, flags, 0o600)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        # Missing or unusable session data leaves the CLI able to continue and stop.
        raise SystemExit(0)
