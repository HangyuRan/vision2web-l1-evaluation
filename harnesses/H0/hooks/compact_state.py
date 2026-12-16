#!/usr/bin/env python3
"""PreCompact: checkpoint durable state to /tmp/h0_context.json — shallow
workspace file list, deliverable flags, last capture/diff summaries."""
import json, os, sys

WS = "/workspace"
SKIP = {".claude", "prototypes", "resources", ".git", "node_modules"}

def walk(limit=3, cap=400):
    out = []
    for dp, dn, fn in os.walk(WS):
        dn[:] = sorted(d for d in dn if d not in SKIP)
        rel = os.path.relpath(dp, WS)
        if (0 if rel == "." else rel.count(os.sep) + 1) >= limit:
            dn[:] = []
            continue
        for f in sorted(fn):
            out.append(os.path.relpath(os.path.join(dp, f), WS))
            if len(out) >= cap:
                return out
    return out

def load(p):
    try:
        return json.load(open(p))
    except Exception:
        return None

def main():
    st = {"files": walk(),
          "index_html": os.path.exists(WS + "/index.html"),
          "start_sh": os.path.exists(WS + "/start.sh"),
          "readme": os.path.exists(WS + "/README.md"),
          "delivery_verified": os.path.exists("/tmp/.h0_delivery_verified"),
          "last_capture": load("/tmp/h0/last_capture.json"),
          "last_diff": load("/tmp/h0/last_diff.json")}
    try:
        with open("/tmp/h0_context.json", "w") as f:
            json.dump(st, f)
    except Exception:
        pass
    sys.exit(0)

main()
