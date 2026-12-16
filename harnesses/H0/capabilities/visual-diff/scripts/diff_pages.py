#!/usr/bin/env python3
"""Compare a rendered screenshot against its design prototype.

Reports overall and per-band pixel difference, the worst bands (with pixel
y-ranges), page-height drift, and writes side-by-side crop strips of the worst
bands so the main actor can Read them directly and target CSS fixes.

Usage:
  python3 diff_pages.py --proto /workspace/prototypes/desktop.jpg \
      --render /tmp/shots/desktop.png --name desktop --crops /tmp/diff

A batch mode compares all three viewports at once:
  python3 diff_pages.py --proto-dir /workspace/prototypes --render-dir /tmp/shots --crops /tmp/diff
"""
import argparse
import json
import os
import sys


def load_gray(path, size=None):
    from PIL import Image
    im = Image.open(path).convert("L")
    if size:
        im = im.resize(size)
    return im


def band_stats(proto, render, bands=20):
    import numpy as np
    p = np.asarray(proto, dtype=np.float32)
    r = np.asarray(render, dtype=np.float32)
    if p.shape != r.shape:
        r_img = render.resize((p.shape[1], p.shape[0]))
        r = np.asarray(r_img, dtype=np.float32)
    diff = np.abs(p - r)
    H = p.shape[0]
    out = []
    for i in range(bands):
        y0, y1 = i * H // bands, (i + 1) * H // bands
        out.append({"band": i, "y0": y0, "y1": y1, "mad": float(diff[y0:y1].mean())})
    return diff, out, float(diff.mean())


def make_crops(proto_path, render_path, worst, out_dir, name, pad=80, max_width=1400):
    from PIL import Image
    p = Image.open(proto_path).convert("RGB")
    r = Image.open(render_path).convert("RGB")
    W, H = p.size
    r = r.resize((W, H))
    strips = []
    for w in worst:
        y0 = max(0, w["y0"] - pad)
        y1 = min(H, w["y1"] + pad)
        a = p.crop((0, y0, W, y1))
        b = r.crop((0, y0, W, y1))
        h = a.size[1]
        s = Image.new("RGB", (W * 2 + 10, h), (200, 0, 0))
        s.paste(a, (0, 0))
        s.paste(b, (W + 10, 0))
        if s.size[0] > max_width:
            s = s.resize((max_width, int(s.size[1] * max_width / s.size[0])))
        strips.append(s)
    if not strips:
        return None
    tw = max(s.size[0] for s in strips)
    th = sum(s.size[1] for s in strips) + 10 * (len(strips) - 1)
    t = Image.new("RGB", (tw, th), (255, 255, 255))
    y = 0
    for s in strips:
        t.paste(s, (0, y))
        y += s.size[1] + 10
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "%s_worst_bands.png" % name)
    t.save(out)
    return out


def diff_one(proto, render, name, crops_dir, bands, top):
    import numpy as np  # noqa: F401
    from PIL import Image
    if not (os.path.exists(proto) and os.path.exists(render)):
        return {"name": name, "error": "missing input", "proto": proto, "render": render}
    p_orig = Image.open(proto)
    r_orig = Image.open(render)
    proto_g = load_gray(proto)
    render_g = load_gray(render)
    diff, bands_out, overall = band_stats(proto_g, render_g, bands=bands)
    worst = sorted(bands_out, key=lambda b: -b["mad"])[:top]
    worst = sorted(worst, key=lambda b: b["y0"])
    crop = None
    if crops_dir:
        try:
            crop = make_crops(proto, render, worst, crops_dir, name)
        except Exception as e:
            crop = "crop failed: %s" % e
    res = {
        "name": name,
        "proto": proto,
        "render": render,
        "proto_size": [p_orig.size[0], p_orig.size[1]],
        "render_size": [r_orig.size[0], r_orig.size[1]],
        "height_delta": r_orig.size[1] - p_orig.size[1],
        "overall_mad": round(overall, 2),
        "worst_bands": [{k: (round(v, 1) if k == "mad" else v) for k, v in w.items()} for w in worst],
        "crop_image": crop,
    }
    return res


def main():
    ap = argparse.ArgumentParser(description="Compare rendered screenshots to design prototypes.")
    ap.add_argument("--proto", help="single prototype image path")
    ap.add_argument("--render", help="single render image path")
    ap.add_argument("--name", default="page", help="label for single-pair mode")
    ap.add_argument("--proto-dir", help="directory of prototypes (desktop.jpg/tablet.jpg/mobile.jpg)")
    ap.add_argument("--render-dir", help="directory of renders (desktop.png/tablet.png/mobile.png)")
    ap.add_argument("--crops", default=None, help="output dir for worst-band side-by-side strips (proto | render)")
    ap.add_argument("--bands", type=int, default=20, help="number of horizontal bands")
    ap.add_argument("--top", type=int, default=4, help="how many worst bands to report/crop")
    args = ap.parse_args()

    results = []
    if args.proto_dir and args.render_dir:
        for vp in ("desktop", "tablet", "mobile"):
            proto = os.path.join(args.proto_dir, vp + ".jpg")
            if not os.path.exists(proto):
                proto = os.path.join(args.proto_dir, vp + ".png")
            render = os.path.join(args.render_dir, vp + ".png")
            results.append(diff_one(proto, render, vp, args.crops, args.bands, args.top))
    elif args.proto and args.render:
        results.append(diff_one(args.proto, args.render, args.name, args.crops, args.bands, args.top))
    else:
        ap.error("provide --proto/--render or --proto-dir/--render-dir")

    # Persist a compact summary for hooks / post-compaction restore.
    try:
        state_dir = "/tmp/h0"
        os.makedirs(state_dir, exist_ok=True)
        prev = {}
        sp = os.path.join(state_dir, "last_diff.json")
        if os.path.exists(sp):
            try:
                prev = json.load(open(sp))
            except Exception:
                prev = {}
        for r in results:
            if "error" not in r:
                prev[r["name"]] = {
                    "overall_mad": r["overall_mad"],
                    "height_delta": r["height_delta"],
                    "worst_bands": r["worst_bands"],
                    "crop_image": r["crop_image"],
                }
        json.dump(prev, open(sp, "w"))
    except Exception:
        pass

    print(json.dumps(results, indent=2))
    for r in results:
        if "error" in r:
            print("SKIP %s: %s" % (r["name"], r["error"]), file=sys.stderr)
            continue
        wb = ", ".join("y%d-%d(%.0f)" % (w["y0"], w["y1"], w["mad"]) for w in r["worst_bands"])
        print(
            "%s: MAD=%.1f dH=%+d worst=[%s]" % (r["name"], r["overall_mad"], r["height_delta"], wb),
            file=sys.stderr,
        )
        if r.get("crop_image") and os.path.exists(r.get("crop_image", "")):
            print("Read %s to see worst bands (left=prototype, right=render)" % r["crop_image"], file=sys.stderr)


if __name__ == "__main__":
    main()
