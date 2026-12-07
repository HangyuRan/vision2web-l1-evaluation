# Vision2Web Level 1 evaluation

Run Qwen3.8-27B through Claude Code on the same 100 official webpage tasks under four conditions. `no-h` uses the Actor image and its native skills. `h0`, `h1` and `h2` use the formal-v1 harness snapshots from rounds 2, 3 and 4, respectively. Each condition has its own task workspaces, trajectories, scheduler state and evaluation results.

## 1. Configure the site

Use a Linux host with Bash, **Python 3.11** (including `venv` and the `python3.11` command), Slurm client tools, and Docker or rootless Podman. The serving environment targets Linux x86-64 or aarch64 with glibc 2.31 or newer, BF16-capable NVIDIA GPUs and a driver compatible with the CUDA 13.2 PyTorch wheels. Weights alone occupy about 55.6 GB per one-GPU replica. Allow additional GPU memory for the configured 262,144-token context and concurrent requests. Slurm must expose the assigned CUDA devices. [NVIDIA CUDA compatibility](https://docs.nvidia.com/deploy/cuda-compatibility/)

Make the checkout, external storage, Python environments and image archive available at the **same absolute paths** on submission, compute and evaluation hosts. Build the image for the CPU architecture of the execution hosts. Podman needs working user namespaces, subordinate IDs and rootless networking. Docker needs an accessible daemon and Linux host-gateway networking. The visual evaluator runs on a CPU host with the container runtime and access to the judge endpoint.

```bash
cd vision2web-l1-evaluation
cp configs/site.example.json configs/site.local.json
${EDITOR:-vi} configs/site.local.json
```

Set `storage_root` to a shared directory outside the checkout. Relative values for `storage_root` resolve from the site file's parent. Entries under `paths` resolve from `storage_root`. Choose the container engine, image tag, Slurm partition, account, QoS, CPU count and RAM. Leave `container.binary` empty for automatic discovery or supply the absolute engine binary. `container.actor_host` is the address the Actor container uses to reach its compute node's vLLM server. The defaults are `10.0.2.2` for Podman and `host.docker.internal` for Docker. With a node-local Podman store, use a shared image archive and export the same site-specific `V2W_PODMAN_ROOT` and `V2W_PODMAN_RUNROOT` settings wherever the engine runs.

The shared [Actor configuration](actor/local_qwen38/portable_l1/config.json) controls GPU count, tensor parallelism, slots per replica, Slurm wall time, time reserve, model and inference parameters. Defaults are **4 GPUs, TP 1, 3 Actors per replica, 12 concurrent tasks, 5 hours per allocation and 7,200 seconds of Actor time per task**. Set resource changes before starting the first condition and use that configuration for all four. The 100-task dispatch list is ordered. Completion order depends on runtime. The first submission freezes the comparison settings under `<runs>/_protocol/`. Use a fresh `paths.runs` for a changed comparison. Pass `--site /absolute/path/site.json` immediately after `./l1` to select a different site.

## 2. Install and download

```bash
./l1 setup all
```

Setup creates separate benchmark and serving venvs, records installed packages, downloads the resources, builds the Actor image, smoke-tests the native browser skill, and saves the image archive. The benchmark setup generates a private, local vLLM authentication token at `paths.local_key`. To split preparation across compatible machines, use these stages in order:

```bash
./l1 setup benchmark
./l1 setup vllm
./l1 setup data
./l1 setup model
./l1 setup image
```

The download targets are pinned. `setup data` fetches only the webpage-level archive (about 431 MB compressed) into the external dataset location. It checks all 100 task IDs, workflow files and three reference images per task. The model consists of 18 BF16 weight shards. Allow space for extracted resources, model/cache, image archive and retained trajectories from 400 runs. `HF_TOKEN` can be supplied to the download stage if needed. [Dataset revision](https://huggingface.co/datasets/zai-org/Vision2Web/tree/8f03299d92b9bd852e93852d0c21e8a4848ab661) · [Model revision](https://huggingface.co/Qwen/Qwen3.8-27B/tree/37561816e66b5b9153b1b64c10968c18c1e6f4a0)

The build recipe pins the base image and the Claude Code and Playwright tool versions. System packages also depend on the Debian repository at build time. For a comparison, use one built image and archive across the four conditions. Compute and evaluation hosts load that archive when the configured tag is absent. The reference environment versions are under `actor/local_qwen38/portable_l1/`. Set up outbound package access for dependency preflight, or provide the required packages through your site's pip configuration.

## 3. Check the environment and run inference

```bash
for mode in no-h h0 h1 h2; do
  ./l1 infer "$mode" --dry-run
  ./l1 preflight "$mode" --task abc
done

./l1 infer no-h
./l1 infer h0
./l1 infer h1
./l1 infer h2
```

`--dry-run` shows the resolved configuration without submitting work. `preflight` starts a CPU Actor container on a real task, checks the native skill and mounts, and prepares runtime dependencies with the Actor's default Python. It writes a receipt in the mode's `cpu-preflight/` directory. Supply `--output /path/to/fresh-directory` for another check. During inference, dependency preparation runs in each task container before the Actor clock starts. The runner creates `/workspace/.runtime/task_clock.json` and enforces the corresponding timeout. H modes mount the selected snapshot's `orchestrator.md` as `/workspace/CLAUDE.md` and `capabilities/` as `/workspace/.claude/skills/`, both read-only. H2 also mounts `settings.json` at `/root/.claude/settings.json` and `hooks/` at `/workspace/.claude/hooks/`, both read-only. Its delivery checkpoint reads the same Task Clock used by all four conditions.

The controller follows Slurm jobs in the foreground. Use a persistent login session for unattended operation. The commands above run the four conditions sequentially. Concurrent allocations need separate compute nodes because the shared profile uses the same vLLM port range. It drains an allocation as its deadline approaches and resubmits pending work until the ordered list has a terminal result for every task. Keep enough wall time for server startup, one full task, preparation and the configured drain reserve. To run at most one allocation per invocation, add `--once`.

```bash
./l1 status h1
./l1 infer h1
```

After a disconnect or preemption, repeat the **same** inference command and keep the same paths. The controller uses the recorded job ID, scheduler state, receipts and remaining Actor time. Prior successes, failures and timeouts retain their outcomes. If an infrastructure error stops progress, inspect `progress.json`, the Slurm logs and the affected attempt, correct the cause, and rerun. For a task blocked after the allowed infrastructure retries, create the file `<runs>/<mode>/inference/_control/retry-<task-id>` before retrying. Keep the original state and attempt directories for budget accounting. If a worker died before recording its duration, the scheduler reconciles host timing and Slurm accounting. An unresolved prior interval blocks a fresh attempt until its timing can be recovered.

## 4. Deploy and score

Check dataset coverage and inference readiness without a credential. Set the key for the official visual judge on the **evaluation host** before scoring.

```bash
for mode in no-h h0 h1 h2; do ./l1 evaluate "$mode" --check; done
read -rsp 'Visual judge API key: ' V2W_VISUAL_API_KEY
echo
export V2W_VISUAL_API_KEY
./l1 evaluate no-h
./l1 evaluate h0
./l1 evaluate h1
./l1 evaluate h2
unset V2W_VISUAL_API_KEY
```

The default is `gemini-3-pro-preview` on Google's OpenAI-compatible HTTPS Chat Completions endpoint. Configure a compatible endpoint for the same model under `judge.base_url` if needed. Scoring sends reference and captured images to the configured endpoint and may incur charges. Full scoring requires a complete inference state for that condition. The evaluator copies delivered workspaces, runs the official deployment and captures full-page desktop (1920×1080), tablet (1024×768) and mobile (375×812) screenshots. It uses the official judge prompt and analyzer. Timed-out tasks with a deliverable remain eligible. An absent delivery or failed deployment contributes zero to the fixed 100-task comparison. A missing capture or judge result for a deployed page leaves the final score incomplete. After correcting a judge error, run e.g. `./l1 evaluate h1 --retry-judge-errors` with the evaluation credential set.

## Outputs

All paths below are relative to `paths.runs`.

| Path | Contents |
| --- | --- |
| `_protocol/` | Shared Actor parameters, ordered tasks, official prompts, runtime instruction, judge and environment settings |
| `<mode>/site.env`, `<mode>/h-used/` | Resolved invocation settings and the per-condition H snapshot (H modes) |
| `<mode>/inference/{progress.json,report.json,logs/}` | Allocation progress, terminal task status, per-attempt token usage, elapsed time and job logs |
| `<mode>/inference/_control/` | Submission commands and job IDs, experiment and scheduler state, attempt history |
| `<mode>/inference/_control/attempts/<id>/<attempt>/` | Raw Actor stream, native Claude JSONL under `trace/`, receipts, clock, preflight and temporary artifacts |
| `<mode>/inference/webpage/claude_code/Qwen3.8-27B/<id>/` | Task workspace, source files, intermediate outputs, final site and `start.sh` if delivered |
| `<mode>/evaluation/` | `summary.json` (fixed list, 0–100), `scores.csv` (per task), `upstream-analysis.json` (upstream denominator), evaluation manifest |
| `<mode>/evaluation/webpage/claude_code/Qwen3.8-27B/<id>/` | Deployment result and `test_results/prototypes/` with per-viewport screenshots and scores |

## Source layout

`l1` is the submission and evaluation entry. `configs/` contains the site template and ordered L1 list. `harnesses/` contains the three formal snapshots. `actor/vision2web/` contains the benchmark runtime, Claude Code adapter, official visual scoring and analyzer. `actor/local_qwen38/level1/` contains the scheduler, worker runner and evaluation bookkeeping. `actor/local_qwen38/portable_l1/` contains the experiment profile, installers, container image recipe, Slurm entry points, dependency preflight, Task Clock and report export. See the [complete file tree](TREE.txt) and [sources and license notices](THIRD_PARTY.md).

For the offline regression suite, activate the benchmark venv created by setup and run the following commands from the checkout. The suite exercises the controller, simulated multi-allocation scheduling, receipt recovery and scoring bookkeeping.

```bash
python -m unittest discover -s tests -v
python -m unittest discover -s actor/local_qwen38/portable_l1/tests -v
```
