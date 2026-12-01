#!/usr/bin/env bash
# Sourced by launchers; keeps all paths independent of the caller's directory.
set -euo pipefail
V2W_PORTABLE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
: "${1:?Usage: command /absolute/path/site.env [arguments]}"
if [[ "$1" != /* || ! -f "$1" ]]; then
  echo "The site.env argument must be an existing absolute path" >&2; return 2
fi
export V2W_SITE_ENV="$1"
set -a
source "$V2W_SITE_ENV"
set +a
: "${V2W_ROOT:?Set V2W_ROOT in site.env}"
if [[ "$V2W_ROOT" != /* || ! -d "$V2W_ROOT/vision2web" ]]; then
  echo "V2W_ROOT must be the absolute checkout path" >&2; return 2
fi
export V2W_PYTHON="${V2W_PYTHON:-$V2W_ROOT/.venv/bin/python}"
export V2W_VLLM_PYTHON="${V2W_VLLM_PYTHON:-$V2W_ROOT/.venv-vllm/bin/python}"
export V2W_CONFIG="${V2W_CONFIG:-$V2W_PORTABLE_DIR/config.json}"
export V2W_DATASETS_DIR="${V2W_DATASETS_DIR:-$V2W_ROOT/datasets}"
export V2W_MODEL_DIR="${V2W_MODEL_DIR:-$V2W_ROOT/models/Qwen3.8-27B}"
export V2W_OUTPUT="${V2W_OUTPUT:-$V2W_ROOT/results/actor}"
export V2W_TASK_LIST="${V2W_TASK_LIST:-$V2W_ROOT/tasks.txt}"
export V2W_API_KEY_FILE="${V2W_API_KEY_FILE:-$V2W_ROOT/.cache/local_api_key}"
export V2W_SANDBOX_IMAGE="${V2W_SANDBOX_IMAGE:-localhost/vision2web-l1:cc2.1.221}"
export V2W_CONTAINER_ENGINE="${V2W_CONTAINER_ENGINE:-podman}"
if [[ "$V2W_CONTAINER_ENGINE" != docker && "$V2W_CONTAINER_ENGINE" != podman ]]; then
  echo "Container engine must be docker or podman" >&2; return 2
fi
# Resolve before PATH gains the compatibility shim.
if [[ -z "${V2W_CONTAINER_BIN:-}" ]]; then
  export V2W_CONTAINER_BIN="$(command -v "$V2W_CONTAINER_ENGINE" || true)"
fi
if [[ "$V2W_CONTAINER_BIN" == "$V2W_PORTABLE_DIR/bin/docker" ]]; then
  echo "Set V2W_CONTAINER_BIN to the real engine binary, not the wrapper" >&2; return 2
fi
export V2W_ACTOR_HOST="${V2W_ACTOR_HOST:-$([[ "$V2W_CONTAINER_ENGINE" == docker ]] && echo host.docker.internal || echo 10.0.2.2)}"
export PATH="$V2W_PORTABLE_DIR/bin:$PATH"
export PYTHONPATH="$V2W_ROOT${PYTHONPATH:+:$PYTHONPATH}"
