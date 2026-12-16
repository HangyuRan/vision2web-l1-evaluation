#!/usr/bin/env python3
"""Stop: block stopping while core deliverables are missing. Exit 0 when
stop_hook_active, when /workspace is not a site task, or when index.html,
start.sh and README.md all exist; otherwise exit 2 with the gaps named."""
import json, os, sys

REQ = (("index.html", "/workspace/index.html"),
       ("start.sh", "/workspace/start.sh"),
       ("README.md", "/workspace/README.md"))

def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        data = {}
    if data.get("stop_hook_active") or not os.path.isdir("/workspace"):
        sys.exit(0)
    missing = [n for n, p in REQ if not os.path.exists(p)]
    if not missing:
        sys.exit(0)
    print("Cannot stop yet: %s is missing."
          % ", ".join("/workspace/" + m for m in missing), file=sys.stderr)
    if "index.html" in missing:
        print("Finish building the site first (see CLAUDE.md phases), then stop again.",
              file=sys.stderr)
    else:
        print("Invoke Agent(subagent_type=\"delivery-packager\") to create and verify "
              "the cold start, then stop again.", file=sys.stderr)
    sys.exit(2)

main()
