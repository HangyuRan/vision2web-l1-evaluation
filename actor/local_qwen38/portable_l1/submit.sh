#!/usr/bin/env bash
# Generates Slurm arguments with absolute paths; works from any working directory.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$HERE/_env.sh" "${1:?Pass an absolute site.env path}"
shift
dry=0
wait_for_job=0
for option in "$@"; do
  case "$option" in
    --dry-run) dry=1 ;;
    --wait) wait_for_job=1 ;;
    *) echo "Usage: submit.sh /absolute/site.env [--wait] [--dry-run]" >&2; exit 2 ;;
  esac
done
mapfile -t resource < <("$V2W_PYTHON" - "$HERE" "$V2W_CONFIG" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
from common import load_settings
c = load_settings(sys.argv[2])['config']
print(c['gpu_count'])
seconds = c['wall_seconds']
print(f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}")
print(c['shutdown_reserve_seconds'])
PY
)
if [[ "${#resource[@]}" != 3 ]]; then echo "Invalid configuration" >&2; exit 2; fi
cmd=(sbatch --parsable --job-name=vision2web-l1 --nodes=1 --ntasks=1
  "--signal=B:USR1@${resource[2]}" "--gres=gpu:${resource[0]}" "--time=${resource[1]}"
  "--cpus-per-task=${V2W_SLURM_CPUS:-32}" "--mem=${V2W_SLURM_MEM:-128G}"
  "--chdir=$V2W_ROOT" "--output=$V2W_OUTPUT/logs/inference-%j.log"
  "--error=$V2W_OUTPUT/logs/inference-%j.err")
[[ -z "${V2W_SLURM_PARTITION:-}" ]] || cmd+=("--partition=$V2W_SLURM_PARTITION")
[[ -z "${V2W_SLURM_ACCOUNT:-}" ]] || cmd+=("--account=$V2W_SLURM_ACCOUNT")
[[ -z "${V2W_SLURM_QOS:-}" ]] || cmd+=("--qos=$V2W_SLURM_QOS")
if ((wait_for_job)); then cmd+=(--wait); fi
cmd+=("$HERE/batch.sh" "$V2W_SITE_ENV" "$HERE" "$V2W_OUTPUT")
if ((dry)); then printf '%q ' "${cmd[@]}"; printf '\n'; exit 0; fi
control="$V2W_OUTPUT/_control"
mkdir -p "$V2W_OUTPUT/logs" "$control"
{
  printf '%q ' "${cmd[@]}"
  printf '\n'
} > "$control/submission.sh"
# sbatch --wait writes the parsable ID on submission and exits with the batch's
# status on completion. Flush the first line even when the caller is redirected.
stdbuf -oL "${cmd[@]}" | while IFS= read -r line; do
  printf '%s\n' "$line"
  if [[ "$line" =~ ^([0-9]+)(\;[^[:space:]]+)?$ ]]; then
    job_id="${BASH_REMATCH[1]}"
    mkdir -p "$control/submissions"
    cp "$control/submission.sh" "$control/submissions/$job_id.sh"
    printf '%s\n' "$job_id" > "$control/slurm-job-id.tmp"
    mv "$control/slurm-job-id.tmp" "$control/slurm-job-id"
  fi
done
