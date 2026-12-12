# Sources and terms

Vision2Web's prompts, dataset handling, Claude Code integration, and Visual Scorer are from the Vision2Web Team. The upstream README specifies CC BY-NC-SA 4.0 and academic research use. The package metadata also carries an MIT classifier. See the notices at the base revision `d80a4a3d0ea7326541ad87314294269a633789e4`. [Vision2Web source and notices](https://github.com/zai-org/Vision2Web/tree/d80a4a3d0ea7326541ad87314294269a633789e4)

The controller, shard scheduler, portable Actor, CPU runtime, and OpenAI Responses adapter are adapted from the local `vision2web-l2-evaluation` revision `fa404cece78b97c007a0ba9632b0b5eed0c62261`. That revision credits `harness-rsi-v2` revision `ba28fb002339541fc6a89e023c7b069fe85471be` for the Claude Code integration, Podman wrapper, and portable runtime. The Level 1 protocol and sandbox build recipe draw on `harness-rsi-v3` revision `2e03e68d13f7671cca12e0d353d1411ca1cf22df`. The frozen task IDs come from the local `vision2web-l1-evaluation/configs/vision2web-l1-100.txt` manifest.

The bundled formal-v3 harnesses preserve the files from these run directories.

| Bundle | Source relative to the formal-v3 run directory |
| --- | --- |
| `H0` | `round-02/h-used` |
| `H1` | `round-03/h-used` |
| `H2` | `round-04/h-used` |
| `H3` | `round-05/h-used` |
| `H4` | `evolution/round-05/run/workspace/H` |

The Qwen model, official dataset, sandbox images, Claude Code CLI, Python dependencies, and OpenAI service are separate assets and services governed by their respective terms.
