#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$here/_env.sh" "${1:?Pass an absolute site.env path}"
shift
exec "$V2W_PYTHON" "$here/preflight.py" "$@"
