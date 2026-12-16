#!/usr/bin/env python3
"""PostToolUse(Write|Edit): nudge early delivery packaging when the site
exists but start.sh/README.md are missing, or index.html is nested. State
in /tmp only; fast, offline, always exits 0."""
import json, os, sys, time

WS = "/workspace"
SKIP = {".claude", "prototypes", "resources", ".git", "node_modules"}
COOLDOWN = 300.0

def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        data = {}
    msgs = []
    try:
        path = (data.get("tool_input") or {}).get("file_path") or ""
        if path.startswith(WS + "/") and not any(s in path.split("/") for s in SKIP):
            missing = [n for n, p in (("start.sh", WS + "/start.sh"),
                                      ("README.md", WS + "/README.md"))
                       if not os.path.exists(p)]
            if missing and os.path.exists(WS + "/index.html"):
                msgs.append("Delivery reminder: the site exists but %s is missing. "
                            "Invoke Agent(subagent_type=\"delivery-packager\") now, "
                            "then keep refining visuals."
                            % ", ".join("/workspace/" + m for m in missing))
            if not os.path.exists(WS + "/index.html"):
                nested = []
                for dp, dn, fn in os.walk(WS):
                    dn[:] = sorted(d for d in dn if d not in SKIP)
                    rel = os.path.relpath(dp, WS)
                    if (0 if rel == "." else rel.count(os.sep) + 1) >= 3:
                        dn[:] = []
                        continue
                    if "index.html" in fn and rel != ".":
                        nested.append(rel)
                if nested:
                    msgs.append("Delivery warning: index.html exists only in %s — the "
                                "delivery server must serve /workspace root. Ask "
                                "delivery-packager to move the site up."
                                % ", ".join("/workspace/" + n for n in nested))
    except Exception:
        pass
    if msgs:
        try:
            last = float(open("/tmp/.h0_nudge_ts").read() or 0)
        except Exception:
            last = 0.0
        if time.time() - last >= COOLDOWN:
            try:
                open("/tmp/.h0_nudge_ts", "w").write(str(time.time()))
            except Exception:
                pass
            # PostToolUse stdout must be valid JSON; deliver the nudge as
            # additional context via the structured output envelope.
            print(json.dumps({"hookSpecificOutput": {
                "hookEventName": "PostToolUse",
                "additionalContext": "\n".join(msgs)}}))
    sys.exit(0)

main()
