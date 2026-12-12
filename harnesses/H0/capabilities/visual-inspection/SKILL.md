---
name: visual-inspection
description: Use when identifying supplied visual assets and font files, measuring prototype regions, or comparing reference screenshots with browser captures.
---

Use the resource inventory before guessing from hashed filenames. Use a same-scale comparison before adjusting CSS, then inspect a specific region or sample colors when needed.

```bash
python3 /workspace/.claude/skills/visual-inspection/scripts/visual.py assets /workspace/resources --out /tmp/site-assets
python3 /workspace/.claude/skills/visual-inspection/scripts/visual.py compare /workspace/prototypes/mobile.jpg /tmp/site-check/mobile.png --out /tmp/mobile-compare.png
python3 /workspace/.claude/skills/visual-inspection/scripts/visual.py crop /workspace/prototypes/mobile.jpg --box 0 0 375 160 --point 15 90 --zoom 2 --out /tmp/mobile-detail.png
```

- `assets DIRECTORY --out DIRECTORY` recursively lists files in `assets.json`. Match raster sheet numbers to inventory indices. Use font family, style, weight, and variable axes to choose local font files. SVG entries show XML size and viewBox. Open a vector or media file separately if needed.
- `compare REFERENCE RENDER --out IMAGE` preserves a common scale and top alignment. Use optional `--box X Y WIDTH HEIGHT` on both inputs to focus on the same coordinates. Check the original dimensions in the output when the board scales tall or wide inputs down. Use native screenshots or a smaller region to judge text and icons.
- `crop IMAGE --out IMAGE` accepts optional `--box X Y WIDTH HEIGHT`, repeatable `--point X Y` in the original image, and integer `--zoom 1..8`. It reports point colors and a sampled palette for the selected region. Create the output image's parent directory first.

Use PNG output for measurements. JPEG compression and anti-aliasing can move sampled colors. Transparent pixels are composited onto white, and thumbnails show the first frame of animated images. Comparisons require matching viewport widths and equivalent page states for meaningful visual conclusions. Boxes must fit within every input.
