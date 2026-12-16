---
name: proto-audit
description: Bounded pre-build inspection of design prototypes and supplied assets — section inventory, palette, margins, and an asset reference cross-check.
---

# proto-audit

Run these two scripts once during the bounded inspection phase (before
building), read their JSON, and use it as the build-plan input. They replace
repeated ad-hoc pixel/font probes; do not re-probe the same questions by hand.

## 1. Prototype structure scan

```
python3 scripts/proto_scan.py /workspace/prototypes/desktop.jpg \
    /workspace/prototypes/tablet.jpg /workspace/prototypes/mobile.jpg
```

Per image: page size, dominant palette (hex + area %), horizontal sections
top-to-bottom (y-ranges, background color, lightness, ink density), divider
line count, and content margins. Use it to list the sections to build, in
order, and to seed the palette. Still Read the prototype images themselves —
the scan cannot see text content, icons, or imagery.

## 2. Asset inventory + reference cross-check

```
python3 scripts/resource_audit.py --resources /workspace/resources \
    [--workspace /workspace]
```

Per supplied file: kind, size, image dimensions/aspect, and font
family/style/weight for font files (via fontTools; degrades gracefully if the
package is unavailable — the filename then stays the only hint). With
`--workspace` it also reports `unused_supplied` (supplied basenames that no
source file references) and `referenced_but_absent` (basenames referenced by
source files but missing from the workspace — broken links that must be fixed
before delivery; intentional renames/copies of supplied assets are not broken
links, judge from context). Re-run after the build to confirm nothing dangles.
