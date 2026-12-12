---
name: browser-check
description: Use for local Chromium diagnostics, responsive prototype comparisons, interaction assertions, and idle-port launcher verification.
---

```bash
python3 /workspace/.claude/skills/browser-check/scripts/check.py --root /workspace --reference /workspace/prototypes --out /tmp/site-preview --strict
python3 /workspace/.claude/skills/browser-check/scripts/check.py --start /workspace/start.sh --no-screenshots --out /tmp/site-launch --strict
```

Use one source. `--root DIR` serves a static directory, including a nested site root. `--start FILE` runs the Bash launcher from /tmp. Both need an idle port and clean up their own server. Use `--url http://localhost:3000` for an existing preview, then stop that server before testing the launcher. Defaults are `--port 3000 --path /`.

A static launcher can resolve the site directory relative to its own location and use base-image Python.

```bash
#!/usr/bin/env bash
set -euo pipefail
site="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 -m http.server 3000 --bind 0.0.0.0 --directory "$site"
```

Default views are desktop 1920×1080, tablet 1024×768, mobile 375×812. Repeat `--view` with these names. Repeat `--selector 'main'` for geometry and computed type. `--reference DIR` pairs each full-page capture with the matching VIEW.jpg at the same scale. Use `--wait-for '#promo' --view desktop --view tablet` when those references show a state that appears after page load. Review the VIEW-compare.png boards for section order, reflow, and control placement.

Use `--reveal-in mobile 'button[aria-controls="menu"]' '#menu'` to assert a hidden-to-visible state during a three-view run. Repeat for other views or use `--reveal TRIGGER TARGET` for every selected view. Add `--capture-revealed` when the reference shows that opened state. Other views keep their initial state. Use `--actions FILE` for richer interactions. Each view starts in a fresh page and runs the callback after DOM inspection and capture.

```python
from playwright.sync_api import expect

def exercise(page, view):
    if view == "mobile":
        page.get_by_role("button", name="Menu").click()
        expect(page.get_by_role("navigation", name="Main")).to_be_visible()
```

Use `--no-screenshots` with a separate output directory for fast DOM and interaction retests or launcher checks after visual review. It can't be combined with `--reference`. The terminal output lists likely overflow elements and broken image URLs. Read report.json for geometry, resource events and detailed assertion failures. An error-free three-view capture prints `Responsive preview ready`. `Launcher verified` confirms that the submitted Bash script served the page from an idle port. `--strict` also fails on layout, resource, or browser diagnostics. HTTP(S) resources outside the local origin port are blocked.

Startup and browser step timeouts default to 12 seconds. Use `--timeout SECONDS` for slow starts and `--chromium PATH` for a system executable. Set `--scratch DIR` to move temporary Chromium storage. The default is TMPDIR or the output directory. The checker uses current base dependencies.
