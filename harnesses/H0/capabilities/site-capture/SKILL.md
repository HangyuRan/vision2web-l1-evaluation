---
name: site-capture
description: Render the built site at desktop/tablet/mobile via headless Chromium and report health — horizontal overflow, broken images, console errors, page heights.
---

# site-capture

```
python3 scripts/capture_site.py --root /workspace --out /tmp/shots
```

Starts its own static server from the site root on a free port (it never
fights the delivery server on :3000), screenshots each viewport full-page
(1920x1080 / 1024x768 / 375x812), and writes `desktop.png`, `tablet.png`,
`mobile.png` plus `report.json` to `--out`.

Per-viewport report fields: `rendered_h`/`rendered_w` (PNG size),
`horizontal_overflow_px` (scrollWidth minus viewport width), `brokenImages`
(images that failed to load), `console_errors`, `failed_requests`.

Run it at the start of every refine round and again after delivery
verification. `horizontal_overflow_px > 0` — especially at 375px mobile —
means the layout is structurally wrong at that width; fix it before
fine-tuning anything else.

Option: `--url http://localhost:3000` captures from the running delivery
server instead of starting a local one.
