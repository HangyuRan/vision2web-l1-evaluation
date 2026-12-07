"""Generate a relocatable launcher for an already-built static site."""
import argparse
from pathlib import Path

APT_BOOTSTRAP = '''if ! command -v python3 >/dev/null 2>&1; then
    if [[ "$EUID" -ne 0 ]] || ! command -v apt-get >/dev/null 2>&1; then
        echo "Install Python 3 or launch as root in a container with apt-get." >&2
        exit 1
    fi
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3
fi
'''

LAUNCHER = r'''#!/usr/bin/env bash
set -eu
{bootstrap}exec python3 - "$0" "$@" <<'PYTHON'
from functools import partial
from hashlib import blake2s
from http.server import HTTPServer, SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

launch_file = Path(sys.argv[1]).resolve()
root = (launch_file.parent / {root}).resolve()
host = {host}
port = {port}
url = f"http://127.0.0.1:{{port}}/"
site_id = blake2s(str(root).encode(), digest_size=12).hexdigest()

class StaticHandler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("X-Static-Site", site_id)
        super().end_headers()

class StaticServer(ThreadingHTTPServer):
    block_on_close = False

    def process_request(self, request, client_address):
        try:
            super().process_request(request, client_address)
        except RuntimeError as exc:
            if str(exc) != "can't start new thread":
                raise
            # Serve this request synchronously when the container has no spare threads.
            request.settimeout(2)
            HTTPServer.process_request(self, request, client_address)

def ready():
    try:
        with urlopen(Request(url, method="HEAD"), timeout=0.4) as response:
            return response.status == 200 and response.headers.get("X-Static-Site") == site_id
    except (URLError, TimeoutError, OSError):
        return False

if not (root / "index.html").is_file():
    sys.exit(f"Static entry point is missing: {{root / 'index.html'}}")

if sys.argv[2:] == ["--serve"]:
    handler = partial(StaticHandler, directory=str(root))
    with StaticServer((host, port), handler) as server:
        server.serve_forever()
    sys.exit(0)

if sys.argv[2:]:
    sys.exit("Usage: bash start.sh")

if ready():
    print(f"Site already serving at {{url}}")
    sys.exit(0)

with tempfile.NamedTemporaryFile(prefix="static-site-", suffix=".log", delete=False) as log:
    server = subprocess.Popen(["bash", str(launch_file), "--serve"], stdin=subprocess.DEVNULL,
                              stdout=log, stderr=log, start_new_session=True)
    deadline = time.monotonic() + {startup_timeout}
    while time.monotonic() < deadline:
        if ready():
            print(f"Site serving at {{url}} (pid {{server.pid}}, log {{log.name}})")
            sys.exit(0)
        if server.poll() is not None:
            sys.exit(f"Could not serve {{url}}. See {{log.name}}")
        time.sleep(0.1)
    server.terminate()
    sys.exit(f"Site readiness timed out at {{url}}. See {{log.name}}")
PYTHON
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path, help="Directory in which to write start.sh")
    parser.add_argument("--root", type=Path, default=Path("."), help="Static root relative to --project")
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--bind", choices=("127.0.0.1", "0.0.0.0"), default="127.0.0.1")
    parser.add_argument("--startup-timeout", type=float, default=5)
    parser.add_argument("--bootstrap-python", choices=("apt",),
                        help="Install Python 3 if missing on a root apt-based target")
    args = parser.parse_args()
    try:
        if not (0 < args.port <= 65535) or not (0 < args.startup_timeout < float("inf")):
            raise ValueError("Supply a valid port and a positive finite startup timeout")
        project = args.project.resolve()
        root = (project / args.root).resolve().relative_to(project)
        if not (project / root / "index.html").is_file():
            raise ValueError(f"No index.html under {project / root}")
        target = project / "start.sh"
        with target.open("x") as handle:
            handle.write(LAUNCHER.format(bootstrap=APT_BOOTSTRAP if args.bootstrap_python == "apt" else "",
                                         root=repr(str(root)), host=repr(args.bind),
                                         port=args.port, startup_timeout=args.startup_timeout))
        target.chmod(0o755)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(target)


if __name__ == "__main__":
    main()
