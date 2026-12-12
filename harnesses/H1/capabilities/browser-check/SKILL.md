---
name: browser-check
description: Use for local Chromium checks, responsive captures with prototype comparisons, interaction assertions, and idle-port launcher verification.
---

```bash
python3 /workspace/.claude/skills/browser-check/scripts/check.py --root /workspace --reference /workspace/prototypes --out /tmp/site-preview --strict
python3 /workspace/.claude/skills/browser-check/scripts/check.py --start /workspace/start.sh --out /tmp/site-launch --strict
```

Use one source. `--root DIR` serves a static directory, including a nested site root. `--start FILE` runs a Bash launcher from `/tmp`. Both require an idle port, default to 3000 and clean up their owned processes. `--url http://localhost:3000` checks an existing server. Use it when the page already serves, then stop your preview before testing the launcher. Override `--port 3000` or `--path /` for other tasks.

A static site with base-image Python can use this launcher:

```bash
#!/usr/bin/env bash
set -euo pipefail
site="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 -m http.server 3000 --bind 0.0.0.0 --directory "$site"
```

Default captures are desktop 1920×1080, tablet 1024×768 and mobile 375×812 at device scale 1. Repeat `--view` for specific sizes or `--selector 'main'` for target geometry and computed type. `--reference DIR` reads the corresponding `desktop.jpg`, `tablet.jpg` and `mobile.jpg` and saves same-scale `VIEW-compare.png` boards alongside captures. Open the boards and check section order, wrapping and footer placement.

For a menu, accordion or dialog, try `--view mobile --reveal 'button[aria-controls="menu"]' '#menu'`. Each pair clicks the trigger and checks that the hidden target becomes visible in each selected view. Tests run after the initial capture and share the page state within that view.

`--actions FILE` then runs a task-local Python function `exercise(page, view)`. Use this for forms and custom assertions. Example:

```python
from playwright.sync_api import expect

def exercise(page, view):
    if view == "mobile":
        page.get_by_role("button", name="Menu").click()
        expect(page.get_by_role("navigation", name="Main")).to_be_visible()
```

Read `report.json` for selectors, resource URLs, browser events and interaction errors. `server.log` describes owned-server startup. `--strict` exits 1 for page, overflow, image or browser diagnostics. Setup, capture and assertion failures exit 1 even in default mode. The `Launcher verified` line confirms the submitted script served the captures from an idle port. Read the diagnostics for separate layout, resource and interaction results. HTTP(S) resources outside the loopback port are blocked.

Startup and browser operation timeouts default to 12 seconds. Use `--timeout SECONDS` for legitimate slow starts and `--chromium PATH` for a system executable. Chromium temporary files use a disposable directory beneath `--scratch DIR`, `TMPDIR` or the output directory in that order. If scratch storage fails, place both `--out` and `--scratch` on a writable filesystem with room. CLI output-storage errors can occur outside this checker. Idle-port checks use the current base dependencies.
