---
name: browser-check
description: Use when checking a local frontend in Chromium, capturing responsive views, exercising controls, or verifying a delivery launcher on an idle port.
---

Run one check after the first complete page pass, then repeat on the delivered launcher. Save diagnostics outside the project.

```bash
python3 /workspace/.claude/skills/browser-check/scripts/check.py --root /workspace --out /tmp/site-preview
python3 /workspace/.claude/skills/browser-check/scripts/check.py --start /workspace/start.sh --out /tmp/site-check --strict
python3 /workspace/.claude/skills/browser-check/scripts/check.py --url http://localhost:3000 --view mobile --selector 'main' --out /tmp/site-mobile
```

Choose one of `--root DIR` for a temporary Python server, `--start FILE` for a Bash launcher, or `--url LOOPBACK_URL` for an existing server. For a nested static root, pass that directory to `--root`. The first two modes own their server lifetimes. They start from `/tmp`, require an idle port and clean up their server processes. They default to port 3000 and `--path /`. Use `--port` and `--path` to match other task requirements. For a static task, use the base runtime directly in a launcher when it satisfies the task. For example, from a launcher at the root of a Python-equipped static site:

```bash
#!/usr/bin/env bash
set -euo pipefail
site="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 -m http.server 3000 --bind 0.0.0.0 --directory "$site"
```

The default captures are desktop 1920×1080, tablet 1024×768, and mobile 375×812, all at device scale 1 with full-page PNGs. Repeat `--view` to narrow the run. Repeat `--selector` to measure the first matching element per view, including its box and typography. Optional `--actions FILE` loads a task-local Python file defining `exercise(page, view)`. Add Playwright clicks, input and assertions to that function. It runs after the baseline capture in each selected view. For example, use `page.get_by_role("button", name="Menu").click()` followed by an assertion about the menu.

Read `report.json` for the diagnostic details and `server.log` when debugging startup. `--strict` returns 1 for a failed status, horizontal overflow, broken images, browser or resource errors, an accidental Python directory listing, or empty visible text. Setup, capture, and exercise failures return 1 in every mode. Assets on external origins are blocked and reported. Use the visual-inspection skill to compare the screenshots with task references.

The startup timeout and default browser step timeout are 12 seconds each. Adjust with `--timeout SECONDS` for legitimate slow startups. Chromium defaults to Playwright's installed browser. Use `--chromium PATH` for an available system executable. An idle-port check uses the current filesystem and dependencies. For reproducibility across environments, run the launcher in a fresh container as the task requires. Review overflow candidates and diagnose intentional cases, media states, image-only pages, and task-specific functionality from the capture and interaction assertions.
