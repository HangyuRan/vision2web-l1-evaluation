"""Capture browser cases and compare them with same-scale raster references."""
import argparse
from itertools import groupby
import json
from pathlib import Path
import subprocess

from PIL import Image, ImageChops, ImageEnhance, ImageStat


def compare_region(reference, actual, name, out, box, threshold, fraction):
    if box is not None:
        x0, y0, x1, y1 = box
        if not (0 <= x0 < x1 <= min(reference.width, actual.width)
                and 0 <= y0 < y1 <= min(reference.height, actual.height)):
            raise ValueError(f"Region {name!r} must fit both images")
        reference, actual = reference.crop(box), actual.crop(box)
    else:
        x0, y0 = 0, 0
    overlap = (0, 0, min(reference.width, actual.width), min(reference.height, actual.height))
    difference = ImageChops.difference(reference.crop(overlap), actual.crop(overlap))
    r, g, b = difference.split()
    peak = ImageChops.lighter(ImageChops.lighter(r, g), b)
    mask = peak.point(lambda value: 255 if value > threshold else 0)
    rows = [mask.crop((0, row, mask.width, row + 1)).histogram()[255] for row in range(mask.height)]
    bands = []
    for active, entries in groupby(enumerate(rows, y0), lambda entry: entry[1] / mask.width >= fraction):
        if active:
            group = list(entries)
            bands.append({"rows": [group[0][0], group[-1][0] + 1],
                          "peak_fraction": round(max(count for _, count in group) / mask.width, 4)})
    panel = Image.new("RGB", (reference.width + actual.width + difference.width + 16,
                             max(reference.height, actual.height)), "#bdbdbd")
    panel.paste(reference, (0, 0))
    panel.paste(actual, (reference.width + 8, 0))
    panel.paste(ImageEnhance.Brightness(difference).enhance(3),
                (reference.width + actual.width + 16, 0))
    panel_path = out / f"{name}.png"
    panel.save(panel_path)
    return {"name": name, "overlap_box": [x0, y0, x0 + overlap[2], y0 + overlap[3]],
            "mean_absolute_rgb": round(sum(ImageStat.Stat(difference).mean) / 3, 4),
            "changed_fraction": round(sum(rows) / (mask.width * mask.height), 6),
            "row_bands": bands, "panel": str(panel_path)}


def open_image(path):
    with Image.open(path) as image:
        return image.convert("RGB")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--browser", default="chromium")
    parser.add_argument("--threshold", type=int, default=30)
    parser.add_argument("--row-fraction", type=float, default=0.05)
    args = parser.parse_args()
    if not (0 <= args.threshold <= 255 and 0 < args.row_fraction <= 1):
        parser.error("Use threshold 0..255 and row-fraction >0 and <=1")
    try:
        spec = json.loads(args.spec.read_text())
        refs = {case["name"]: open_image(args.spec.parent / case["reference"]) for case in spec["cases"]}
        out = args.out
        probe = Path(__file__).resolve().parents[2] / "probe-page" / "scripts" / "probe_page.py"
        capture = subprocess.run(["python3", str(probe), "--spec", str(args.spec), "--out",
                                  str(out / "captures"), "--browser", args.browser], check=False,
                                 capture_output=True, text=True)
        if not capture.stdout.strip():
            raise ValueError(capture.stderr.strip() or "Browser probe produced no manifest")
        manifest = Path(capture.stdout.strip())
        cases = json.loads(manifest.read_text())["cases"]
        observations = {case["name"]: case for case in cases}
        results = []
        for case in spec["cases"]:
            name = case["name"]
            observation = observations[name]
            if observation["status"] != "ok":
                results.append({"name": name, "status": "error", "error": observation["error"]})
                continue
            reference = refs[name]
            actual = open_image(observation["screenshot"])
            regions = [("full", None)]
            extra = case.get("regions", {})
            if "full" in extra or any(not key or not all(c.isalnum() or c in "-_" for c in key) for key in extra):
                raise ValueError("Region names must be filename-safe and distinct from 'full'")
            regions.extend(extra.items())
            case_dir = out / "panels" / name
            case_dir.mkdir(parents=True, exist_ok=True)
            results.append({"name": name, "status": "ok", "reference_size": list(reference.size),
                            "actual_size": list(actual.size),
                            "size_delta": [actual.width - reference.width, actual.height - reference.height],
                            "regions": [compare_region(reference, actual, region_name, case_dir, box,
                                                       args.threshold, args.row_fraction) for region_name, box in regions]})
        report = {"capture_manifest": str(manifest), "threshold": args.threshold,
                  "row_fraction": args.row_fraction, "cases": results}
        path = out / "comparison.json"
        path.write_text(json.dumps(report, indent=2) + "\n")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    print(path)
    return capture.returncode


if __name__ == "__main__":
    raise SystemExit(main())
