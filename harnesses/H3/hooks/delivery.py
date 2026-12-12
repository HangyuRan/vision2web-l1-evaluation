#!/usr/bin/env python3
"""Keep requested deployment files on the task's critical path."""
import ast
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
    "launch": "Use the existing boards and finish control checks with browser-check --no-screenshots, then write /workspace/start.sh.",
    "verify": "Free port 3000 and run browser-check --start /workspace/start.sh --no-screenshots.",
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


def scratch_path(path):
    scratch_names = {"scratch", ".scratch", "crops", "logs", "site-check", "bc-tmp"}
    return (any(path.is_relative_to(parent) for parent in (Path("/tmp"), Path("/dev/shm")))
            or bool(scratch_names.intersection(path.parts[:-1])))


def image_measurement(source, cwd):
    """Recognize prototype or screenshot probes with only scratch image outputs."""
    if not isinstance(source, str) or not re.search(
        r"Image\.open\s*\(", source
    ) or not re.search(r"prototypes/|site-(?:preview|check)|(?:desktop|tablet|mobile)\.png", source):
        return False
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id in {"eval", "exec", "open"}:
            return False
        if isinstance(func, ast.Attribute):
            if func.attr.startswith("write"):
                return False
            if func.attr == "save" and not (
                node.args and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
                and scratch_path((cwd / node.args[0].value).resolve())
            ):
                return False
    return not re.search(r"\b(?:os|subprocess|shutil)\b", source)


def scratch_script(path):
    return path.suffix == ".py" and scratch_path(path.resolve())


HEREDOC = re.compile(
    r"""(?m)^(?P<prefix>[^\n]*?)<<-?[ \t]*['"]?(?P<marker>[A-Za-z_]\w*)['"]?(?P<suffix>[^\n]*)\n"""
    r"(?P<body>[\s\S]*?)^\t*(?P=marker)[ \t]*$"
)
SEPARATORS = re.compile(r"^[;&|\n]+$")


def shell_steps(command, cwd):
    """Read common measurement and logging syntax. Unrecognized shell stays open."""
    command = command.replace("\\\n", "")
    documents = {}

    # Keep the Python body opaque to the shell tokenizer.
    def detach(match):
        name = f"__delivery_heredoc_{len(documents)}__"
        documents[name] = match["body"]
        return f"{match['prefix']} {name} {match['suffix']}"

    command = HEREDOC.sub(detach, command)
    command = re.sub(r"(?<![\w])2>&1(?=\s|$)", "", command)
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|<>\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        words = list(lexer)
    except ValueError:
        return []
    steps = []
    begin = 0
    for end, word in enumerate(words + [";"]):
        if not SEPARATORS.fullmatch(word):
            continue
        parts = words[begin:end]
        begin = end + 1
        if not parts:
            continue
        plain, redirects = [], []
        index = 0
        while index < len(parts):
            token = parts[index]
            if token in {">", ">>", "<"} and index + 1 < len(parts):
                if plain and plain[-1] in {"1", "2"}:
                    plain.pop()
                redirects.append((token, parts[index + 1]))
                index += 2
            else:
                plain.append(token)
                index += 1
        body = next((documents[part] for part in plain if part in documents), None)
        plain = [part for part in plain if part not in documents]
        if plain[:1] == ["timeout"] and len(plain) > 2 and plain[1].isdigit():
            plain = plain[2:]
        steps.append((plain, redirects, body, cwd))
        if len(plain) == 2 and plain[0] == "cd" and "$" not in plain[1]:
            cwd = (cwd / plain[1]).resolve()
    return steps


def checker_args(words, cwd):
    if len(words) >= 2 and words[0] in {"python", "python3"} and (
        cwd / words[1]
    ).resolve() == WORKSPACE / BROWSER:
        return words[2:]
    return []


def option(args, flag):
    for index, word in enumerate(args):
        if word.startswith(flag + "="):
            return word.split("=", 1)[1]
        if word == flag and index + 1 < len(args):
            return args[index + 1]
    return None


def pure_inspection(command, cwd, preview_done, launcher_verified):
    if re.search(r"(?<!\\)(?:\$\(|\x60)", command):
        return False
    inspected = False
    sources = {}
    for words, redirects, body, directory in shell_steps(command, cwd):
        if not words or any(
            operator == "<" or ("$" in target or "`" in target)
            or not (target == "/dev/null" or scratch_path((directory / target).resolve()))
            for operator, target in redirects
        ):
            return False
        tool = words[0]
        if tool == "cat" and body and len(redirects) == 1:
            path = (directory / redirects[0][1]).resolve()
            if len(words) == 1 and scratch_script(path) and image_measurement(body, directory):
                sources[path] = body
                inspected = True
                continue
            return False
        if tool in {"cd", "echo", "printf", "head", "tail", "cat", "stat", "ls", "sleep"} and body is None:
            continue
        if tool == "mkdir" and len(words) >= 3 and words[1] == "-p" and all(
            scratch_path((directory / target / "placeholder").resolve()) for target in words[2:]
        ):
            continue
        if tool not in {"python", "python3"}:
            return False
        if body is not None:
            measured = image_measurement(body, directory)
        elif len(words) < 2:
            return False
        elif words[1] == "-c":
            measured = len(words) == 3 and image_measurement(words[2], directory)
        else:
            program = (directory / words[1]).resolve()
            args = checker_args(words, directory)
            flags = {arg.split("=", 1)[0] for arg in args if arg.startswith("--")}
            if program == WORKSPACE / VISUAL:
                measured = words[2:3] in (["crop"], ["compare"])
            elif args:
                measured = (not flags & {"--no-screenshots", "--wait-for", "--capture-revealed", "--help"}
                            and ((preview_done and bool(flags & {"--root", "--url"}))
                                 or (launcher_verified and "--start" in flags and "--reference" in flags)))
            elif scratch_script(program) and (program in sources or program.is_file()):
                source = sources.get(program)
                if source is None:
                    with program.open() as handle:
                        source = handle.read(16384)
                measured = image_measurement(source, directory)
            else:
                measured = False
        if not measured:
            return False
        inspected = True
    return inspected


def response(event, **fields):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, **fields}}))


def remember_checks(data, state, launcher, now, cwd):
    command = (data.get("tool_input") or {}).get("command", "")
    result = data.get("tool_response")
    if isinstance(result, dict):
        if result.get("interrupted"):
            return
        result = result.get("stdout")
    if not isinstance(result, str) or not isinstance(command, str) or BROWSER not in command:
        return
    lines = result.splitlines()
    for words, _, _, directory in shell_steps(command, cwd):
        args = checker_args(words, directory)
        if PREVIEW_READY in lines and (option(args, "--root") or option(args, "--url")):
            if state["previewed_at"] is None:
                state["previewed_at"] = now
        start = option(args, "--start")
        if launcher and start and (directory / start).resolve() == WORKSPACE / "start.sh":
            if f"Launcher verified: {WORKSPACE / 'start.sh'}" in lines:
                state["verified"] = launcher


def process_event(data, state, now):
    event = data["hook_event_name"]
    cwd = Path(data["cwd"])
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
        remember_checks(data, state, launcher, now, cwd)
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
            inspect = isinstance(command, str) and pure_inspection(
                command, cwd, preview is not None, current == "document")
        else:
            path = inputs.get("file_path")
            inspect = (tool == "Write" and isinstance(path, str) and scratch_script(cwd / path)
                       and image_measurement(inputs.get("content"), cwd))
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
    if not isinstance(data, dict) or not isinstance(data.get("cwd"), str):
        return 0
    cwd = Path(data["cwd"])
    if not cwd.is_absolute():
        return 0
    event, session = data.get("hook_event_name"), data.get("session_id")
    if event not in EVENTS or not isinstance(session, str) or not session:
        return 0
    path = state_path(session)
    now = time.monotonic()
    if event == "UserPromptSubmit":
        files = requested_files(data.get("prompt"))
        if not files or not cwd.resolve().is_relative_to(WORKSPACE):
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
