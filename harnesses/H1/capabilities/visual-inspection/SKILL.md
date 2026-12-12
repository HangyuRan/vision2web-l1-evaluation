---
name: visual-inspection
description: Use for identifying supplied assets and fonts, inspecting a screenshot region or color boundary, and aligning an existing reference and render.
---

```bash
python3 /workspace/.claude/skills/visual-inspection/scripts/visual.py assets /workspace/resources --out /tmp/site-assets
python3 /workspace/.claude/skills/visual-inspection/scripts/visual.py crop /workspace/prototypes/mobile.jpg --box 0 0 375 160 --scan 8 0 8 159 --match '#20376c' --tolerance 12 --point 15 90 --zoom 2 --out /tmp/mobile-detail.png
python3 /workspace/.claude/skills/visual-inspection/scripts/visual.py compare /workspace/prototypes/mobile.jpg /tmp/site-check/mobile.png --out /tmp/mobile-compare.png
```

- `assets` writes `assets.json` and numbered raster sheets. Font entries show family, style, weight and variable axes. SVG entries show width, height and viewBox. Raster sheets use the first frame of animated images.
- `crop` reports a sampled palette, repeatable `--point X Y` colors, and optional repeatable `--scan X1 Y1 X2 Y2` color runs. Scan a row left to right or a column top to bottom. Endpoints and run endpoints are inclusive and use original image coordinates. `--match HEX` names the scan color and `--tolerance 0..255` sets the maximum difference in each RGB channel. Sample a solid part of the region first for JPEGs. `--zoom 1..8` enlarges the crop.
- `compare` top-aligns both images at one scale. Use equivalent viewport widths and page states, and the same optional `--box X Y WIDTH HEIGHT` on both. Browser-check can generate these boards during capture.

Create the output image's parent directory first. Crop boxes must fit every input. Transparent pixels are composited onto white. Use a smaller region or native images when a board downscales fine type and icons.
