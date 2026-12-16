---
name: visual-diff
description: Compare rendered screenshots against the design prototypes — overall and per-band pixel difference, page-height drift, and side-by-side worst-band crops per viewport.
---

# visual-diff

```
python3 scripts/diff_pages.py --proto-dir /workspace/prototypes \
    --render-dir /tmp/shots --crops /tmp/diff
```

Batch mode compares all three viewports (desktop/tablet/mobile) at once and
prints, per viewport: `overall_mad` (mean absolute pixel difference, 0–255),
`height_delta` (render height minus prototype height), and the worst
horizontal bands by per-band MAD with their pixel y-ranges. It also writes
`<crops>/<viewport>_worst_bands.png` — stacked side-by-side strips
(prototype | red divider | render) of the worst bands. Read those strips to
pin down the exact CSS to fix.

Single-pair mode: `--proto <img> --render <img> --name <label>`.
Tuning: `--bands 20 --top 4`.

How to use a result: combine a band's y-range with the prototype section
inventory from `proto-audit` to name the section, Read the crop strip and the
matching prototype region, then make a targeted CSS edit. Judge remaining
defects by what is visible in the crops — never stop refining while a visible
defect remains in any viewport, and never use `overall_mad` as a pass/fail
threshold.
