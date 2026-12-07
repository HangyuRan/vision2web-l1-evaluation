---
name: prepare-static-launch
description: Generate a standalone start.sh for an already-built static site that must return after readiness and leave the server running, with optional Python setup for root apt-based targets.
---

Use for static HTML, CSS, JavaScript and assets. Preserve a task's required local verification and deployment order. Projects with build steps, routing fallbacks or backends need their stack's launcher.

Supply the project, static root relative to it and required port. Omit `--root` if `index.html` is at the project root. Use `--bind 0.0.0.0` if the target requires access across a network boundary.

```bash
python3 /workspace/.claude/skills/prepare-static-launch/scripts/prepare_static_launch.py --project . --root site --port 3000
bash start.sh
```

The default target needs Bash and Python 3. For a fresh root Debian/Ubuntu-style container with reachable apt repositories, append `--bootstrap-python apt` to the generator command. The generated launcher installs Python 3 if it is absent. The startup timeout applies to server readiness after runtime setup. Choose a stack-specific setup for other required environments.

The generator preserves any existing `start.sh`. The generated launcher runs independently of the capability library, reuses its own ready listener and reports the PID and log for a new server. It reports a conflict with a different listener. If a preview owns the deployment port, stop the specific preview PID before testing the launcher.

After the initial local verification, generate and test the entry point before additional refinement. Run it from a different working directory and confirm it returns. Check the expected page and asset responses after return, then exercise required browser states. A test on an already-prepared host exercises startup, and a test on a target without Python exercises installation. Leave the server running when requested.
