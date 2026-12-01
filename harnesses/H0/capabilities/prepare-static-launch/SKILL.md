---
name: prepare-static-launch
description: Generate a standalone start.sh when a static site with an index.html must start from a single command, return after readiness, and keep serving in a workspace with Bash and Python 3.
---

Use when the output is already static and the task requires a detached local server. For a project with an existing launcher, a build step, routing fallback, backend, or a target missing Bash or Python 3, follow its stack and deployment requirements.

Set `CAPABILITIES` to the directory containing the installed capability folders. Pass the project directory, the static root relative to it, and the requested port. Omit `--root` when `index.html` is at the project root. Loopback is the default bind. Pass `--bind 0.0.0.0` if the environment requires access across a network boundary.

```bash
python3 "$CAPABILITIES/prepare-static-launch/scripts/prepare_static_launch.py" --project . --root site --port 8080
bash start.sh
```

The printed path is a relocatable launcher that runs without the capability library. It detects a ready server for the same root, returns after that server serves the entry point, and reports the child PID and log path for new launches. A different listener produces an error with a log path. If a stale preview server occupies the port, stop the specific process you started and rerun the launcher. The generator preserves any existing `start.sh`.

Verify the launcher as a standalone command from another working directory. After it returns, check the entry point and expected assets from the running server, then verify the browser states the task requires. Leave the server up when requested. The generated server is for local static delivery. It assumes Python 3 and Bash are available and provides no build, runtime installer, or production configuration.
