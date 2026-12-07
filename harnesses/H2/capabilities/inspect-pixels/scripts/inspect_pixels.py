"""Measure explicitly chosen regions of a raster reference."""
import argparse
from collections import Counter
from itertools import groupby
import json
from pathlib import Path
import re
from statistics import median

from PIL import Image, ImageChops


def runs(counts, minimum, offset, max_gap=0):
    result = []
    for active, entries in groupby(enumerate(counts, offset), lambda entry: entry[1] >= minimum):
        if active:
            band = list(entries)
            start, end = band[0][0], band[-1][0] + 1
            if result and start - result[-1][1] <= max_gap:
                result[-1][1] = end
            else:
                result.append([start, end])
    return result


def max_channel(image):
    red, green, blue = image.split()
    return ImageChops.lighter(ImageChops.lighter(red, green), blue)


def make_mask(crop, options):
    mode = options["mode"]
    threshold = options.get("threshold")
    if type(threshold) is not int or not 0 <= threshold <= 255:
        raise ValueError("mask.threshold must be an integer from 0 to 255")
    if mode in ("near", "far"):
        if "color" not in options:
            raise ValueError(f"mask.color is required in {mode} mode")
        distance = max_channel(ImageChops.difference(crop, Image.new("RGB", crop.size, options["color"])))
        return distance.point(lambda value: 255 if (value <= threshold) == (mode == "near") else 0)
    if mode not in ("light", "dark"):
        raise ValueError(f"Unknown mask mode {mode!r}")
    luminance = crop.convert("L")
    return luminance.point(lambda value: 255 if (value <= threshold) == (mode == "dark") else 0)


def crop_box(image, box):
    left, top, right, bottom = box
    if not all(type(coordinate) is int for coordinate in box) or not (
            0 <= left < right <= image.width and 0 <= top < bottom <= image.height):
        raise ValueError(f"Box {box} falls outside the {image.width}×{image.height} image or has invalid coordinates")
    return image.crop(box)


def absolute_box(bbox, left, top):
    return [bbox[0] + left, bbox[1] + top, bbox[2] + left, bbox[3] + top] if bbox else None


def palette(pixels, count):
    return [{"rgb": list(rgb), "pixels": frequency}
            for rgb, frequency in Counter(pixels).most_common(count)]


def measure_mask(crop, options, origin=(0, 0)):
    """Summarize an RGB crop mask in half-open source coordinates."""
    left, top = origin
    mask = make_mask(crop, options)
    fraction = options.get("min_fraction", 0.01)
    if not 0 < fraction <= 1:
        raise ValueError("min_fraction must be greater than zero and at most one")
    row_minimum = options.get("min_row_pixels")
    max_gap = options.get("max_row_gap", 0)
    masked_colors = options.get("masked_colors", 0)
    if isinstance(masked_colors, bool):
        masked_colors = 5 if masked_colors else 0
    if "min_row_pixels" in options and (type(row_minimum) is not int or row_minimum <= 0):
        raise ValueError("min_row_pixels must be a positive integer")
    if type(max_gap) is not int or max_gap < 0:
        raise ValueError("max_row_gap must be a nonnegative integer")
    if type(masked_colors) is not int or masked_colors < 0:
        raise ValueError("masked_colors must be a boolean or nonnegative integer")

    rows = [mask.crop((0, y, mask.width, y + 1)).histogram()[255] for y in range(mask.height)]
    cols = [mask.crop((x, 0, x + 1, mask.height)).histogram()[255] for x in range(mask.width)]
    # Use the same division as the documented share threshold, including exact boundary cases.
    row_runs = (runs(rows, row_minimum, top, max_gap) if row_minimum is not None
                else runs((count / mask.width for count in rows), fraction, top, max_gap))
    result = {"matched_pixels": sum(rows), "bbox": absolute_box(mask.getbbox(), left, top),
              "row_runs": row_runs,
              "col_runs": runs((count / mask.height for count in cols), fraction, left)}
    if options.get("row_boxes"):
        result["row_boxes"] = [
            absolute_box(mask.crop((0, start - top, mask.width, end - top)).getbbox(), left, start)
            for start, end in row_runs
        ]
    if masked_colors:
        pixels = (rgb for rgb, selected in zip(crop.get_flattened_data(), mask.get_flattened_data()) if selected)
        result["masked_palette"] = palette(pixels, masked_colors)
    return result


def inspect_region(image, region, out):
    name = region["name"]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError(f"Invalid region name {name!r}")
    box = region.get("box", [0, 0, image.width, image.height])
    crop = crop_box(image, box)
    palette_size = region.get("colors", 5)
    result = {"name": name, "box": box}
    result["median_rgb"] = [median(channel.get_flattened_data()) for channel in crop.split()]
    result["palette"] = palette(crop.get_flattened_data(), palette_size) if palette_size > 0 else []
    if "mask" in region:
        result.update(measure_mask(crop, region["mask"], box[:2]))
    if "scale" in region:
        scale = region["scale"]
        if scale <= 0:
            raise ValueError("scale must be positive")
        size = (max(1, round(crop.width * scale)), max(1, round(crop.height * scale)))
        path = out / f"{name}.png"
        crop.resize(size, Image.Resampling.NEAREST if scale >= 1 else Image.Resampling.LANCZOS).save(path)
        result["crop"] = str(path)
    return result


def crop_arg(value):
    name, separator, coordinates = value.partition(":")
    if separator and re.fullmatch(r"[A-Za-z0-9_-]+", name):
        parts = coordinates.split(",")
        if len(parts) == 4 and all(part.isascii() and part.isdecimal() for part in parts):
            return {"name": name, "box": [int(part) for part in parts], "scale": 1}
    raise argparse.ArgumentTypeError("Use NAME:LEFT,TOP,RIGHT,BOTTOM for a native crop")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--regions", type=Path)
    mode.add_argument("--crop", action="append", type=crop_arg, help="Native crop NAME:L,T,R,B; repeatable")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    try:
        regions = json.loads(args.regions.read_text()) if args.regions else args.crop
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
