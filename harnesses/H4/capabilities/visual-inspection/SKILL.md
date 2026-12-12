---
name: visual-inspection
description: Use for identifying supplied assets and fonts, inspecting a screenshot region or color boundary, and aligning an existing reference and render.
---

```bash
python3 /workspace/.claude/skills/visual-inspection/scripts/visual.py assets /workspace/resources --out /tmp/site-assets
python3 /workspace/.claude/skills/visual-inspection/scripts/visual.py crop /workspace/prototypes/mobile.jpg --scan 8 0 8 159 --point 15 90
python3 /workspace/.claude/skills/visual-inspection/scripts/visual.py compare /workspace/prototypes/mobile.jpg /tmp/site-check/mobile.png --out /tmp/mobile-compare.png
```

- `assets` writes assets.json and numbered raster sheets. Font entries show family, style, weight and variable axes. SVG entries show dimensions and viewBox. Animated images use their first frame.
- `crop` reports a palette and optional repeatable `--point X Y` samples. Each `--scan X1 Y1 X2 Y2` reports bands of at least three similar pixels. Add `--match '#20376c'` to report all runs of a specific color. `--tolerance 0..255` defaults to 12 for bands and 0 with a match. Line coordinates and run endpoints are inclusive. Scan left to right or top to bottom in the original image.
- For line wraps or text bounds on a flat background, use `crop IMAGE --box 20 200 320 180 --ink-background '#ffffff'`. The JSON lists inclusive native row and column bands containing pixels that differ from the background. Ink-only tolerance defaults to 24 per channel. Use a box clear of borders and nearby controls.
- `crop --box X Y WIDTH HEIGHT --out FILE` saves the region. Add `--zoom` from 1 to 8 for detail. Reported coordinates stay in original pixels. `compare` top-aligns both inputs at the same scale. Use `--box X Y WIDTH HEIGHT` on both inputs or add `--render-box X Y WIDTH HEIGHT` when the matching section has shifted in the render.

Create the parent directory before writing image outputs. Transparent pixels are composited onto white. Use a smaller region or native images when a board downscales fine type and icons.
