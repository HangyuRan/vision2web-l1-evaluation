"""Capture isolated Chromium cases and record rendered evidence."""
import argparse
import json
from pathlib import Path
import re
import shutil

from playwright.sync_api import Error, expect, sync_playwright


PAGE_METRICS = """() => ({
  viewport: [innerWidth, innerHeight],
  document: [document.documentElement.scrollWidth, document.documentElement.scrollHeight],
  scroll: [scrollX, scrollY],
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


def capture_case(browser, spec, case, out):
    url = case.get("url", spec.get("url"))
    width, height = case["viewport"]
    name = case["name"]
    timeout = spec.get("timeout_ms", 8000)
    result = {"name": name, "url": url, "status": "error", "http_status": None,
              "requested_viewport": [width, height],
              "steps_passed": 0, "console_errors": [], "page_errors": [],
              "failed_requests": [], "http_errors": []}
    with browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1) as context:
        page = context.new_page()
        page.set_default_timeout(timeout)
        page.on("console", lambda msg: result["console_errors"].append(msg.text) if msg.type == "error" else None)
        page.on("pageerror", lambda error: result["page_errors"].append(str(error)))
        page.on("requestfailed", lambda req: result["failed_requests"].append({"url": req.url, "reason": req.failure}))
        page.on("response", lambda res: result["http_errors"].append({"url": res.url, "status": res.status})
                if res.status >= 400 else None)
        try:
            response = page.goto(url, wait_until=case.get("wait_until", "load"), timeout=timeout)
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
            result["elements"] = measure_elements(context, page, case.get("selectors", {}))
            screenshot = out / f"{name}.png"
            screenshot.write_bytes(page.screenshot(full_page=case.get("full_page", True),
                                                   animations="disabled", timeout=timeout))
            result["screenshot"] = str(screenshot)
            result["status"] = "ok"
        except (Error, ValueError, KeyError, TypeError, AssertionError) as exc:
            result["error"] = str(exc)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--browser", default="chromium", help="Chromium executable on PATH or by file path")
    parser.add_argument("--case", action="append", help="Capture only this named case; repeat to select several")
    args = parser.parse_args()
    try:
        spec = json.loads(args.spec.read_text())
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
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=browser_path,
                args=["--disable-gpu", "--disable-crash-reporter", "--no-zygote",
                      "--renderer-process-limit=1", "--num-raster-threads=1"],
            )
            cases = [capture_case(browser, spec, case, args.out) for case in spec["cases"]
                     if case["name"] in selected]
            browser.close()
    except (OSError, ValueError, KeyError, TypeError, Error) as exc:
        parser.error(str(exc))
    report = {"cases": cases}
    manifest = args.out / "probe.json"
    manifest.write_text(json.dumps(report, indent=2) + "\n")
    print(manifest)
    return int(any(case["status"] != "ok" for case in cases))


if __name__ == "__main__":
    raise SystemExit(main())
