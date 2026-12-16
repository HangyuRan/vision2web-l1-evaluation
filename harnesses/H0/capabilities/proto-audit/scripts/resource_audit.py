#!/usr/bin/env python3
"""Inventory of supplied local assets, plus a reference cross-check.

Walks the resources directory and reports, per file: kind, size, and — for
images — pixel dimensions/aspect; for fonts — family/style/weight when
fontTools is importable (declared as a contract package; the script still
runs without it, reporting names as unknown). SVG dimensions come from
width/height/viewBox attributes.

If --workspace is given, it also cross-checks source files (html/css/js)
against the supplied assets:
  - "unused":  supplied basenames never referenced by any source file
  - "absent":  basenames referenced by source that exist nowhere in the
               workspace (broken references — e.g. a <link> to a css file
               that was never written)

Run once before building (and optionally once more after the build to
confirm the final state). Do not replace this with ad-hoc per-file probes.

Usage:
  python3 resource_audit.py --resources /workspace/resources --workspace /workspace
"""
import argparse
import json
import os
import re
import sys


IMG_EXT = {".jpg": "jpeg", ".jpeg": "jpeg", ".png": "png", ".gif": "gif", ".webp": "webp",
           ".avif": "avif", ".bmp": "bmp", ".svg": "svg", ".ico": "ico"}
FONT_EXT = {".woff": "woff", ".woff2": "woff2", ".ttf": "ttf", ".otf": "otf", ".eot": "eot"}
TEXT_EXT = {".html", ".htm", ".css", ".js", ".mjs", ".json", ".xml", ".txt", ".md"}
SKIP_DIRS = {".git", "node_modules", ".claude", "prototypes", "resources", "__pycache__"}
MAX_TEXT_BYTES = 512 * 1024


def walk_files(root, max_depth=6):
    out = []
    base_depth = root.rstrip("/").count("/")
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        depth = dirpath.rstrip("/").count("/") - base_depth
        if depth >= max_depth:
            dirnames[:] = []
            continue
        for fn in sorted(filenames):
            out.append(os.path.join(dirpath, fn))
    return out


def image_info(path):
    info = {}
    ext = os.path.splitext(path)[1].lower()
    if ext == ".svg":
        try:
            with open(path, "r", errors="ignore") as f:
                head = f.read(4096)
            m = re.search(r'viewBox\s*=\s*["\']\s*[\d.\-]+\s+[\d.\-]+\s+([\d.]+)\s+([\d.]+)', head)
            if m:
                info["w"], info["h"] = int(float(m.group(1))), int(float(m.group(2)))
            else:
                mw = re.search(r'\bwidth\s*=\s*["\']\s*([\d.]+)', head)
                mh = re.search(r'\bheight\s*=\s*["\']\s*([\d.]+)', head)
                if mw and mh:
                    info["w"], info["h"] = int(float(mw.group(1))), int(float(mh.group(1)))
        except Exception:
            pass
    elif ext in IMG_EXT:
        try:
            from PIL import Image
            with Image.open(path) as im:
                info["w"], info["h"] = im.size
        except Exception as e:
            info["error"] = str(e)[:120]
    if "w" in info and info.get("h"):
        w, h = info["w"], info["h"]
        info["aspect"] = round(w / h, 3) if h else None
    return info


def font_info(path, ext):
    info = {"kind": ext}
    try:
        from fontTools.ttLib import TTFont
    except Exception:
        info["note"] = "fonttools not importable; family/style unknown"
        return info
    try:
        f = TTFont(path, fontNumber=0, lazy=True)
        name = f.get("name")
        fam = style = None
        if name is not None:
            def gn(i):
                r = name.getName(i, 3, 1, 0x409) or name.getName(i, 3, 0, 0)
                return r.toUnicode() if r is not None else None
            fam = gn(16) or gn(1)
            style = gn(17) or gn(2)
        if fam:
            info["family"] = fam
        if style:
            info["style"] = style
        os2 = f.get("OS/2")
        if os2 is not None and getattr(os2, "usWeightClass", None):
            info["weight"] = int(os2.usWeightClass)
        f.close()
    except Exception as e:
        msg = str(e)
        info["note"] = ("woff2 needs brotli" if "brotli" in msg.lower()
                        else "could not parse: %s" % msg[:80])
    return info


def referenced_basenames(workspace):
    refs = set()
    for path in walk_files(workspace, max_depth=5):
        ext = os.path.splitext(path)[1].lower()
        if ext not in TEXT_EXT:
            continue
        try:
            if os.path.getsize(path) > MAX_TEXT_BYTES:
                continue
            with open(path, "r", errors="ignore") as f:
                text = f.read()
        except Exception:
            continue
        for m in re.finditer(r'["\']?\b([\w.\-]{3,}?\.(?:png|jpe?g|gif|webp|avif|svg|ico|woff2?|ttf|otf|eot|mp4|webm|mp3|json|css|js))\b', text, re.IGNORECASE):
            refs.add(m.group(1))
    return refs


def main():
    ap = argparse.ArgumentParser(description="Inventory supplied assets and cross-check references.")
    ap.add_argument("--resources", required=True, help="resources directory")
    ap.add_argument("--workspace", default=None, help="workspace root for the reference cross-check")
    args = ap.parse_args()

    images, fonts, other, problems = [], [], [], []
    supplied = set()
    if os.path.isdir(args.resources):
        for path in walk_files(args.resources):
            rel = os.path.relpath(path, args.resources)
            supplied.add(os.path.basename(path))
            ext = os.path.splitext(path)[1].lower()
            entry = {"file": rel, "kb": round(os.path.getsize(path) / 1024.0, 1)}
            if ext in IMG_EXT:
                entry["kind"] = IMG_EXT[ext]
                entry.update(image_info(path))
                images.append(entry)
            elif ext in FONT_EXT:
                entry["kind"] = "font"
                entry.update(font_info(path, ext))
                fonts.append(entry)
            else:
                entry["kind"] = ext.lstrip(".") or "unknown"
                other.append(entry)
    else:
        problems.append("resources dir not found: %s" % args.resources)

    out = {
        "resources_dir": os.path.basename(args.resources.rstrip("/")) + "/",
        "counts": {"images": len(images), "fonts": len(fonts), "other": len(other)},
        "images": images,
        "fonts": fonts,
        "other": other,
        "problems": problems,
    }

    if args.workspace and os.path.isdir(args.workspace):
        refs = referenced_basenames(args.workspace)
        out["unused_supplied"] = sorted(supplied - refs)
        present = set()
        for path in walk_files(args.workspace, max_depth=5):
            present.add(os.path.basename(path))
        out["referenced_but_absent"] = sorted(b for b in refs if b not in present)

    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
