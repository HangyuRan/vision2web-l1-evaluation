"""Inventory local web fonts and draw labeled glyph samples."""
import argparse
from io import BytesIO
import json
from pathlib import Path

from fontTools.ttLib import TTFont, TTLibError
from PIL import Image, ImageDraw, ImageFont

FONT_SUFFIXES = {".woff", ".woff2", ".ttf", ".otf"}


def coverage_ranges(cmap):
    ranges = []
    for code in sorted(cmap):
        if ranges and code == ranges[-1][1] + 1:
            ranges[-1][1] = code
        else:
            ranges.append([code, code])
    return [[f"U+{start:04X}", f"U+{end:04X}"] for start, end in ranges]


def save_atlas(font, cmap, size, output):
    codes = [code for code in sorted(cmap) if 0xE000 <= code <= 0xF8FF]
    if not codes:
        return 0
    sfnt = BytesIO()
    font.flavor = None
    font.save(sfnt)
    sfnt.seek(0)
    face = ImageFont.truetype(sfnt, size=size)
    cell = max(72, size * 2)
    columns = min(12, len(codes))
    rows = (len(codes) + columns - 1) // columns
    atlas = Image.new("RGB", (columns * cell, rows * cell), "white")
    draw = ImageDraw.Draw(atlas)
    for index, code in enumerate(codes):
        x = index % columns * cell
        y = index // columns * cell
        draw.rectangle((x, y, x + cell - 1, y + cell - 1), outline="#dddddd")
        draw.text((x + cell / 2, y + (cell - 18) / 2), chr(code), fill="black", font=face, anchor="mm")
        draw.text((x + cell / 2, y + cell - 13), f"U+{code:04X}", fill="#444444", anchor="mm")
    atlas.save(output)
    return len(codes)


def inspect_font(path, text, atlas, size):
    with TTFont(path) as font:
        cmap = font.getBestCmap() or {}
        names = font["name"]
        os2 = font["OS/2"] if "OS/2" in font else None
        record = {
            "file": str(path), "family": names.getBestFamilyName(), "style": names.getBestSubFamilyName(),
            "weight_class": os2.usWeightClass if os2 else None, "italic": bool(font["head"].macStyle & 2),
            "axes": [{"tag": axis.axisTag, "min": axis.minValue, "default": axis.defaultValue, "max": axis.maxValue}
                     for axis in font["fvar"].axes] if "fvar" in font else [],
            "mapped_characters": len(cmap), "coverage": coverage_ranges(cmap),
            "missing": [{"char": char, "codepoint": f"U+{ord(char):04X}"}
                        for char in dict.fromkeys(text) if ord(char) not in cmap],
        }
        if atlas:
            count = save_atlas(font, cmap, size, atlas)
            record["atlas"] = str(atlas) if count else None
            record["atlas_glyphs"] = count
        return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path, help="Font files or directories searched recursively")
    parser.add_argument("--text", default="", help="Characters to check against each Unicode cmap")
    parser.add_argument("--atlas-dir", type=Path, help="Emit one PNG per face with BMP private-use mappings")
    parser.add_argument("--glyph-size", type=int, default=32)
    args = parser.parse_args()
    if args.glyph_size <= 0 or args.glyph_size > 96:
        parser.error("glyph-size must be in 1..96")
    paths = set()
    for path in args.paths:
        if path.is_dir():
            paths.update(file.resolve() for file in path.rglob("*")
                         if file.is_file() and file.suffix.lower() in FONT_SUFFIXES)
        elif path.is_file():
            paths.add(path.resolve())
        else:
            parser.error(f"{path} does not exist")
    if not paths:
        parser.error("No fonts found")
    if args.atlas_dir:
        args.atlas_dir.mkdir(parents=True, exist_ok=True)
    reports = []
    for index, path in enumerate(sorted(paths), 1):
        atlas = args.atlas_dir / f"{index:03d}-{path.stem}.png" if args.atlas_dir else None
        try:
            reports.append(inspect_font(path, args.text, atlas, args.glyph_size))
        except (OSError, TTLibError, KeyError, ValueError) as exc:
            reports.append({"file": str(path), "error": str(exc)})
    print(json.dumps({"fonts": reports}, indent=2, ensure_ascii=False))
    return int(any("error" in report for report in reports))


if __name__ == "__main__":
    raise SystemExit(main())
