---
name: compare-viewports
description: Capture and compare a running responsive page against raster references when screenshot reconstruction or visual regression diagnosis needs consistent viewport pairs and inspectable differences.
---

Use when you have a served page and references at known viewport dimensions and states. For interactions or DOM geometry alone use `probe-page`. For isolated pixel measurements in existing images use `inspect-pixels`.

Set `CAPABILITIES` to the directory containing the installed capability folders. Start with the case format in [probe-page](../probe-page/SKILL.md) and add a `reference` per case. Paths resolve relative to the specification file. You can add named crop boxes with half-open coordinates that fit both images. For example, `comparison.json` could contain

```json
{
  "url":"http://127.0.0.1:8080/",
  "cases":[
    {"name":"desktop","viewport":[1440,900],"reference":"refs/wide.jpg",
     "selectors":{"heading":"h1"},"regions":{"header":[0,0,1440,90]}},
    {"name":"phone","viewport":[390,844],"reference":"refs/phone.jpg"}
  ]
}
```

```bash
python3 "$CAPABILITIES/compare-viewports/scripts/compare_viewports.py" --spec comparison.json --out review --threshold 30 --row-fraction 0.05
```

Each case includes the dimensions and signed actual-minus-reference size delta. Check them first. Full and cropped panels show reference, render, and amplified RGB difference from left to right at native scale. The manifest reports mean absolute RGB difference on the overlap, the fraction whose maximum RGB channel differs by more than `--threshold`, and contiguous rows meeting `--row-fraction` of changed pixels. Read the linked capture manifest for browser diagnostics. A failed probe case is recorded as an error and the command exits nonzero. Diff values alone leave the exit status unchanged.

Read the first meaningful discrepancy before interpreting later bands. An upstream height shift can make every later section differ. Use crops for local diagnosis, and rerun the same case after editing CSS. If widths differ, investigate scale, viewport and scrollbar settings before treating the result as a geometry comparison.

The comparison uses top-left pixel overlap without resizing or alignment. It reports size drift separately and has no semantic score. Compression, antialiasing, font rendering, and dynamic content contribute noise.
