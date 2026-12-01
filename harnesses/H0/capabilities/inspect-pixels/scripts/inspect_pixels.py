"""Measure explicitly chosen regions of a raster reference."""
import argparse
from collections import Counter
from itertools import groupby
import json
from pathlib import Path
import re
from statistics import median

from PIL import Image, ImageChops


def runs(counts, fraction, span, offset):
    result = []
    for active, entries in groupby(enumerate(counts, offset), lambda entry: entry[1] / span >= fraction):
        if active:
            band = list(entries)
            result.append([band[0][0], band[-1][0] + 1])
    return result


def max_channel(image):
    red, green, blue = image.split()
    return ImageChops.lighter(ImageChops.lighter(red, green), blue)


def make_mask(crop, options):
    mode = options["mode"]
    threshold = options["threshold"]
    if mode in ("near", "far"):
        distance = max_channel(ImageChops.difference(crop, Image.new("RGB", crop.size, options["color"])))
        return distance.point(lambda value: 255 if (value <= threshold) == (mode == "near") else 0)
    if mode not in ("light", "dark"):
        raise ValueError(f"Unknown mask mode {mode!r}")
    luminance = crop.convert("L")
    return luminance.point(lambda value: 255 if (value <= threshold) == (mode == "dark") else 0)


def inspect_region(image, region, out):
    name = region["name"]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError(f"Invalid region name {name!r}")
    left, top, right, bottom = region.get("box", [0, 0, image.width, image.height])
    if not (0 <= left < right <= image.width and 0 <= top < bottom <= image.height):
        raise ValueError(f"Region {name!r} falls outside the source image")
    crop = image.crop((left, top, right, bottom))
    palette_size = region.get("colors", 5)
    result = {"name": name, "box": [left, top, right, bottom]}
    result["median_rgb"] = [median(channel.get_flattened_data()) for channel in crop.split()]
    palette = Counter(crop.get_flattened_data()).most_common(palette_size)
    result["palette"] = [{"rgb": list(rgb), "pixels": count} for rgb, count in palette]
    if "mask" in region:
        options = region["mask"]
        mask = make_mask(crop, options)
        bbox = mask.getbbox()
        result["matched_pixels"] = mask.histogram()[255]
        result["bbox"] = [bbox[0] + left, bbox[1] + top, bbox[2] + left, bbox[3] + top] if bbox else None
        rows = [mask.crop((0, y, mask.width, y + 1)).histogram()[255] for y in range(mask.height)]
        cols = [mask.crop((x, 0, x + 1, mask.height)).histogram()[255] for x in range(mask.width)]
        fraction = options.get("min_fraction", 0.01)
        if not 0 < fraction <= 1:
            raise ValueError("min_fraction must be greater than zero and at most one")
        result["row_runs"] = runs(rows, fraction, mask.width, top)
        result["col_runs"] = runs(cols, fraction, mask.height, left)
    if "scale" in region:
        scale = region["scale"]
        if scale <= 0:
            raise ValueError("scale must be positive")
        size = (max(1, round(crop.width * scale)), max(1, round(crop.height * scale)))
        path = out / f"{name}.png"
        crop.resize(size, Image.Resampling.NEAREST if scale >= 1 else Image.Resampling.LANCZOS).save(path)
        result["crop"] = str(path)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--regions", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    try:
        regions = json.loads(args.regions.read_text())
        if len({region["name"] for region in regions}) != len(regions):
            raise ValueError("Region names must be unique")
        args.out.mkdir(parents=True, exist_ok=True)
        with Image.open(args.image) as source:
            image = source.convert("RGB")
        result = {"image": str(args.image), "size": list(image.size),
                  "regions": [inspect_region(image, region, args.out) for region in regions]}
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
