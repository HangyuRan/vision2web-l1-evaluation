#!/usr/bin/env bash
# CPU preparation; no GPU allocation, model inference or scoring is started here.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if (($# != 2)); then echo "Usage: $0 /absolute/path/site.env benchmark|vllm|data|model|image|all" >&2; exit 2; fi
site="$1"; stage="$2"
source "$HERE/_env.sh" "$site"
bootstrap="${V2W_BOOTSTRAP_PYTHON:-python3.11}"

make_venv() {
  local python_bin="$1"
  if [[ ! -x "$python_bin" ]]; then
    [[ "$python_bin" == /*/bin/python || "$python_bin" == /*/bin/python3 ]] || { echo 'Environment Python must be /absolute/venv/bin/python' >&2; return 2; }
    "$bootstrap" -c 'import sys; assert sys.version_info >= (3,11), "Python 3.11+ required"'
    "$bootstrap" -m venv "$(dirname "$(dirname "$python_bin")")"
  fi
  "$python_bin" -c 'import sys; assert sys.version_info >= (3, 11), "Python 3.11+ required"; assert sys.prefix != sys.base_prefix, "Use a dedicated venv, not the system Python"'
}

prepare_benchmark() {
  make_venv "$V2W_PYTHON"
  "$V2W_PYTHON" -m pip install -r "$HERE/requirements-benchmark.txt"
  "$V2W_PYTHON" -m pip install --no-deps -e "$V2W_ROOT"
  "$V2W_PYTHON" -m pip check
  # Never print or overwrite an existing local authentication secret.
  "$V2W_PYTHON" - <<'PY'
import os, pathlib, secrets
p=pathlib.Path(os.environ['V2W_API_KEY_FILE']).expanduser()
p.parent.mkdir(parents=True, exist_ok=True)
try:
    fd=os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
except FileExistsError:
    if not p.read_text().strip(): raise RuntimeError('Existing local API key is empty')
else:
    with os.fdopen(fd, 'w') as f: f.write(secrets.token_hex(32)+'\n')
PY
  "$V2W_PYTHON" -m pip freeze > "$(dirname "$(dirname "$V2W_PYTHON")")/installed-freeze.txt"
}

prepare_vllm() {
  make_venv "$V2W_VLLM_PYTHON"
  "$V2W_VLLM_PYTHON" -m pip install 'uv==0.13.7'
  local uv
  uv="$(dirname "$V2W_VLLM_PYTHON")/uv"
  # vLLM requires torchaudio 2.11, whose matching historical CPU wheel
  # is published separately from the CUDA 13.2 Torch/vision/codec wheels.
  "$uv" pip install --python "$V2W_VLLM_PYTHON" --no-deps \
    --index-url https://download.pytorch.org/whl/cpu 'torchaudio==2.11.0+cpu'
  "$uv" pip install --python "$V2W_VLLM_PYTHON" \
    --torch-backend "${V2W_TORCH_BACKEND:-cu132}" -r "$HERE/requirements-vllm.txt"
  # Preload the same kernel bundle used by the original run; GPU jobs need not
  # contact FlashInfer's download service during startup.
  "$uv" pip install --python "$V2W_VLLM_PYTHON" \
    --no-deps --index-url https://flashinfer.ai/whl 'flashinfer-cubin==0.7.2.post1'
  "$V2W_VLLM_PYTHON" - <<'PY'
import pathlib, sysconfig
p=pathlib.Path(sysconfig.get_path('purelib'))/'nvidia/cu13'
if p.is_dir():
    for dest, target in [(p/'lib64', 'lib'), (p/'lib/libcudart.so', 'libcudart.so.13')]:
        if not dest.exists() and (dest.parent/target).exists(): dest.symlink_to(target)
import torch, vllm
if torch.version.cuda is None:
    raise RuntimeError("Serving environment must have CUDA-enabled PyTorch")
print('Installed vLLM', vllm.__version__, 'Torch', torch.__version__, 'CUDA', torch.version.cuda)
print('GPU validation runs on the target compute node.')
PY
  "$V2W_VLLM_PYTHON" -m pip check
  "$V2W_VLLM_PYTHON" -m pip freeze > "$(dirname "$(dirname "$V2W_VLLM_PYTHON")")/installed-freeze.txt"
}

prepare_image() {
  [[ -n "${V2W_CONTAINER_BIN:-}" && -x "$V2W_CONTAINER_BIN" ]] || { echo 'Load/install Docker or rootless Podman first, then set V2W_CONTAINER_BIN' >&2; return 2; }
  local context archive cid
  context="$(mktemp -d)"
  # Send only the Dockerfile as build context, never site.env or credentials.
  cp "$HERE/Dockerfile" "$context/Dockerfile"
  if ! "$HERE/bin/docker" build -t "$V2W_SANDBOX_IMAGE" "$context"; then rm -rf "$context"; return 1; fi
  rm -rf "$context"
  cid="$("$HERE/bin/docker" create --name "v2w-setup-$(id -u)-$$" --rm "$V2W_SANDBOX_IMAGE" bash -ec '
    claude --version
    test -s /root/.claude/skills/playwright-cli/SKILL.md
    test -s /root/.agents/skills/playwright-cli/SKILL.md
    python -c "import numpy, PIL; print(PIL.__version__, numpy.__version__)"
    playwright-cli open about:blank
    playwright-cli resize 375 812
    playwright-cli screenshot --filename=/tmp/browser-check.png
    playwright-cli close
    test -s /tmp/browser-check.png')"
  if ! "$HERE/bin/docker" start --attach "$cid"; then
    "$HERE/bin/docker" rm -f "$cid" >/dev/null 2>&1 || true
    return 1
  fi
  archive="${V2W_IMAGE_ARCHIVE:-${V2W_SANDBOX_ARCHIVE:-}}"
  if [[ -n "$archive" ]]; then
    mkdir -p "$(dirname "$archive")"
    local partial
    partial="$(mktemp "$archive.XXXXXX")"
    if ! "$HERE/bin/docker" save -o "$partial" "$V2W_SANDBOX_IMAGE"; then
      rm -f "$partial"
      return 1
    fi
    mv "$partial" "$archive"
    "$HERE/bin/docker" image inspect "$V2W_SANDBOX_IMAGE" > "$archive.inspect.json"
    echo "Saved sandbox archive: $archive (only usable on the same CPU architecture)"
  fi
}

case "$stage" in
  benchmark) prepare_benchmark;;
  vllm) prepare_vllm;;
  data|model) "$V2W_PYTHON" "$HERE/download.py" "$stage";;
  image) prepare_image;;
  all)
    prepare_benchmark
    prepare_vllm
    "$V2W_PYTHON" "$HERE/download.py" data
    "$V2W_PYTHON" "$HERE/download.py" model
    prepare_image;;
  *) echo "Unknown setup stage: $stage" >&2; exit 2;;
esac
