"""Capture isolated Chromium cases and record rendered evidence."""
import argparse
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys

from playwright.sync_api import Error, expect, sync_playwright


PAGE_METRICS = """() => ({
  viewport: [innerWidth, innerHeight],
  document: [document.documentElement.scrollWidth, document.documentElement.scrollHeight],
  scroll: [scrollX, scrollY],
  broken_images: [...document.images].filter(img =>
    (img.currentSrc || img.getAttribute('src')) && img.complete && img.naturalWidth === 0
  ).map(img => img.currentSrc || img.src),
  fonts: [...document.fonts].map(({family, weight, style, status}) => ({family, weight, style, status}))
})"""

ELEMENT_METRICS = """(selector) => {
  const matches = document.querySelectorAll(selector);
  const element = matches[0];
  if (!element) return { count: 0 };
  const {x, y, width, height} = element.getBoundingClientRect();
  const css = getComputedStyle(element);
  return {
    count: matches.length,
    box: {x: x + scrollX, y: y + scrollY, width, height},
    scrollWidth: element.scrollWidth, clientWidth: element.clientWidth,
    text: (element.innerText ?? element.textContent ?? '').trim().slice(0, 240),
    styles: Object.fromEntries(
      ['display', 'position', 'fontFamily', 'fontSize', 'fontWeight', 'lineHeight',
       'whiteSpace', 'letterSpacing', 'overflowX', 'overflowY'].map(name => [name, css[name]])
    )
  };
}"""


def apply_step(page, step, timeout):
    action = step["action"]
    if action == "scroll":
        page.evaluate("([x, y]) => window.scrollTo({left: x, top: y, behavior: 'instant'})",
                      [step.get("x", 0), step["y"]])
        return
    target = page.locator(step["selector"])
    if action == "click":
        target.click()
    elif action == "fill":
        target.fill(step["value"])
    elif action == "press":
        target.press(step["value"])
    elif action == "expect-visible":
        expect(target).to_be_visible(timeout=timeout)
    elif action == "expect-hidden":
        expect(target).to_be_hidden(timeout=timeout)
    elif action == "expect-text":
        expect(target).to_contain_text(step["value"], timeout=timeout)
    elif action == "expect-attribute":
        expect(target).to_have_attribute(step["attribute"], step["value"], timeout=timeout)
    else:
        raise ValueError(f"Unknown action {action!r}")


def wait_for_fonts(page, timeout):
    # Trigger layout before checking the font set, including after an interaction.
    page.evaluate("() => document.documentElement.getBoundingClientRect().height")
    page.wait_for_function("document.fonts.status === 'loaded'", timeout=timeout)


def measure_elements(context, page, selectors):
    if not selectors:
        return {}
    cdp = context.new_cdp_session(page)
    cdp.send("DOM.enable")
    cdp.send("CSS.enable")
    root = cdp.send("DOM.getDocument")["root"]["nodeId"]
    results = {}
    for name, selector in selectors.items():
        result = page.evaluate(ELEMENT_METRICS, selector)
        if result["count"]:
            node = cdp.send("DOM.querySelector", {"nodeId": root, "selector": selector})["nodeId"]
            result["rendered_fonts"] = cdp.send("CSS.getPlatformFontsForNode", {"nodeId": node})["fonts"]
        results[name] = result
    return results


def empty_result(spec, case):
    return {"name": case["name"], "url": case.get("url", spec.get("url")),
            "status": "error", "http_status": None, "requested_viewport": case["viewport"],
            "steps_passed": 0, "console_errors": [], "page_errors": [],
            "failed_requests": [], "http_errors": []}


def capture_case(browser, spec, case, out):
    result = empty_result(spec, case)
    width, height = case["viewport"]
    timeout = spec.get("timeout_ms", 8000)
    with browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1) as context:
        page = context.new_page()
        page.set_default_timeout(timeout)
        page.on("console", lambda msg: result["console_errors"].append(msg.text) if msg.type == "error" else None)
        page.on("pageerror", lambda error: result["page_errors"].append(str(error)))
        page.on("requestfailed", lambda req: result["failed_requests"].append({"url": req.url, "reason": req.failure}))
        page.on("response", lambda res: result["http_errors"].append({"url": res.url, "status": res.status})
                if res.status >= 400 else None)
        try:
            response = page.goto(result["url"], wait_until=case.get("wait_until", "load"), timeout=timeout)
            result["http_status"] = response.status if response else None
            if response is None or not response.ok:
                raise ValueError(f"Navigation returned HTTP {result['http_status']}")
            if selector := case.get("ready"):
                page.locator(selector).wait_for(state="visible", timeout=timeout)
            wait_for_fonts(page, timeout)
            for step in case.get("steps", []):
                apply_step(page, step, timeout)
                result["steps_passed"] += 1
            wait_for_fonts(page, timeout)
            result.update(page.evaluate(PAGE_METRICS))
            result["horizontal_overflow"] = max(0, result["document"][0] - result["viewport"][0])
            result["elements"] = measure_elements(context, page, case.get("selectors", {}))
            screenshot = out / f"{case['name']}.png"
            screenshot.write_bytes(page.screenshot(full_page=case.get("full_page", True),
                                                   animations="disabled", timeout=timeout))
            result["screenshot"] = str(screenshot)
            result["status"] = "ok"
        except (Error, ValueError, KeyError, TypeError, AssertionError) as exc:
            result["error"] = str(exc)
    return result


def viewport_arg(value):
    match = re.fullmatch(r"([A-Za-z0-9_-]+):([1-9][0-9]*)x([1-9][0-9]*)", value)
    if not match:
        raise argparse.ArgumentTypeError("Use NAME:WIDTHxHEIGHT, for example mobile:375x812")
    name, width, height = match.groups()
    return {"name": name, "viewport": [int(width), int(height)]}


def save_report(manifest, cases):
    temporary = manifest.with_suffix(".tmp")
    temporary.write_text(json.dumps({"cases": cases}, indent=2) + "\n")
    temporary.replace(manifest)


def capture(spec, selected, browser_path, manifest):
    cases = []
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=browser_path, timeout=10_000,
                args=["--disable-gpu", "--disable-crash-reporter", "--no-zygote",
                      "--renderer-process-limit=1", "--num-raster-threads=1"],
            )
            for case in selected:
                cases.append(capture_case(browser, spec, case, manifest.parent))
                save_report(manifest, cases)
            browser.close()
    except Error as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


def supervise(timeout):
    worker = subprocess.Popen(["python3", str(Path(__file__).resolve()), *sys.argv[1:], "--worker"],
                              start_new_session=True)
    try:
        code = worker.wait(timeout)
    except subprocess.TimeoutExpired:
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(worker.pid, sig)
                worker.wait(1)
                break
            except ProcessLookupError:
                break
            except subprocess.TimeoutExpired:
                continue
        return f"Browser run exceeded {timeout:g}s. Review completed cases and retry only affected cases."
    if code:
        return f"Browser worker exited with status {code}. Check stderr for browser diagnostics."
    return None


def summarize(case):
    if case["status"] != "ok":
        first_line = case["error"].splitlines()[0] if case["error"] else "Unknown capture error"
        return f"{case['name']} error: {first_line}"
    width, height = case["document"]
    return (f"{case['name']} {case['url']} HTTP {case['http_status']} document={width}x{height} "
            f"overflow={case['horizontal_overflow']} broken_images={len(case['broken_images'])} "
            f"network_errors={len(case['failed_requests']) + len(case['http_errors'])} "
            f"js_errors={len(case['page_errors'])} steps={case['steps_passed']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--spec", type=Path)
    source.add_argument("--url", help="Page URL for the default-state quick capture")
    parser.add_argument("--viewport", action="append", type=viewport_arg, help="Quick capture NAME:WIDTHxHEIGHT; repeatable")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--browser", default="chromium", help="Chromium executable on PATH or by file path")
    parser.add_argument("--case", action="append", help="Capture only this named case; repeat to select several")
    parser.add_argument("--run-timeout", type=float, default=60, help="Overall browser-worker deadline in seconds")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        if bool(args.url) != bool(args.viewport):
            raise ValueError("Supply --viewport with --url only")
        if not math.isfinite(args.run_timeout) or args.run_timeout <= 0:
            raise ValueError("--run-timeout must be positive and finite")
        spec = json.loads(args.spec.read_text()) if args.spec else {"url": args.url, "cases": args.viewport}
        names = [case["name"] for case in spec["cases"]]
        if not names or len(names) != len(set(names)) or not all(re.fullmatch(r"[A-Za-z0-9_-]+", name) for name in names):
            raise ValueError("Cases require unique filename-safe names")
        selected = set(args.case or names)
        if unknown := selected.difference(names):
            raise ValueError(f"Unknown cases: {', '.join(sorted(unknown))}")
        browser_path = shutil.which(args.browser)
        if not browser_path:
            raise ValueError(f"Chromium executable not found: {args.browser}")
        args.out.mkdir(parents=True, exist_ok=True)
        cases = [case for case in spec["cases"] if case["name"] in selected]
        manifest = args.out / "probe.json"
        if args.worker:
            return capture(spec, cases, browser_path, manifest)
        save_report(manifest, [])
        error = supervise(args.run_timeout)
        results = json.loads(manifest.read_text())["cases"]
        for case in cases[len(results):]:
            results.append({**empty_result(spec, case), "error": error or "Browser produced no result"})
        save_report(manifest, results)
    except (OSError, ValueError, KeyError, TypeError, Error) as exc:
        parser.error(str(exc))
    print(manifest)
    for case in results:
        print(summarize(case), file=sys.stderr)
    if error and all(case["status"] == "ok" for case in results):
        print(error, file=sys.stderr)
    return int(bool(error) or any(case["status"] != "ok" for case in results))


if __name__ == "__main__":
    raise SystemExit(main())
