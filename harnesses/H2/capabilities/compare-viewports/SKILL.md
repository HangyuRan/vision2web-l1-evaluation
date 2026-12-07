---
name: compare-viewports
description: Compare responsive Chromium captures against raster references to inspect full-page drift, focused differences, or text and section landmarks with different positions.
---

Use for like-for-like viewport and state pairs. For DOM, fonts or interactions alone use `probe-page`. For measurements of one image use `inspect-pixels`.

Compare captures from the default-state browser pass by case name. The paths after `=` are relative to the shell's current directory.

```bash
skills=/workspace/.claude/skills
python3 "$skills/compare-viewports/scripts/compare_viewports.py" --captures /tmp/preview/probe.json \
  --reference desktop=prototypes/desktop.jpg --reference mobile=prototypes/mobile.jpg --out /tmp/review
```

Check the case sizes and open its panel. For live capture, crops or landmarks, extend the [probe-page](../probe-page/SKILL.md) spec with a `reference` path relative to the spec. Supply the original browser viewport. Use independent landmark boxes where the same feature shifts.

```json
{
  "url":"http://127.0.0.1:8080/",
  "cases":[
    {"name":"desktop","viewport":[1440,900],"reference":"refs/wide.jpg",
     "selectors":{"heading":"h1"},"regions":{"header":[0,0,1440,90]}},
    {"name":"phone","viewport":[390,844],"reference":"refs/phone.jpg",
     "landmarks":{"copy":{"reference_box":[16,340,374,455],"actual_box":[16,370,374,490],
       "mask":{"mode":"dark","threshold":110,"min_row_pixels":3}}}}
  ]
}
```

```bash
python3 "$skills/compare-viewports/scripts/compare_viewports.py" --spec comparison.json --out review
python3 "$skills/compare-viewports/scripts/compare_viewports.py" --spec comparison.json --out focused --case phone --captures review/captures/probe.json
```

Open `comparison.json`. Each case lists `reference_size`, `actual_size`, and signed `size_delta`. In `regions`, the default `full` entry and optional crop entries contain `panel`, `mean_absolute_rgb`, `changed_fraction`, and `row_bands`. Panels show reference, render and amplified RGB difference from left to right. Crop boxes are half-open and must fit both images. `--threshold` sets the max-channel difference cutoff (default 30), and `--row-fraction` sets the minimum changed row share (default 0.05). The linked `capture_manifest` contains browser evidence. Failed captures make the command exit nonzero and have `status: "error"` and `error` entries. Read summaries on stderr. Use `--run-timeout` to set the live browser deadline. Diff values are diagnostic.

When a region shifts, use a named `landmarks` entry with `reference_box` and an optional separate `actual_box`. Target the same text or feature with both boxes. Mask settings match [inspect-pixels](../inspect-pixels/SKILL.md). The result includes both measurements and native-scale crops, and `bbox_delta` gives actual minus reference for each bounding edge or null for an empty match. The two lists of `row_boxes` remain independent when wrapping or noise changes the number of lines. Use the crops to identify corresponding lines. A case with `compare_full` set to false needs at least one crop or landmark.

Use repeatable `--case` flags to select affected widths. After tweaking only the analysis, point `--captures` to any probe manifest with its adjacent `<case>.png` files. Case names and viewports must match. Use the correct capture for the intended URL, screenshot mode and interaction state. After editing the site, capture again.

Global metrics use top-left overlap without resizing or alignment. A width mismatch calls for a viewport, scale or overflow check. Start with the first meaningful discrepancy before following downstream bands. Compression, antialiasing, fonts and dynamic state can all affect the measurements.
