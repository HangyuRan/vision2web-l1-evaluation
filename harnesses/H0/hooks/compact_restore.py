#!/usr/bin/env python3
"""SessionStart(compact): print a short restore summary from /tmp/h0 state
(deliverables, last visual diff) and the loop to continue."""
import json, sys

def load(p):
    try:
        return json.load(open(p))
    except Exception:
        return None

def main():
    st = load("/tmp/h0_context.json") or {}
    lines = []
    if st:
        have = [n for n, k in (("index.html", "index_html"),
                               ("start.sh", "start_sh"),
                               ("README.md", "readme")) if st.get(k)]
        lines.append("Post-compaction restore: deliverables present: %s; cold-start "
                     "verified: %s. Continue from current state, do not redo work."
                     % (", ".join(have) or "NONE",
                        "yes" if st.get("delivery_verified") else "no"))
    diff = load("/tmp/h0/last_diff.json") or {}
    parts = ["%s MAD=%s dH=%+d" % (n, d.get("overall_mad"), d.get("height_delta", 0))
             for n, d in sorted(diff.items()) if isinstance(d, dict)]
    if parts:
        lines.append("Last visual diff: %s. Continue the loop on desktop, tablet AND "
                     "mobile: site-capture -> visual-diff -> Read worst-band crops + "
                     "prototype regions -> CSS edits -> recapture." % "; ".join(parts))
    if not lines:
        lines.append("Post-compaction restore: no prior h0 state. Follow CLAUDE.md: "
                     "inspect -> build -> early delivery via delivery-packager -> "
                     "3-viewport refine loop.")
    print("\n".join(lines))
    sys.exit(0)

main()
