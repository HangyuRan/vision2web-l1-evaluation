---
name: probe-page
description: Capture a served page at named viewport sizes in one command. Check horizontal overflow, failed assets, browser errors, DOM geometry, rendered fonts, and interaction states.
---

Run against the local preview before writing the launcher when the task requires that order. Use the viewport height from task metadata for full-page references.

```bash
skills=/workspace/.claude/skills
python3 "$skills/probe-page/scripts/probe_page.py" --url http://localhost:3000/ \
  --viewport desktop:1920x1080 --viewport tablet:1024x768 --viewport mobile:375x812 --out /tmp/preview
```

Read the per-case summary on stderr and open the PNGs. Stdout gives the path to `probe.json`. The manifest has HTTP status, viewport, document size, horizontal overflow in CSS pixels, broken HTML images, request and HTTP errors, console and runtime errors, loaded font faces and step counts. Missing CSS background images may appear in the network fields. Lazy images require an appropriate scroll state.

Use a spec when you need selectors or interactions.

```json
{
  "url":"http://localhost:3000/",
  "timeout_ms":8000,
  "cases":[
    {"name":"wide","viewport":[1440,900],"selectors":{"heading":"h1","footer":"footer"}},
    {"name":"menu","viewport":[390,844],"ready":"main","full_page":false,
     "steps":[{"action":"click","selector":"button.menu"},{"action":"expect-visible","selector":"nav"}],
     "selectors":{"menu":"nav"}}
  ]
}
```

```bash
python3 "$skills/probe-page/scripts/probe_page.py" --spec views.json --out /tmp/check --case menu
```

Each case uses a fresh Chromium context and device scale factor 1. Use unique filename-safe names. `--case` is repeatable and defaults to all cases. A case can override the URL and use `wait_until: "domcontentloaded"` if a third-party load blocks navigation. The default is `load`. `ready` must select one visible element. Steps run before capture. Supported actions are `click`, `fill`, `press`, `expect-visible`, `expect-hidden`, `expect-text`, `expect-attribute`, and `scroll`. Use `selector` for element actions, `value` for fill, press, text or attribute value, `attribute` for the attribute name, and `y` with optional `x` for scroll. Named selector results include match count, document-relative box, computed styles and first match's `rendered_fonts`. Use separate cases for the default visual state and interactions. Use the host browser for unsupported flows.

The browser worker defaults to a 60-second overall bound, configurable with `--run-timeout`. This includes startup, all cases and shutdown. Navigation or step failures and worker failures exit nonzero. Completed cases are retained. Cases with errors have an `error` entry. Read the first error and retry affected cases only. Use `--browser` for an alternate installed Chromium if startup fails. Use distinct output directories for concurrent runs. For a reference comparison, pass a successful manifest to `compare-viewports`.
