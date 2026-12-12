#!/usr/bin/env python3
"""Inspect supplied assets and compare reference and render image geometry."""
import argparse
from collections import Counter
from itertools import groupby
import json
import re
import struct
from pathlib import Path
import xml.etree.ElementTree as ET

from fontTools.ttLib import TTFont, TTLibError
from PIL import Image, ImageChops, ImageDraw, ImageOps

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


def parse_color(value):
    if not re.fullmatch(r"#?[0-9a-fA-F]{6}", value):
        raise argparse.ArgumentTypeError("expected a color such as #003344")
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def region(image, box):
    if box is None:
        return image
    x, y, width, height = box
    if min(x, y) < 0 or min(width, height) < 1 or x + width > image.width or y + height > image.height:
        raise ValueError(f"box {box} is outside {image.width}x{image.height}")
    return image.crop((x, y, x + width, y + height))


def ink_bands(image, background, tolerance, box):
    delta = ImageChops.difference(image, Image.new("RGB", image.size, background))
    red, green, blue = delta.split()
    maximum = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    columns, rows = maximum.point([int(value > tolerance) for value in range(256)]).getprojection()

    def runs(projection, origin):
        for visible, group in groupby(enumerate(projection, origin), lambda entry: entry[1]):
            if visible:
                first = last = next(group)[0]
                for last, _ in group:
                    pass
                yield [first, last]

    x, y = box[:2]
    return dict(background=color_hex(background), tolerance=tolerance,
                columns=list(runs(columns, x)), rows=list(runs(rows, y)))


def crop(args):
    with Image.open(args.image) as source:
        image = rgb(source)
    selected = region(image, args.box)
    options = args.point or []
    samples = [dict(x=x, y=y, color=color_hex(region(image, (x, y, 1, 1)).getpixel((0, 0))))
               for x, y in options]
    scans = [scan_line(image, line, args.match, args.tolerance) for line in args.scan]
    small = selected.copy()
    small.thumbnail((256, 256), Image.Resampling.NEAREST)
    colors = [dict(color=color_hex(pixel), samples=count)
              for pixel, count in Counter(small.get_flattened_data() if hasattr(small, "get_flattened_data") else small.getdata()).most_common(8)]
    result = dict(image=list(image.size), box=args.box, samples=samples,
                  scans=scans, common_colors=colors, output=str(args.out) if args.out else None)
    if args.ink_background is not None:
        result["ink"] = ink_bands(selected, args.ink_background, args.tolerance, args.box)
    if args.out:
        if selected.width * selected.height * args.zoom ** 2 > 10_000_000:
            raise ValueError("output exceeds 10 million pixels; choose a smaller box or zoom")
        if args.zoom > 1:
            selected = selected.resize((selected.width * args.zoom, selected.height * args.zoom),
                                       Image.Resampling.NEAREST)
        selected.save(args.out)
    return result


def scan_line(image, line, target, tolerance):
    x1, y1, x2, y2 = line
    if x1 != x2 and y1 != y2 or x2 < x1 or y2 < y1:
        raise ValueError("scan endpoints must run left to right or top to bottom")
    region(image, (x1, y1, x2 - x1 + 1, y2 - y1 + 1))
    step_x, step_y = int(x2 > x1), int(y2 > y1)
    offsets = range(max(x2 - x1, y2 - y1) + 1)

    def point(offset):
        return [x1 + step_x * offset, y1 + step_y * offset]

    if target is None:
        start = 0
        color = image.getpixel(tuple(point(start)))
        bands = []
        for offset in offsets[1:]:
            pixel = image.getpixel(tuple(point(offset)))
            if not similar(pixel, color, tolerance):
                if offset - start >= 3:
                    bands.append(dict(bounds=point(start) + point(offset - 1), color=color_hex(color)))
                start, color = offset, pixel
        if len(offsets) - start >= 3:
            bands.append(dict(bounds=point(start) + point(len(offsets) - 1), color=color_hex(color)))
        return dict(line=line, tolerance=tolerance, bands=bands)

    runs = []
    for matching, offsets_in_run in groupby(
            offsets, lambda offset: similar(image.getpixel(tuple(point(offset))), target, tolerance)):
        if matching:
            start = end = next(offsets_in_run)
            for end in offsets_in_run:
                pass
            runs.append(point(start) + point(end))
    return dict(line=line, color=color_hex(target), tolerance=tolerance, runs=runs)


def similar(pixel, target, tolerance):
    return max(abs(a - b) for a, b in zip(pixel, target)) <= tolerance


def comparison_board(reference, render, output, box=None, render_box=None):
    if render_box is not None and box is None:
        raise ValueError("render box requires a reference box")
    with Image.open(reference) as source, Image.open(render) as rendered:
        left, right = rgb(source), rgb(rendered)
    original = [list(left.size), list(right.size)]
    left = region(left, box)
    right = region(right, render_box if render_box is not None else box)
    panel_width = max(left.width, right.width) if render_box is not None else left.width
    scale = min(1, 760 / panel_width, 1500 / max(left.height, right.height),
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
    canvas.save(output)
    result = dict(reference=original[0], render=original[1], box=box,
                  display_scale=round(scale, 4), output=str(output))
    if render_box is not None:
        result["render_box"] = render_box
    return result


def compare(args):
    return comparison_board(args.reference, args.render, args.out, args.box, args.render_box)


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
    sampling.add_argument("--scan", nargs=4, type=int, action="append", default=[],
                          metavar=("X1", "Y1", "X2", "Y2"))
    sampling.add_argument("--match", type=parse_color, help="RGB hex color to find instead of reporting bands")
    sampling.add_argument("--ink-background", type=parse_color,
                          help="RGB background for occupied row and column bands within --box")
    sampling.add_argument("--tolerance", type=int, help="maximum background or scan difference per channel")
    sampling.add_argument("--zoom", type=int, choices=range(1, 9), default=1)
    sampling.add_argument("--out", type=Path, help="optional crop PNG destination")
    sampling.set_defaults(run=crop)
    comparison = commands.add_parser("compare", help="align a reference and a screenshot at the same scale")
    comparison.add_argument("reference", type=Path)
    comparison.add_argument("render", type=Path)
    comparison.add_argument("--box", nargs=4, type=int, metavar=("X", "Y", "W", "H"))
    comparison.add_argument("--render-box", nargs=4, type=int, metavar=("X", "Y", "W", "H"),
                            help="use a separate box in the render when the same region has shifted")
    comparison.add_argument("--out", type=Path, required=True)
    comparison.set_defaults(run=compare)
    args = parser.parse_args()
    if args.run == crop:
        if args.match is not None and not args.scan:
            parser.error("--match requires --scan")
        if args.ink_background is not None and not args.box:
            parser.error("--ink-background requires --box")
        if args.tolerance is None:
            if args.match is not None:
                args.tolerance = 0
            elif args.ink_background is not None and not args.scan:
                args.tolerance = 24
            else:
                args.tolerance = 12
        if not 0 <= args.tolerance <= 255:
            parser.error("--tolerance must be 0 to 255")
        if args.zoom != 1 and not args.out:
            parser.error("--zoom requires --out")
    try:
        print(json.dumps(args.run(args)))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
