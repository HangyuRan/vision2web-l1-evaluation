---
name: inspect-pixels
description: Measure a raster reference or render when screenshot reproduction requires exact crop coordinates, color samples, element bounds, separator runs, or text-row bounds.
---

Use native image dimensions to place boxes when the preview is scaled. For reference/render pairs, including shifted text or sections, use `compare-viewports`. For a CSS box or the font used by the browser use `probe-page`.

For a native crop and its palette without a spec, run:

```bash
skills=/workspace/.claude/skills
python3 "$skills/inspect-pixels/scripts/inspect_pixels.py" reference.jpg \
  --crop header:0,0,320,56 --out /tmp/crops
```

For masks, scaling or palette options, create a JSON array with one record per region. Supply unique filename-safe names and native image coordinates. For example, `regions.json` could contain

```json
[
  {"name":"bar","box":[0,0,320,56],"scale":2},
  {"name":"text","box":[24,56,296,172],"mask":{"mode":"dark","threshold":90,"min_row_pixels":3,"row_boxes":true},"scale":2},
  {"name":"separator","box":[5,172,315,230],"mask":{"mode":"near","color":"#dddddd","threshold":12,"min_fraction":0.8}}
]
```

```bash
python3 "$skills/inspect-pixels/scripts/inspect_pixels.py" reference.jpg --regions regions.json --out crops > measurements.json
```

A box is `[left, top, right, bottom]` with right and bottom excluded. Omit it to inspect the full image. Each region reports median RGB and its most frequent exact colors. Set `colors` to adjust the palette count or to zero to skip it. Optional `scale` writes a PNG with nearest-neighbor enlargement or antialiased reduction.

A mask returns the total matched pixel count, an absolute bounding box, and half-open row and column runs in source coordinates. With `dark` use luminance at or below the threshold, with `light` use luminance above it. `near` matches a color within the threshold in every RGB channel and `far` inverts this. Use `min_fraction` to control the matched share of each row or column, default 0.01. For sparse ink use `min_row_pixels` to set a count instead of a fraction for rows. `max_row_gap` merges runs across at most that many inactive rows and defaults to zero. Set `row_boxes` to true for a bounding box per run. Set `masked_colors` to a count, or true for five, to emit `masked_palette` with colors among matched pixels. Empty masks yield a null box and empty runs. Restrict the box when unrelated content contaminates a mask. For a uniform fill, sample a small interior box away from text and antialiased edges.

JPEG compression, antialiasing, and overlapping colors can distort measurements. A mask describes pixels and has no knowledge of components or text. The tool reads the first raster frame and ignores alpha when converting to RGB. Split long references into named crops when a preview downscales them.
