#!/usr/bin/env python3
"""Bounded structural scan of a design prototype image.

Produces a compact JSON map used for pre-build inspection and for sanity
checks while refining: page size, dominant palette, horizontal section
boundaries (background-band changes) with each band's dominant color and
lightness, thin full-width divider lines, and estimated content margins.

One run per prototype (3 per task) is enough to list sections top-to-bottom;
do not replace this with many ad-hoc pixel probes.

Usage:
  python3 proto_scan.py /workspace/prototypes/desktop.jpg [more images...]
"""
import argparse
import json
import os
import sys


def scan(path, max_sections=24):
    import numpy as np
    from PIL import Image

    im = Image.open(path).convert("RGB")
    W, H = im.size

    # Palette: median-cut quantization to 8 colors, ranked by area.
    q = im.quantize(colors=8, method=Image.MEDIANCUT)
    qpal = np.asarray(q.getpalette()[: 8 * 3], dtype=np.int32).reshape(8, 3)
    counts = np.bincount(np.asarray(q, dtype=np.int32).ravel(), minlength=8)
    total = int(counts.sum()) or 1
    palette = []
    for idx, n in sorted(enumerate(counts.tolist()), key=lambda kv: -kv[1])[:6]:
        rgb = [int(v) for v in qpal[idx]]
        palette.append({"hex": "#%02x%02x%02x" % tuple(rgb), "rgb": rgb, "area_pct": round(100.0 * n / total, 1)})

    # Work on a width-normalized copy for section detection (fast, stable).
    scale = 240.0 / W
    small = im.resize((240, max(4, int(H * scale))))
    a = np.asarray(small, dtype=np.float32)
    sh, sw, _ = a.shape

    # Per-row background estimate = the most common quantized color of the row.
    q_small = small.quantize(colors=32, method=Image.MEDIANCUT)
    qa = np.asarray(q_small.convert("RGB"), dtype=np.float32)
    qidx = np.asarray(q_small.convert("P"), dtype=np.int32)
    lut = np.asarray(q_small.getpalette()[: 32 * 3], dtype=np.float32).reshape(32, 3)
    rowbg = np.zeros((sh, 3), dtype=np.float32)
    for y in range(sh):
        hist = np.bincount(qidx[y], minlength=32)
        rowbg[y] = lut[int(np.argmax(hist))]

    # Boundary where the row background changes significantly.
    d = np.linalg.norm(np.diff(rowbg, axis=0), axis=1)
    # Adaptive threshold: changes must beat both an absolute floor and a fraction of the strongest change.
    floor = 24.0
    strong = np.percentile(d, 95) if d.size else 0
    thr = max(floor, 0.25 * (strong or floor))
    boundaries = [0, sh]
    if d.size:
        peaks = np.where(d > thr)[0]
        # keep local maxima within +/-3 rows to avoid double borders
        kept = []
        for p in peaks:
            lo, hi = max(0, p - 3), min(d.size, p + 4)
            if d[p] == d[lo:hi].max():
                if not kept or p - kept[-1] > max(4, sh // 60):
                    kept.append(p)
        boundaries = [0] + [p + 1 for p in kept] + [sh]

    # Merge tiny sections.
    sections = []
    for i in range(len(boundaries) - 1):
        y0, y1 = boundaries[i], boundaries[i + 1]
        if y1 - y0 < sh // 40:
            continue
        band = qa[y0:y1]
        bandq = qidx[y0:y1]
        hist = np.bincount(bandq.ravel(), minlength=32)
        dom = lut[int(np.argmax(hist))]
        lum = float(band.mean())
        # "ink" = fraction of pixels far from the dominant bg (text/graphics)
        dist = np.linalg.norm(band - dom, axis=1)
        ink = float((dist > 40).mean())
        sections.append({
            "y0": int(y0 * H / sh),
            "y1": int(y1 * H / sh),
            "h": int((y1 - y0) * H / sh),
            "bg": {"hex": "#%02x%02x%02x" % tuple(int(v) for v in dom), "rgb": [int(v) for v in dom]},
            "lum": round(lum, 1),
            "ink_pct": round(100 * ink, 1),
        })
        if len(sections) >= max_sections:
            break

    # Thin full-width horizontal divider lines in the full-res image.
    gray = np.asarray(im.convert("L"), dtype=np.float32)
    rowmin = gray.min(axis=1)
    rowmax = gray.max(axis=1)
    rowmean = gray.mean(axis=1)
    dividers = 0
    prev_bg = None
    for y in range(2, H - 2):
        span = rowmax[y] - rowmin[y]
        if span < 18:
            m = rowmean[y]
            if prev_bg is None or abs(m - prev_bg) > 25:
                dividers += 1
            prev_bg = m
        else:
            prev_bg = rowmean[y]

    # Content margins on the band with the most ink (main content area).
    margins = None
    if sections:
        main = max(sections, key=lambda s: s["ink_pct"])
        y0, y1 = main["y0"], min(main["y1"], main["y0"] + 400)
        region = gray[y0:y1]
        bg = float(region.mean())
        mask = np.abs(region - bg) > 30
        cols = mask.any(axis=0)
        if cols.any():
            xs = np.where(cols)[0]
            margins = {
                "left": int(xs.min()),
                "right": W - int(xs.max()),
                "content_w_pct": round(100.0 * (xs.max() - xs.min() + 1) / W, 1),
            }

    return {
        "file": os.path.basename(path),
        "size": [W, H],
        "palette": palette,
        "sections": sections,
        "divider_lines": dividers,
        "margins": margins,
    }


def main():
    ap = argparse.ArgumentParser(description="Structural scan of prototype images.")
    ap.add_argument("images", nargs="+", help="prototype image path(s)")
    ap.add_argument("--max-sections", type=int, default=24)
    args = ap.parse_args()
    out = []
    for p in args.images:
        if not os.path.exists(p):
            out.append({"file": p, "error": "not found"})
            continue
        try:
            out.append(scan(p, args.max_sections))
        except Exception as e:
            out.append({"file": p, "error": str(e)})
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
