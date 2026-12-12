#!/usr/bin/env python3
"""Capture responsive screenshots and test a preview or the delivered launcher."""
import argparse
from contextlib import contextmanager
import ctypes
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import runpy
import signal
import socket
import subprocess
import tempfile
import time
from urllib.parse import urlsplit

from playwright.sync_api import Error as BrowserError, expect, sync_playwright

VIEWS = {"desktop": (1920, 1080), "tablet": (1024, 768), "mobile": (375, 812)}
LOOPBACK = {"localhost", "127.0.0.1", "::1"}
PR_SET_CHILD_SUBREAPER = 36
METRICS = """
selectors => {
  const width = document.documentElement.clientWidth;
  const documentWidth = Math.max(document.body.scrollWidth, document.documentElement.scrollWidth);
  const rect = e => {
    const r = e.getBoundingClientRect();
    return {x: r.x + scrollX, y: r.y + scrollY, width: r.width, height: r.height};
  };
  const label = e => e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') +
    Array.from(e.classList).slice(0, 3).map(c => '.' + c).join('');
  const overflow = documentWidth - innerWidth;
  const candidates = overflow > 0 ? Array.from(document.body.querySelectorAll('*'))
    .map(e => [e, e.getBoundingClientRect()])
    .filter(([e, r]) => r.width > 0 && r.height > 0 && r.right > width + 1 &&
      getComputedStyle(e).visibility !== 'hidden')
    .sort((a, b) => b[1].right - a[1].right).slice(0, 10)
    .map(([e]) => ({element: label(e), ...rect(e)})) : [];
  const broken = Array.from(document.images).filter(i =>
    (i.currentSrc || i.getAttribute('src') || i.getAttribute('srcset')) &&
    (i.complete ? !i.naturalWidth : i.loading !== 'lazy' || i.getClientRects().length));
  return {
    title: document.title,
    document: {width: documentWidth, height: document.documentElement.scrollHeight},
    horizontal_overflow_px: Math.max(0, overflow),
    overflow_candidates: candidates,
    broken_images: {count: broken.length,
      sources: broken.slice(0, 12).map(i => (i.currentSrc || i.src || i.srcset).slice(0, 250))},
    visible_text_length: document.body.innerText.trim().length,
    fonts: Array.from(document.fonts).map(f =>
      ({family:f.family, weight:f.weight, style:f.style, status:f.status})),
    elements: selectors.map(selector => {
      const e = document.querySelector(selector);
      if (!e) return {selector, found: false};
      const s = getComputedStyle(e);
      return {selector, found: true, ...rect(e), display:s.display, visibility:s.visibility,
        font:s.fontFamily, size:s.fontSize, weight:s.fontWeight, line_height:s.lineHeight,
        color:s.color, background:s.backgroundColor};
    })
  };
}
"""
SETTLE = """
async timeout => {
  // Bring lazy image resources into the same bounded initial check.
  for (const img of document.images) {
    if (img.loading === 'lazy' && img.getClientRects().length) img.loading = 'eager';
  }
  await Promise.race([
    Promise.allSettled([document.fonts.ready, ...Array.from(document.images)
      .filter(img => img.getClientRects().length && !img.complete).map(img => img.decode())]),
    new Promise(resolve => setTimeout(resolve, timeout))
  ]);
}
"""


def listening(port):
    for family, kind, protocol, _, address in socket.getaddrinfo("localhost", port, type=socket.SOCK_STREAM):
        with socket.socket(family, kind, protocol) as connection:
            connection.settimeout(0.25)
            if connection.connect_ex(address) == 0:
                return True
    return False


def ready(port, path):
    connection = HTTPConnection("localhost", port, timeout=0.4)
    try:
        connection.request("GET", path)
        return 200 <= connection.getresponse().status < 400
    except (OSError, HTTPException):
        return False
    finally:
        connection.close()


def child_pids(pid):
    try:
        return [int(child) for child in Path(f"/proc/{pid}/task/{pid}/children").read_text().split()]
    except FileNotFoundError:
        return []


def descendants(pid):
    for child in child_pids(pid):
        yield from descendants(child)
        yield child


def cleanup(process):
    # As a Linux subreaper, this checker also adopts launcher children that call setsid.
    for sig in (signal.SIGTERM, signal.SIGKILL):
        process.poll()
        children = list(descendants(os.getpid()))
        if children:
            for pid in children:
                try:
                    os.kill(pid, sig)
                except ProcessLookupError:
                    pass
            if sig == signal.SIGTERM:
                time.sleep(0.25)
    process.wait(timeout=3)
    end = time.monotonic() + 1
    while time.monotonic() < end:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            break
        if not pid:
            time.sleep(0.05)


@contextmanager
def server(args, path):
    if args.url:
        yield
        return
    if listening(args.port):
        if args.start:
            raise ValueError(f"port {args.port} is already serving; stop your preview before testing the launcher")
        raise ValueError(f"port {args.port} is already serving; use --url http://localhost:{args.port}{path} "
                         "to inspect your existing preview, or stop it before using --root")
    if args.start and not args.start.is_file():
        raise ValueError(f"launcher does not exist: {args.start}")
    if args.root and not args.root.is_dir():
        raise ValueError(f"preview root does not exist: {args.root}")
    if ctypes.CDLL(None, use_errno=True).prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0):
        raise OSError(ctypes.get_errno(), "could not enable launcher process cleanup")
    if args.start:
        command = ["bash", str(args.start.resolve())]
    else:
        command = ["python3", "-m", "http.server", str(args.port), "--bind", "127.0.0.1",
                   "--directory", str(args.root.resolve())]
    log = args.out / "server.log"
    with log.open("w") as output:
        process = subprocess.Popen(command, cwd="/tmp", stdin=subprocess.DEVNULL,
                                   stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            deadline = time.monotonic() + args.timeout
            while time.monotonic() < deadline:
                if process.poll() not in (None, 0):
                    raise ValueError(f"launcher exited {process.returncode}; see {log}")
                if ready(args.port, path):
                    break
                time.sleep(0.15)
            else:
                raise ValueError(f"no ready HTTP response at localhost:{args.port}{path}; see {log}")
            yield
            if process.poll() not in (None, 0):
                raise ValueError(f"server exited {process.returncode}; see {log}")
            if not ready(args.port, path):
                raise ValueError(f"server stopped during verification; see {log}")
        finally:
            cleanup(process)


def reveal_targets(page, reveals, timeout):
    for trigger, target in reveals:
        element = page.locator(target)
        expect(element).to_be_hidden(timeout=timeout * 1000)
        page.locator(trigger).click()
        expect(element).to_be_visible(timeout=timeout * 1000)


def capture(browser, args, url, name, width, height, exercise):
    reveals = args.reveals[name]
    context = browser.new_context(viewport={"width": width, "height": height},
                                  device_scale_factor=1, service_workers="block")
    page = context.new_page()
    page.set_default_timeout(args.timeout * 1000)
    events = []
    counts = {}

    def record(kind, detail):
        counts[kind] = counts.get(kind, 0) + 1
        if counts[kind] <= 8:
            events.append({"kind": kind, "detail": str(detail)[:360]})

    def offline(route):
        target = urlsplit(route.request.url)
        if target.scheme in {"http", "https"} and (target.hostname not in LOOPBACK or
             (target.port or (443 if target.scheme == "https" else 80)) != origin_port):
            record("external_blocked", route.request.url)
            route.abort()
        else:
            route.continue_()

    origin = urlsplit(url)
    origin_port = origin.port or (443 if origin.scheme == "https" else 80)
    context.route("**/*", offline)
    page.on("pageerror", lambda error: record("page_error", error))
    page.on("console", lambda msg: record("console_error", msg.text) if msg.type == "error" else None)
    page.on("response", lambda res: record("http_error", f"{res.status} {res.url}") if res.status >= 400 else None)
    page.on("requestfailed", lambda req: record("request_failed", f"{req.failure} {req.url}"))
    output = {"viewport": [width, height], "events": events, "counts": counts}
    try:
        response = page.goto(url, wait_until="domcontentloaded")
        output["status"] = response.status if response else None
        if args.wait_for:
            page.locator(args.wait_for).wait_for(state="visible")
        if args.capture_revealed and reveals:
            try:
                reveal_targets(page, reveals, args.timeout)
                output["interaction"] = "passed"
                output["captured_state"] = "revealed"
            except (AssertionError, BrowserError) as exc:
                record("interaction_error", f"{type(exc).__name__}: {exc}")
                output["interaction"] = "failed"
                return output
        page.evaluate(SETTLE, min(3000, args.timeout * 1000))
        output.update(page.evaluate(METRICS, args.selector))
        if not args.no_screenshots:
            screenshot = args.out / f"{name}.png"
            page.screenshot(path=screenshot, full_page=True, animations="disabled", caret="hide")
            output["screenshot"] = str(screenshot)
        output["page_checked"] = True
        output["initial_diagnostics"] = dict(counts)
        if (reveals and not args.capture_revealed) or exercise:
            try:
                if not args.capture_revealed:
                    reveal_targets(page, reveals, args.timeout)
                if exercise:
                    exercise(page, name)
                output["interaction"] = "passed"
            except Exception as exc:
                record("interaction_error", f"{type(exc).__name__}: {exc}")
                output["interaction"] = "failed"
    except BrowserError as exc:
        record("browser_error", str(exc))
    finally:
        context.close()
    return output


@contextmanager
def chromium(args):
    parent = args.scratch or Path(os.environ.get("TMPDIR") or args.out)
    parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".chromium-", dir=parent.resolve()) as scratch:
        previous = os.environ.get("TMPDIR")
        os.environ["TMPDIR"] = scratch
        try:
            with sync_playwright() as playwright:
                options = {"timeout": args.timeout * 1000}
                if args.chromium:
                    options["executable_path"] = args.chromium
                browser = playwright.chromium.launch(**options)
                try:
                    yield browser
                finally:
                    browser.close()
        finally:
            if previous is None:
                os.environ.pop("TMPDIR", None)
            else:
                os.environ["TMPDIR"] = previous


def is_page(view):
    status = view.get("status")
    return (view.get("page_checked") and isinstance(status, int) and 200 <= status < 300
            and not view.get("title", "").startswith("Directory listing for "))


def clean_preview(view):
    return (is_page(view) and view["visible_text_length"] and not view["horizontal_overflow_px"]
            and not view["broken_images"]["count"] and not view["initial_diagnostics"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--root", type=Path, help="temporary static server for this directory")
    mode.add_argument("--start", type=Path, help="run a delivered Bash launcher on a free port")
    mode.add_argument("--url", help="inspect an already running loopback HTTP(S) server")
    parser.add_argument("--port", type=int, default=3000, help="preview or launcher port")
    parser.add_argument("--path", default="/", help="page path for preview or launcher")
    parser.add_argument("--view", choices=VIEWS, action="append", help="repeat to select viewports")
    parser.add_argument("--out", type=Path, required=True, help="screenshot and report directory")
    parser.add_argument("--reference", type=Path, help="directory with desktop.jpg, tablet.jpg and mobile.jpg")
    parser.add_argument("--no-screenshots", action="store_true", help="check DOM and interactions without PNGs")
    parser.add_argument("--wait-for", metavar="SELECTOR", help="wait for a visible CSS selector before inspection")
    parser.add_argument("--selector", action="append", default=[], help="CSS selector to measure")
    parser.add_argument("--reveal", nargs=2, action="append", default=[], metavar=("TRIGGER", "TARGET"),
                        help="click a CSS selector and assert that its hidden target becomes visible")
    parser.add_argument("--reveal-in", nargs=3, action="append", default=[],
                        metavar=("VIEW", "TRIGGER", "TARGET"), help="run a reveal in one selected view only")
    parser.add_argument("--capture-revealed", action="store_true",
                        help="perform --reveal before DOM inspection and screenshot")
    parser.add_argument("--actions", type=Path, help="task-local Python file defining exercise(page, view)")
    parser.add_argument("--timeout", type=int, default=12, help="startup and browser step timeout in seconds")
    parser.add_argument("--strict", action="store_true", help="exit 1 on layout, asset or browser problems")
    parser.add_argument("--chromium", help="optional Chromium executable path")
    parser.add_argument("--scratch", type=Path, help="parent for temporary Chromium files (default: TMPDIR or --out)")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or not 1 <= args.timeout <= 120:
        parser.error("port must be 1–65535 and timeout must be 1–120 seconds")
    if not args.path.startswith("/") or args.path.startswith("//"):
        parser.error("--path must be an absolute URL path such as /index.html")
    if args.no_screenshots and args.reference:
        parser.error("--reference requires screenshots")
    views = dict.fromkeys(args.view or VIEWS)
    if args.capture_revealed and not (args.reveal or args.reveal_in):
        parser.error("--capture-revealed requires --reveal or --reveal-in")
    args.reveals = {name: list(args.reveal) for name in views}
    for name, trigger, target in args.reveal_in:
        if name not in views:
            parser.error(f"--reveal-in view must be selected: {name}")
        args.reveals[name].append((trigger, target))
    url = args.url or f"http://localhost:{args.port}{args.path}"
    origin = urlsplit(url)
    if origin.hostname not in LOOPBACK or origin.scheme not in {"http", "https"}:
        parser.error("expected a loopback HTTP or HTTPS URL")
    if args.reference:
        for name in views:
            if not (args.reference / f"{name}.jpg").is_file():
                parser.error(f"reference missing: {args.reference / (name + '.jpg')}")
    args.out.mkdir(parents=True, exist_ok=True)
    report = {"url": url, "mode": "launcher" if args.start else "preview" if args.root else "url",
              "views": {}}
    failed = False
    try:
        for name in views:
            (args.out / f"{name}.png").unlink(missing_ok=True)
            (args.out / f"{name}-compare.png").unlink(missing_ok=True)
        exercise = runpy.run_path(str(args.actions)).get("exercise") if args.actions else None
        if args.actions and not callable(exercise):
            raise ValueError("--actions must define exercise(page, view)")
        with server(args, args.path), chromium(args) as browser:
            for name in views:
                report["views"][name] = capture(browser, args, url, name, *VIEWS[name], exercise)
    except (BrowserError, OSError, ValueError) as exc:
        report["error"] = str(exc)
        failed = True
    if failed:
        print(report["error"])
    checked_all = not failed and len(report["views"]) == len(views)
    verified = bool(args.start and checked_all and all(map(is_page, report["views"].values())))
    if args.start:
        report["launcher"] = str(args.start.resolve())
        report["launcher_verified"] = verified
    if args.reference and any("screenshot" in view for view in report["views"].values()):
        visual = Path(__file__).resolve().parents[2] / "visual-inspection" / "scripts" / "visual.py"
        compare = runpy.run_path(str(visual))["comparison_board"]
        for name, view in report["views"].items():
            if "screenshot" in view:
                try:
                    view["comparison"] = compare(args.reference / f"{name}.jpg", view["screenshot"],
                                                 args.out / f"{name}-compare.png")
                except (OSError, ValueError) as exc:
                    view["comparison_error"] = str(exc)
                    failed = True
                    print(f"{name} comparison: {exc}")
    for name, view in report["views"].items():
        status = view.get("status")
        issues = dict(view["counts"])
        for key, value in (
            ("page_status", status if not isinstance(status, int) or not 200 <= status < 300 else 0),
            ("horizontal_overflow_px", view.get("horizontal_overflow_px", 0)),
            ("broken_images", view.get("broken_images", {}).get("count", 0)),
            ("empty_text", int(not view.get("visible_text_length"))),
            ("directory_listing", int(view.get("title", "").startswith("Directory listing for "))),
        ):
            if value or key == "page_status" and status is None:
                issues[key] = value
        label = view.get("screenshot") or ("DOM checked" if view.get("page_checked") else "capture failed")
        print(f"{name}: {label} {json.dumps(issues)}")
        if "comparison" in view:
            comparison = view["comparison"]
            delta = comparison["render"][1] - comparison["reference"][1]
            print(f"  {comparison['output']} (height {delta:+} px)")
        if view.get("overflow_candidates"):
            candidates = view["overflow_candidates"][:3]
            bounds = ", ".join(f"{item['element']} (right {item['x'] + item['width']:.0f}px)"
                               for item in candidates)
            print(f"  overflow candidates: {bounds}")
        broken = view.get("broken_images", {}).get("sources", [])
        if broken:
            print(f"  broken image sources: {', '.join(broken[:3])}")
        for event in view["events"]:
            if event["kind"] in {"browser_error", "interaction_error"}:
                print(f"  {event['kind']}: {event['detail'].splitlines()[0]}")
                break
        failed |= not is_page(view) or "interaction_error" in issues or (args.strict and bool(issues))
    if not args.start:
        report["responsive_preview_ready"] = (checked_all and not failed and not args.no_screenshots and set(views) == set(VIEWS)
                                             and all(map(clean_preview, report["views"].values())))
    (args.out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    if verified:
        print(f"Launcher verified: {report['launcher']}")
    if report.get("responsive_preview_ready"):
        print("Responsive preview ready: desktop, tablet, mobile")
    print(f"Report: {args.out / 'report.json'}")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
