#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$HERE/_env.sh" "${1:?Pass an absolute site.env path}"
shift
cd "$V2W_ROOT"
exec "$V2W_PYTHON" -u "$HERE/inference.py" --config "$V2W_CONFIG" "$@"
