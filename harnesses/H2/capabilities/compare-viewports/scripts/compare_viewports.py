"""Capture browser cases and compare them with same-scale raster references."""
import argparse
from itertools import groupby
import json
from pathlib import Path
import re
import subprocess
import sys

from PIL import Image, ImageChops, ImageEnhance, ImageStat

CAPABILITIES = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CAPABILITIES / "inspect-pixels" / "scripts"))
from inspect_pixels import crop_box, measure_mask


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


def compare_landmark(reference, actual, name, out, landmark):
    ref_box = landmark["reference_box"]
    actual_box = landmark.get("actual_box", ref_box)
    ref_crop = crop_box(reference, ref_box)
    actual_crop = crop_box(actual, actual_box)
    options = {**landmark["mask"], "row_boxes": True}
    ref_mask = measure_mask(ref_crop, options, ref_box[:2])
    actual_mask = measure_mask(actual_crop, options, actual_box[:2])
    ref_bounds, actual_bounds = ref_mask["bbox"], actual_mask["bbox"]
    panel = Image.new("RGB", (ref_crop.width + actual_crop.width + 8,
                             max(ref_crop.height, actual_crop.height)), "#bdbdbd")
    panel.paste(ref_crop, (0, 0))
    panel.paste(actual_crop, (ref_crop.width + 8, 0))
    panel_path = out / f"{name}.png"
    panel.save(panel_path)
    return {"name": name, "reference_box": ref_box, "actual_box": actual_box,
            "reference": ref_mask, "actual": actual_mask,
            "bbox_delta": [b - a for a, b in zip(ref_bounds, actual_bounds)] if ref_bounds and actual_bounds else None,
            "panel": str(panel_path)}


def check_names(names, description):
    if not all(re.fullmatch(r"[A-Za-z0-9_-]+", name) for name in names):
        raise ValueError(f"{description} names must be filename-safe")


def reference_arg(value):
    name, separator, path = value.partition("=")
    if not separator or not name or not path:
        raise argparse.ArgumentTypeError("Use NAME=IMAGE, for example mobile=refs/mobile.jpg")
    return name, Path(path)


def summarize(case):
    if case["status"] != "ok":
        first_line = (case["error"] or "Capture failed").splitlines()[0]
        return f"{case['name']} error: {first_line}"
    summary = (f"{case['name']} reference={case['reference_size']} render={case['actual_size']} "
               f"size_delta={case['size_delta']}")
    if case["regions"] and case["regions"][0]["name"] == "full":
        region = case["regions"][0]
        summary += f" changed={region['changed_fraction']:.1%} panel={region['panel']}"
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--spec", type=Path)
    source.add_argument("--reference", type=reference_arg, action="append",
                        help="Compare a named capture to an image, NAME=IMAGE; repeatable")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--browser", default="chromium")
    parser.add_argument("--case", action="append", help="Compare only this named case; repeat to select several")
    parser.add_argument("--captures", type=Path, help="Reuse an existing probe.json and its adjacent PNGs")
    parser.add_argument("--run-timeout", type=float, help="Overall live browser deadline in seconds")
    parser.add_argument("--threshold", type=int, default=30)
    parser.add_argument("--row-fraction", type=float, default=0.05)
    args = parser.parse_args()
    if not (0 <= args.threshold <= 255 and 0 < args.row_fraction <= 1):
        parser.error("Use threshold 0..255 and row-fraction >0 and <=1")
    try:
        manifest = args.captures
        if args.reference:
            if manifest is None:
                raise ValueError("--reference requires --captures")
            spec = {"cases": [{"name": name, "reference": path} for name, path in args.reference]}
            reference_root = Path.cwd()
        else:
            spec = json.loads(args.spec.read_text())
            reference_root = args.spec.parent
        names = [case["name"] for case in spec["cases"]]
        check_names(names, "Case")
        if not names or len(names) != len(set(names)):
            raise ValueError("Cases require unique names")
        selected = set(args.case or names)
        if unknown := selected.difference(names):
            raise ValueError(f"Unknown cases: {', '.join(sorted(unknown))}")
        out = args.out
        capture_failed = False
        if manifest is None:
            probe = CAPABILITIES / "probe-page" / "scripts" / "probe_page.py"
            command = ["python3", str(probe), "--spec", str(args.spec), "--out",
                       str(out / "captures"), "--browser", args.browser]
            for name in args.case or []:
                command.extend(["--case", name])
            if args.run_timeout is not None:
                command.extend(["--run-timeout", str(args.run_timeout)])
            capture = subprocess.run(command, check=False, capture_output=True, text=True)
            if not capture.stdout.strip():
                raise ValueError(capture.stderr.strip() or "Browser probe produced no manifest")
            capture_failed = capture.returncode != 0
            print(capture.stderr, end="", file=sys.stderr)
            manifest = Path(capture.stdout.strip())
        cases = json.loads(manifest.read_text())["cases"]
        observations = {case["name"]: case for case in cases}
        results = []
        for case in spec["cases"]:
            name = case["name"]
            if name not in selected:
                continue
            if name not in observations:
                raise ValueError(f"Capture manifest has no case {name!r}")
            observation = observations[name]
            if observation["status"] != "ok":
                results.append({"name": name, "status": "error", "error": observation["error"]})
                continue
            viewport = observation.get("requested_viewport", observation.get("viewport"))
            if "viewport" in case and viewport != case["viewport"]:
                raise ValueError(f"Capture viewport for {name!r} is {viewport}, expected {case['viewport']}")
            reference = open_image(reference_root / case["reference"])
            actual = open_image(manifest.parent / f"{name}.png")
            regions = [("full", None)] if case.get("compare_full", True) else []
            extra = case.get("regions", {})
            landmarks = case.get("landmarks", {})
            if "full" in extra or any(not key or not all(c.isalnum() or c in "-_" for c in key) for key in extra):
                raise ValueError("Region names must be filename-safe and distinct from 'full'")
            check_names(landmarks, "Landmark")
            if not (regions or extra or landmarks):
                raise ValueError(f"Case {name!r} requires a region or landmark when compare_full is false")
            regions.extend(extra.items())
            case_dir = out / "panels" / name
            case_dir.mkdir(parents=True, exist_ok=True)
            landmark_dir = case_dir / "landmarks"
            if landmarks:
                landmark_dir.mkdir(exist_ok=True)
            results.append({"name": name, "status": "ok", "reference_size": list(reference.size),
                            "actual_size": list(actual.size),
                            "size_delta": [actual.width - reference.width, actual.height - reference.height],
                            "regions": [compare_region(reference, actual, region_name, case_dir, box,
                                                       args.threshold, args.row_fraction) for region_name, box in regions],
                            "landmarks": [compare_landmark(reference, actual, landmark_name, landmark_dir, landmark)
                                          for landmark_name, landmark in landmarks.items()]})
        report = {"capture_manifest": str(manifest), "threshold": args.threshold,
                  "row_fraction": args.row_fraction, "cases": results}
        path = out / "comparison.json"
        path.write_text(json.dumps(report, indent=2) + "\n")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    print(path)
    for case in results:
        print(summarize(case), file=sys.stderr)
    return int(capture_failed or any(case["status"] != "ok" for case in results))


if __name__ == "__main__":
    raise SystemExit(main())
