---
name: probe-page
description: Capture a running page in Chromium when implementation or debugging requires repeatable responsive screenshots, DOM geometry, rendered fonts, asset diagnostics, or smoke tests of UI states.
---

Use after a local page can be served, or during diagnosis of wrapping, overflow, missing fonts, or interactions. Use the host's interactive browser for exploratory sessions or custom flows that need unsupported actions. Use `compare-viewports` when you also need to compare with reference images.

Set `CAPABILITIES` to the directory containing the installed capability folders. Supply a JSON specification such as `views.json`.

```json
{
  "url": "http://127.0.0.1:8080/",
  "timeout_ms": 8000,
  "cases": [
    {"name":"wide","viewport":[1440,900],"selectors":{"heading":"h1","footer":"footer"}},
    {"name":"menu","viewport":[390,844],"ready":"main","full_page":false,
     "steps":[{"action":"click","selector":"button.menu"},{"action":"expect-visible","selector":"nav"}],
     "selectors":{"menu":"nav"}}
  ]
}
```

```bash
python3 "$CAPABILITIES/probe-page/scripts/probe_page.py" --spec views.json --out captures
```

Provide a URL globally or per case, unique filename-safe case names, and viewport widths and heights in CSS pixels. Each case has a fresh browser context. Use the screenshot's original viewport height from task metadata for full-page references. The default viewport uses device scale factor 1. The default Chromium executable is `chromium`, with `--browser` available for another Chromium path.

Use repeatable `--case` flags to capture selected cases from the same spec. If the page needs an additional readiness check, add a `ready` selector that resolves to one visible element before steps. `wait_until` defaults to `load` and can be set to `domcontentloaded` when a third-party load blocks capture. The script waits for the document's font set before steps and before evidence collection. Optional steps are `click`, `fill`, `press`, `expect-visible`, `expect-hidden`, `expect-text`, and `expect-attribute` with CSS `selector`. Supply `value` for fill, key press, text and attribute expectations, and `attribute` for the attribute name. `scroll` takes `y` and optional `x`. Steps precede the capture. Use a case without steps for the default appearance.

Open the printed `probe.json` path. Each case lists `status`, `screenshot`, `requested_viewport`, observed `viewport`, `document` as [width, height], `steps_passed`, `fonts`, and browser errors. Under `elements`, named CSS selectors report match counts and the first match's document-relative box, computed styles, and applied font runs reported by Chromium. Use the box to inspect layout, and the applied fonts to check for fallback. Main navigation errors and failed actions or expectations set a nonzero exit. Console, failed requests, HTTP resource errors, and missing diagnostic selectors are evidence to interpret.

The script sees Chromium, the submitted viewports and states, and ordinary top-level DOM. It does not model touch-device settings or test arbitrary workflows. Asynchronous UI, lazy media, external embeds and fixed or sticky elements may need explicit state setup. Full-page captures use Chromium's screenshot behavior.
