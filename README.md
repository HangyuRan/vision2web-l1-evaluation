# Vision2Web Level 1 evaluation

Run the 100 frozen Vision2Web `webpage` tasks with Qwen3.8-27B and native Claude Code. Each task supplies a desktop, tablet, and mobile prototype, for 300 scored viewports. The Actor sees the upstream `WEBPAGE_PROMPT`, three JPEGs, and source assets under `prototypes/` and `resources/`. Time limits are enforced by the host. The Actor receives no task clock or generated runtime instructions.

## Site setup

1. Stage the official dataset, the complete Qwen3.8-27B model directory, and a native-architecture `vision2web-sandbox` image archive. The dataset root should contain `webpage/<task>/prototypes/{desktop,tablet,mobile}.jpg`, `resources/`, and the upstream `workflow.json`. Vision2Web uses the workflow file for project discovery. The Actor and visual evaluator use the images directly.
2. Provide Python 3.11 and separate benchmark and vLLM environments. The pinned direct Python dependencies are in [requirements-benchmark.txt](actor/local_qwen38/portable_l1/requirements-benchmark.txt) and [requirements-vllm.txt](actor/local_qwen38/portable_l1/requirements-vllm.txt). Install the benchmark requirements with its Python. Install the serving stack with wheels for your architecture and CUDA stack. The preflight uses the vLLM Python for `jsonschema` contract validation, so install `jsonschema==4.26.0` there if your serving environment lacks it.
3. Copy `configs/site.example.json` to `configs/site.local.json`. Set `storage_root` to a writable location outside the checkout and set the paths to your assets and Python executables. Absolute paths work throughout. Relative asset paths are interpreted under `storage_root`, and a relative `storage_root` is interpreted under `configs/`. Point `paths.local_key` to an owner-readable file containing the local vLLM credential. Keep the credential file outside the checkout.
4. Set `scheduler` to `slurm` or `local`. For Slurm, set the partition, account if required, CPUs, and memory in `slurm`. Use one four-GPU node per shard. With `local`, expose four GPUs before running `submit`. It processes shards sequentially in the foreground on that node. Use a second terminal for `status`.

## Running `harnesses/H0` on Both Setups (Local Qwen3.8-27B & HY4 API)

`harnesses/H0` is a 4-component harness (`orchestrator.md`, `capabilities/`, `agents/`, `hooks/` + `settings.json`) and works with both local vLLM serving and external API backends.

### 1. Local Qwen3.8-27B server (this repo's `./l1` launcher)

1. Pull latest `main` and configure `configs/site.local.json` (`scheduler: "local"` on a single 4-GPU server or `"slurm"` on a cluster; `container.engine: "docker"` on x86_64/H200 or `"podman"` on ARM64/GH200).
2. Run preflight, inference, collection, and evaluation directly:

```sh
git pull origin main
./l1 preflight h0 --task saskatoon
./l1 submit h0
./l1 status h0
# Once all 13 shards finish:
./l1 collect h0
export OPENAI_API_KEY="sk-..."
./l1 evaluate h0
```

`./l1` automatically mounts all 5 `harnesses/H0` entries read-only and pre-installs `Pillow` + `numpy` inside the container via `h_dependencies.py`.

### 2. External API backend (e.g. HY4 API with Claude Code CLI)

If you run Vision2Web L1 against an external API (such as HY4) instead of local vLLM, point Claude Code CLI to your API endpoint (`ANTHROPIC_BASE_URL`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_MODEL`, `ANTHROPIC_DEFAULT_{HAIKU,SONNET,OPUS}_MODEL`) and mount the 5 entries of `harnesses/H0/` read-only into the Actor container:

```sh
-v /path/to/harnesses/H0/orchestrator.md:/workspace/CLAUDE.md:ro \
-v /path/to/harnesses/H0/capabilities:/workspace/.claude/skills:ro \
-v /path/to/harnesses/H0/agents:/workspace/.claude/agents:ro \
-v /path/to/harnesses/H0/hooks:/workspace/.claude/hooks:ro \
-v /path/to/harnesses/H0/settings.json:/root/.claude/settings.json:ro
```

Checklist for API runs:
- **Mount `agents/`**: required so `Agent(subagent_type="delivery-packager")` and `Agent(subagent_type="visual-auditor")` resolve.
- **Mount `settings.json` at `/root/.claude/settings.json:ro`**: ensures `PostToolUse`, `Stop`, `PreCompact`, and `SessionStart` hooks fire reliably in headless `claude --print` mode.
- **Container Python packages**: ensure `python3` inside the sandbox has `Pillow` and `numpy` installed (alongside Playwright/Chromium), as `proto_scan.py`, `resource_audit.py`, `capture_site.py`, and `diff_pages.py` import them directly.
- **Evaluation parity**: keep the upstream `WEBPAGE_PROMPT`, `/workspace/prototypes/{desktop,tablet,mobile}.jpg`, `/workspace/resources/`, and the same per-task timeout, then score the delivered workspaces with the official Vision2Web L1 visual evaluator (`gpt-6-luna`, 300 viewports).

## Quickstart

Run CPU preflight and inference for the conditions you need. Preflight verifies the dataset, model shards, image archive, harness contracts and live Actor mounts. It starts a real sandbox without using a GPU or calling the model.

```sh
for mode in no-h h0; do
    ./l1 preflight "$mode" --task saskatoon || break
    ./l1 submit "$mode" || break
done
```

Slurm queues twelve 8-task shards and one 4-task shard per condition. `status` shows progress and `start.sh` counts. Once all 13 shards have terminal results, collect them and run the CPU visual evaluator. Set `V2W_OPENAI_API_KEY` or `OPENAI_API_KEY` in the evaluation process environment.

```sh
export OPENAI_API_KEY="sk-..."

for mode in no-h h0; do
    ./l1 status "$mode"
    ./l1 collect "$mode" || continue
    ./l1 evaluate "$mode"
done
```

Replace `h3` with any other submitted mode. Repeating `submit` resumes unfinished work and skips queued and completed shards. The collector hard-links files into the combined inference directory, preserves relative in-tree symlinks, and skips sockets. All results live at `<storage_root>/runs/<mode>/`.

### Two-hour and ten-hour runs

Use different mode names for different time budgets. The per-task default is 7,200 seconds. The Slurm allocation adds 30 minutes for setup and cleanup. Check that the partition supports the selected walltime.

```sh
./l1 preflight no-h-2h --timeout 7200
./l1 submit no-h-2h --timeout 7200
./l1 preflight no-h-10h --timeout 36000
./l1 submit no-h-10h --timeout 36000
./l1 preflight h3-2h --timeout 7200
./l1 submit h3-2h --timeout 7200
./l1 preflight h3-10h --timeout 36000
./l1 submit h3-10h --timeout 36000
```

The first successful asset validation freezes `actor-config.json`, `mode.json`, and, for harness runs, the `h-used/` snapshot. Omit `--timeout` on resume to reuse the saved value. Use a new mode for a different timeout or harness. The snapshot is checked by content and file mode.

## How H = (O, C, A, G) Integrates with Vision2Web Level 1

```text
H/
├── orchestrator.md              O, task-level instructions
├── capabilities/                C, Claude Code skills and dependency contracts
│   └── <capability>/
│       ├── SKILL.md
│       ├── contract.json
│       └── scripts/
├── agents/                      A, optional Claude Code subagents
│   ├── delivery-packager.md
│   └── visual-auditor.md
├── settings.json                G, optional hook registrations
└── hooks/                       G, optional hook scripts
```

Without `--h`, `no-h` and `no-h-*` set `V2W_NO_CUSTOM_H=1` and have zero custom harness mounts. Modes `h0` through `h4` and names such as `h3-2h` infer `harnesses/H0` through `harnesses/H4` case-insensitively. Explicit `--h` takes precedence. For any other mode, pass the custom directory to both `preflight` and `submit`.

```sh
./l1 preflight custom-10h --h /path/to/harness-rsi/H --task saskatoon --timeout 36000
./l1 submit custom-10h --h /path/to/harness-rsi/H
./l1 status custom-10h
```

| Snapshot entry | Read-only Actor mount |
| --- | --- |
| `orchestrator.md` | `/workspace/CLAUDE.md` |
| `capabilities/` | `/workspace/.claude/skills` |
| `settings.json` when present | `/workspace/.claude/settings.json` |
| `hooks/` when present | `/workspace/.claude/hooks` |

The Docker compatibility wrapper creates these mounts from the snapshot. Custom harnesses use the same [contract schema](configs/contract.schema.json) and [hook schema](configs/hooks.schema.json) as bundled harnesses. Hook commands reference literal scripts in the mounted hook or skill directories. `h_dependencies.py` reads each mounted `capabilities/*/contract.json` from the skills directory, installs its declared Python packages into the disposable container, and verifies required commands. The custom harness uses the configured host pip cache at `/var/cache/v2w-h-pip`. The native Actor image includes its own Playwright skill.

## Exact inference and environment specification

### Qwen3.8-27B and vLLM

| Setting | Value |
| --- | --- |
| Model and served alias | `Qwen3.8-27B` |
| Tested serving stack | Python `3.11.16`, vLLM `0.33.0`, torch `2.14.0+cu132`, transformers `5.20.2` |
| Precision and model length | `bfloat16`, `262144` |
| Reasoning and tools | `qwen3`, automatic tool choice, `qwen3_coder` |
| Reasoning effort map | `high → high`, `max → high` |
| GPU layout | 4 GPUs, TP `1`, 2 Actor workers per replica, 8 concurrent Actors per node |
| KV memory and batching | GPU memory utilization `0.88`, max sequences `4`, max batched tokens `4096` |
| Multimodal limits | Video `0`, skip multimodal profiling |
| vLLM seed | `20261117` |
| Ports | One per replica, `31000` through `31003` |

The supervisor starts one copy of the following command per GPU with the device and port set for that replica. The local authentication value comes from `paths.local_key` via `VLLM_API_KEY`.

```sh
vllm serve /path/to/Qwen3.8-27B \
  --served-model-name Qwen3.8-27B --host 127.0.0.1 --port 31000 \
  --seed 20261117 --tensor-parallel-size 1 \
  --dtype bfloat16 --max-model-len 262144 --gpu-memory-utilization 0.88 \
  --max-num-seqs 4 --max-num-batched-tokens 4096 \
  --limit-mm-per-prompt '{"video": 0}' --skip-mm-profiling \
  --reasoning-parser qwen3 --enable-auto-tool-choice --tool-call-parser qwen3_coder \
  --reasoning-effort-map '{"high": "high", "max": "high"}'
```

### Claude Code Actor

| Setting | Value |
| --- | --- |
| Framework and version | Native Vision2Web `claude_code`, Claude Code `2.1.221` in `vision2web-sandbox` |
| CLI | `claude --print --verbose --output-format stream-json --include-partial-messages --dangerously-skip-permissions`, prompt on stdin |
| Local API | `ANTHROPIC_BASE_URL` points to the replica, `ANTHROPIC_AUTH_TOKEN` contains the local vLLM credential |
| Model routing | `ANTHROPIC_MODEL`, `ANTHROPIC_DEFAULT_HAIKU_MODEL`, `ANTHROPIC_DEFAULT_SONNET_MODEL`, `ANTHROPIC_DEFAULT_OPUS_MODEL` all set to `Qwen3.8-27B` |
| Reasoning | `CLAUDE_CODE_EFFORT_LEVEL=high`, mapped 1:1 to `high` by vLLM (not `xhigh`) |
| Context | `CLAUDE_CODE_AUTO_COMPACT_WINDOW=200000`, `CLAUDE_CODE_MAX_CONTEXT_TOKENS=200000` |
| Output | `CLAUDE_CODE_MAX_OUTPUT_TOKENS=64000` |
| Stream idle timeout | `CLAUDE_STREAM_IDLE_TIMEOUT_MS=3600000` |
| Sandbox and network flags | `IS_SANDBOX=1`, `CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS=1`, `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`, `PLAYWRIGHT_MCP_SANDBOX=false` |
| Per-task time limit | `7200` seconds by default, override with `--timeout SECONDS` |

### Visual judge

| Setting | Value |
| --- | --- |
| Model and API | `gpt-6-luna`, OpenAI Responses, `https://api.openai.com/v1` |
| Credential lookup | `V2W_OPENAI_API_KEY`, then `OPENAI_API_KEY` |
| Request options | `reasoning_effort=low`, `max_output_tokens=16384`, `image_detail=auto`, `store=false` |
| Parallelism | `judge.workers=1` by default, with host CPU affinity and sandbox commands bounded to four available CPUs per worker |
| Browser | Chromium via Python Playwright in `vision2web-sandbox`, full-page PNG at device scale factor 1 |
| Viewports | Desktop `1920×1080`, tablet `1024×768`, mobile `375×812` |
| Scoring | Official Vision2Web visual prompt and component-score mean per image, averaged over 300 images and scaled to 0–100 |

### GH200 / Podman and H200 / Docker

| Host | Site settings |
| --- | --- |
| GH200 / ARM64 with rootless Podman | Use the ARM64 image and archive. Set `container.engine` to `podman`, `container.binary` to the Podman executable, and `container.actor_host` to `10.0.2.2` for the slirp4netns gateway. The launcher uses node-local VFS storage and the server listens on `127.0.0.1`. |
| H200 / x86_64 with Docker | Use native AMD64 vLLM and CUDA wheels and a native AMD64 sandbox archive. Set `container.engine` to `docker`, `container.binary` to the Docker executable, and `container.actor_host` to `host.docker.internal`. The wrapper adds the host-gateway mapping and the server listens on `0.0.0.0` for container access. Restrict ingress to the replica ports on the host. |

Use identical image builds across conditions on a given platform. If a matching image is unavailable, build the [sandbox Dockerfile](actor/local_qwen38/portable_l1/Dockerfile) on your target architecture and save the selected image tag to a Docker-format archive. For example, on an AMD64 Docker host:

```sh
docker build -t vision2web-sandbox:amd64 actor/local_qwen38/portable_l1
docker save -o /path/to/vision2web-sandbox-amd64.tar vision2web-sandbox:amd64
```

Set `container.image` and `paths.image_archive` to match. On a Slurm cluster keep the archive, dataset, model, Python environments, and repository accessible on every allocated node.

## Evaluation outputs and retries

The evaluator copies each delivered workspace into a clean sandbox, starts `start.sh`, and waits for port 3000. A timed-out Actor workspace with `start.sh` can be scored. Missing delivery and confirmed deployment failure contribute zero in all three viewports. The evaluator captures the three full-page screenshots and sends each screenshot and its matching prototype through the official visual scorer. The visual judge credential stays on the host.

Read `runs/<mode>/evaluation/summary.json` for completion, 100-task and 300-prototype denominators, status counts, and `scores_0_to_100.visual_score`. Inspect `scores.csv` for per-project and per-viewport scores, and `_control/projects/` for individual evaluation records. API or invalid judge responses and execution errors are reported separately. While there are unresolved errors, the report provides provisional scores with missing values counted as zero and the command exits 2. `--retry-errors` retries those gaps and reuses valid screenshots and scores.

```sh
./l1 evaluate h3 --retry-errors
./l1 evaluate h3 --project saskatoon
```

Single-project results go under `runs/<mode>/verification/<project>/` and use that project's three-view denominator. If Podman reports a process limit, run evaluation in a CPU allocation with sufficient memory and task limits for Chromium and the sandbox.

## Tests

```sh
/usr/bin/python3.11 -m unittest discover -s tests -v
/path/to/benchmark/bin/python -m unittest discover -s tests -v
```

The schema tests run when `jsonschema` is installed. [Third-party sources and terms](THIRD_PARTY.md)
