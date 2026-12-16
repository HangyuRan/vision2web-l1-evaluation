#!/usr/bin/env python3
"""Capture the site at desktop/tablet/mobile and report health metrics.

Self-contained: it starts its own static server from the site root on a free
port (so it never fights the delivery server on :3000), screenshots each
viewport full-page with Playwright/Chromium, and writes a JSON report plus the
PNGs. Robust against missing/broken browser installs.

Usage:
  python3 capture_site.py --root /workspace --out /tmp/shots
  python3 capture_site.py --root /workspace --url http://localhost:3000 --out /tmp/shots
"""
import argparse
import glob
import json
import os
import shutil
import socket
import subprocess
import sys
import time


def free_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def find_chromium():
    """Return a usable Chromium executable, or None (let Playwright decide)."""
    env_dir = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    candidates = []
    roots = []
    if env_dir:
        roots.append(env_dir)
    home = os.path.expanduser("~")
    for base in roots + [home, "/root"]:
        cache = os.path.join(base, ".cache", "ms-playwright")
        if os.path.isdir(cache):
            for pat in (
                "chromium_headless_shell-*/chrome-headless-shell-linux-*/chrome-headless-shell",
                "chromium-*/chrome-linux-*/chrome",
                "chromium-*/chrome-linux/chrome",
            ):
                candidates.extend(sorted(glob.glob(os.path.join(cache, pat)), reverse=True))
    candidates += [
        p for p in (
            shutil.which("chromium"),
            shutil.which("chromium-browser"),
            shutil.which("google-chrome"),
            shutil.which("chrome"),
        )
        if p
    ]
    for c in candidates:
        if c and os.path.exists(c) and os.access(c, os.X_OK):
            return c
    return None


def wait_http(url, timeout=30):
    import urllib.request
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.3)
    return False


def capture(root, url, out, viewports):
    os.makedirs(out, exist_ok=True)
    server = None
    if url is None:
        port = free_port()
        url = "http://127.0.0.1:%d" % port
        server = subprocess.Popen(
            [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"],
            cwd=root,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if not wait_http(url + "/", timeout=20):
            print("ERROR: local static server did not become ready at %s" % url, file=sys.stderr)
            sys.exit(2)

    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        print("ERROR: playwright import failed: %s" % e, file=sys.stderr)
        if server:
            server.kill()
        sys.exit(3)

    chromium = find_chromium()
    report = {"url": url, "root": root, "viewports": {}, "errors": []}
    with sync_playwright() as pw:
        launch_kwargs = {}
        if chromium:
            launch_kwargs["executable_path"] = chromium
        try:
            browser = pw.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"], **launch_kwargs)
        except Exception:
            # Fallback: let Playwright use its bundled browser / default path.
            browser = pw.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])

        for name, (w, h) in viewports.items():
            vp = {"width": w, "height": h}
            page = browser.new_page(viewport=vp)
            console_errors = []
            failed_requests = []
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("requestfailed", lambda r: failed_requests.append(r.url))

            shot = os.path.join(out, "%s.png" % name)
            try:
                page.goto(url + "/", wait_until="networkidle", timeout=30000)
            except Exception:
                page.goto(url + "/", wait_until="load", timeout=30000)
            page.wait_for_timeout(400)
            try:
                page.screenshot(path=shot, full_page=True)
            except Exception as e:
                report["errors"].append("%s screenshot failed: %s" % (name, e))

            metrics = {}
            try:
                metrics = page.evaluate(
                    """() => {
                        const de = document.documentElement;
                        const body = document.body;
                        const maxRight = Math.max(
                            de.scrollWidth, body ? body.scrollWidth : 0
                        );
                        const imgs = Array.from(document.images).map(im => ({
                            src: (im.currentSrc || im.src || '').split('/').pop(),
                            ok: im.complete && im.naturalWidth > 0
                        }));
                        return {
                            scrollWidth: maxRight,
                            clientWidth: de.clientWidth,
                            scrollHeight: de.scrollHeight,
                            viewportWidth: window.innerWidth,
                            brokenImages: imgs.filter(i => !i.ok).map(i => i.src),
                            totalImages: imgs.length
                        };
                    }"""
                )
                metrics["horizontal_overflow_px"] = max(0, metrics["scrollWidth"] - metrics["viewportWidth"])
            except Exception as e:
                metrics = {"error": str(e)}
            metrics["console_errors"] = console_errors[:20]
            metrics["failed_requests"] = [u for u in failed_requests if "favicon" not in u][:20]
            metrics["screenshot"] = shot
            report["viewports"][name] = metrics

            page.close()
        browser.close()
    if server:
        server.terminate()
        try:
            server.wait(timeout=5)
        except Exception:
            server.kill()

    # Record page heights (PNG pixel height) for reference.
    try:
        from PIL import Image
        for name in report["viewports"]:
            p = os.path.join(out, "%s.png" % name)
            if os.path.exists(p):
                with Image.open(p) as im:
                    report["viewports"][name]["rendered_h"] = im.size[1]
                    report["viewports"][name]["rendered_w"] = im.size[0]
    except Exception:
        pass

    rp = os.path.join(out, "report.json")
    with open(rp, "w") as f:
        json.dump(report, f, indent=2)
    # Lightweight shared state (for hooks / context compaction), /tmp only.
    try:
        state_dir = "/tmp/h0"
        os.makedirs(state_dir, exist_ok=True)
        slim = {"out": out, "viewports": {}}
        for name, m in report["viewports"].items():
            slim["viewports"][name] = {
                k: m.get(k)
                for k in ("rendered_h", "rendered_w", "horizontal_overflow_px", "brokenImages", "console_errors", "failed_requests")
                if k in m
            }
        with open(os.path.join(state_dir, "last_capture.json"), "w") as f:
            json.dump(slim, f)
    except Exception:
        pass
    print(json.dumps(report, indent=2))
    print("REPORT: %s" % rp, file=sys.stderr)
    return report


def main():
    ap = argparse.ArgumentParser(description="Capture a site at 3 viewports and report health.")
    ap.add_argument("--root", default="/workspace", help="site root to serve (used when --url is not given)")
    ap.add_argument("--url", default=None, help="use an already-running server URL instead of starting one")
    ap.add_argument("--out", default="/tmp/shots", help="output directory for PNGs and report.json")
    args = ap.parse_args()
    viewports = {
        "desktop": (1920, 1080),
        "tablet": (1024, 768),
        "mobile": (375, 812),
    }
    if not (args.url or os.path.isdir(args.root)):
        print("ERROR: --root %s is not a directory and no --url given" % args.root, file=sys.stderr)
        sys.exit(2)
    capture(args.root, args.url, args.out, viewports)


if __name__ == "__main__":
    main()
