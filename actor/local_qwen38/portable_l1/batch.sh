#!/usr/bin/env bash
# Slurm copies this script to a spool. The submission passes the checkout paths.
set -euo pipefail
site="${1:?Missing site.env path}"
here="${2:?Missing portable_l1 directory}"
output="${3:?Missing output directory}"
receipt="$output/_control/submissions/${SLURM_JOB_ID:?Missing Slurm job ID}.exit"
mkdir -p "$(dirname "$receipt")"
save_exit_code() {
  local status=$?
  case "$status" in 0|75) ;; *) status=2 ;; esac
  printf '%s\n' "$status" > "$receipt.tmp"
  mv "$receipt.tmp" "$receipt"
  exit "$status"
}
trap save_exit_code EXIT

supervisor=''
pending_signal=''
signal_count=0
forward_signal() {
  signal_count=$((signal_count + 1))
  pending_signal="$1"
  if [[ -n "$supervisor" ]]; then kill -s "$1" "$supervisor" 2>/dev/null || true; fi
}
trap 'forward_signal USR1' USR1
trap 'forward_signal TERM' TERM
trap 'forward_signal INT' INT
trap 'forward_signal HUP' HUP

export V2W_ALLOCATION_STARTED_AT="$(date +%s)"
source "$here/_env.sh" "$site"
job_tmp="${V2W_JOB_PODMAN_DIR:-${SLURM_TMPDIR:-/tmp}/v2w-${UID}-$SLURM_JOB_ID}"
export V2W_PODMAN_ROOT="$job_tmp/storage" V2W_PODMAN_RUNROOT="$job_tmp/run"
cd "$V2W_ROOT"
"$V2W_PYTHON" -u "$here/inference.py" --config "$V2W_CONFIG" &
supervisor=$!
if [[ -n "$pending_signal" ]]; then forward_signal "$pending_signal"; fi
while :; do
  before=$signal_count
  if wait "$supervisor"; then exit 0; else status=$?; fi
  if ((status > 128 && signal_count != before)); then continue; fi
  exit "$status"
done
