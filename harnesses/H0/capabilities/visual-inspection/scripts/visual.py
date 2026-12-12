#!/usr/bin/env python3
"""Inspect supplied assets and compare reference and render image geometry."""
import argparse
from collections import Counter
import json
import struct
from pathlib import Path
import xml.etree.ElementTree as ET

from fontTools.ttLib import TTFont, TTLibError
from PIL import Image, ImageDraw, ImageOps

RASTER = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".ico", ".bmp", ".tiff"}
FONTS = {".woff", ".woff2", ".ttf", ".otf"}
PANEL = "#e2e8f0"


def rgb(image):
    alpha = image.convert("RGBA")
    background = Image.new("RGB", image.size, "white")
    background.paste(alpha, mask=alpha.getchannel("A"))
    return background


def color_hex(pixel):
    return "#" + "".join(f"{channel:02x}" for channel in pixel)


def region(image, box):
    if box is None:
        return image
    x, y, width, height = box
    if min(x, y) < 0 or min(width, height) < 1 or x + width > image.width or y + height > image.height:
        raise ValueError(f"box {box} is outside {image.width}x{image.height}")
    return image.crop((x, y, x + width, y + height))


def crop(args):
    with Image.open(args.image) as source:
        image = rgb(source)
    selected = region(image, args.box)
    options = args.point or []
    samples = [dict(x=x, y=y, color=color_hex(region(image, (x, y, 1, 1)).getpixel((0, 0))))
               for x, y in options]
    small = selected.copy()
    small.thumbnail((256, 256), Image.Resampling.NEAREST)
    colors = [dict(color=color_hex(pixel), samples=count)
              for pixel, count in Counter(small.get_flattened_data() if hasattr(small, "get_flattened_data") else small.getdata()).most_common(8)]
    if selected.width * selected.height * args.zoom ** 2 > 10_000_000:
        raise ValueError("output exceeds 10 million pixels; choose a smaller box or zoom")
    if args.zoom > 1:
        selected = selected.resize((selected.width * args.zoom, selected.height * args.zoom),
                                   Image.Resampling.NEAREST)
    selected.save(args.out)
    return dict(image=list(image.size), box=args.box, samples=samples,
                common_colors=colors, output=str(args.out))


def compare(args):
    with Image.open(args.reference) as source, Image.open(args.render) as rendered:
        left, right = rgb(source), rgb(rendered)
    original = [list(left.size), list(right.size)]
    left, right = region(left, args.box), region(right, args.box)
    scale = min(1, 760 / left.width, 1500 / max(left.height, right.height),
                1600 / (left.width + right.width))
    panels = [im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))),
                        Image.Resampling.LANCZOS) for im in (left, right)]
    gap, top = 12, 25
    canvas = Image.new("RGB", (panels[0].width + gap + panels[1].width,
                               max(im.height for im in panels) + top), PANEL)
    draw = ImageDraw.Draw(canvas)
    for offset, im, label, size in zip((0, panels[0].width + gap), panels,
                                       ("Reference", "Render"), original):
        draw.text((offset + 4, 6), f"{label} {size[0]} x {size[1]}", fill="black")
        canvas.paste(im, (offset, top))
    canvas.save(args.out)
    return dict(reference=original[0], render=original[1], box=args.box,
                display_scale=round(scale, 4), output=str(args.out))


def font_details(path):
    with TTFont(path, lazy=True) as font:
        names = font["name"]
        result = dict(family=names.getBestFamilyName(), style=names.getBestSubFamilyName())
        if "OS/2" in font:
            result["weight"] = font["OS/2"].usWeightClass
        if "fvar" in font:
            result["axes"] = {axis.axisTag: [axis.minValue, axis.defaultValue, axis.maxValue]
                              for axis in font["fvar"].axes}
        return result


def asset_details(path, root):
    ext = path.suffix.lower()
    entry = dict(path=path.relative_to(root).as_posix(), bytes=path.stat().st_size)
    thumbnail = None
    try:
        if ext in RASTER:
            with Image.open(path) as source:
                entry.update(kind="image", width=source.width, height=source.height)
                thumb = ImageOps.contain(source.convert("RGBA"), (148, 94))
                thumbnail = rgb(thumb)
        elif ext == ".svg":
            svg = ET.parse(path).getroot()
            entry.update(kind="svg", **{key: svg.get(key) for key in ("width", "height", "viewBox")})
        elif ext in FONTS:
            entry.update(kind="font", **font_details(path))
        else:
            entry.update(kind=ext.lstrip(".") or "file")
    except (OSError, ValueError, KeyError, TTLibError, ET.ParseError, struct.error, Image.DecompressionBombError) as exc:
        entry["error"] = str(exc)
    return entry, thumbnail


def save_sheet(thumbs, path):
    columns, width, height = 5, 160, 122
    rows = (len(thumbs) + columns - 1) // columns
    canvas = Image.new("RGB", (columns * width, rows * height), PANEL)
    draw = ImageDraw.Draw(canvas)
    for i, (index, thumb) in enumerate(thumbs):
        x, y = (i % columns) * width, (i // columns) * height
        canvas.paste(thumb, (x + (width - thumb.width) // 2, y + 4))
        draw.text((x + 7, y + 102), f"#{index}", fill="black")
    canvas.save(path)


def assets(args):
    if not args.directory.is_dir():
        raise ValueError(f"resource directory does not exist: {args.directory}")
    if args.out.resolve().is_relative_to(args.directory.resolve()):
        raise ValueError("choose an output directory outside the resource directory")
    args.out.mkdir(parents=True, exist_ok=True)
    entries, thumbs, sheets = [], [], []
    for index, path in enumerate(sorted(p for p in args.directory.rglob("*") if p.is_file()), 1):
        entry, thumbnail = asset_details(path, args.directory)
        entries.append(dict(index=index, **entry))
        if thumbnail is not None:
            thumbs.append((index, thumbnail))
        if len(thumbs) == 50:
            sheet = args.out / f"assets-{len(sheets) + 1}.png"
            save_sheet(thumbs, sheet)
            sheets.append(str(sheet))
            thumbs.clear()
    if thumbs:
        sheet = args.out / f"assets-{len(sheets) + 1}.png"
        save_sheet(thumbs, sheet)
        sheets.append(str(sheet))
    inventory = args.out / "assets.json"
    inventory.write_text(json.dumps(entries, indent=2) + "\n")
    return dict(count=len(entries), inventory=str(inventory), sheets=sheets)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    inventory = commands.add_parser("assets", help="inventory files and make raster contact sheets")
    inventory.add_argument("directory", type=Path)
    inventory.add_argument("--out", type=Path, required=True)
    inventory.set_defaults(run=assets)
    sampling = commands.add_parser("crop", help="inspect an image region and sample RGB colors")
    sampling.add_argument("image", type=Path)
    sampling.add_argument("--box", nargs=4, type=int, metavar=("X", "Y", "W", "H"))
    sampling.add_argument("--point", nargs=2, type=int, action="append", metavar=("X", "Y"))
    sampling.add_argument("--zoom", type=int, choices=range(1, 9), default=1)
    sampling.add_argument("--out", type=Path, required=True)
    sampling.set_defaults(run=crop)
    comparison = commands.add_parser("compare", help="align a reference and a screenshot at the same scale")
    comparison.add_argument("reference", type=Path)
    comparison.add_argument("render", type=Path)
    comparison.add_argument("--box", nargs=4, type=int, metavar=("X", "Y", "W", "H"))
    comparison.add_argument("--out", type=Path, required=True)
    comparison.set_defaults(run=compare)
    args = parser.parse_args()
    try:
        print(json.dumps(args.run(args)))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
