---
name: inspect-fonts
description: Inspect local WOFF, WOFF2, TTF, or OTF files when screenshot reconstruction requires choosing font weights or subsets, checking glyph coverage, or matching private-use icons to codepoints.
---

Use with supplied or already acquired fonts whose filenames, style, weight, coverage, or icon mappings are unclear. Use `probe-page` to check faces actually used by a rendered element. Fetching fonts and inferring a font from reference pixels are outside this tool's scope.

Set `CAPABILITIES` to the directory containing the installed capability folders. Pass font files or directories to recurse into. Include representative text, accents, and symbols from the intended page.

```bash
python3 "$CAPABILITIES/inspect-fonts/scripts/inspect_fonts.py" assets/fonts --text 'About Élise ®' --atlas-dir glyphs > fonts.json
```

Read `family`, `style`, `weight_class`, `italic`, and `axes` to choose CSS descriptors. A variable face has an axis range such as `wght` 100–900 even when its default weight class is 400. Inspect `coverage` and `missing` to confirm the file suits the text before wiring it into CSS. Coverage entries are inclusive codepoint ranges. Compare files that share a family and style when choosing a subset.

With `--atlas-dir`, review the labeled PNG for each font containing BMP private-use characters, then copy the matching codepoint into markup or CSS and verify it in the browser. `--glyph-size` controls the rasterized glyph size, default 32. Read the per-file errors if the program exits nonzero.

The best Unicode cmap can show that a character is mapped. Shaping, browser rasterization, ligature-only icons, supplementary private-use characters, and precise type matching require separate inspection. The atlas uses the face's default axis settings.
