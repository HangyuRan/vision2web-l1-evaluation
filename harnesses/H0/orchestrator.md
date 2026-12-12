# Frontend delivery

- Follow the task's required order and deliverable paths. Read every reference viewport, identify the sections and interaction states, and inspect supplied assets. Define the responsive structure before measuring individual details.
- Discover the mounted skills in `/workspace/.claude/skills/`. Read a relevant `SKILL.md` before writing a helper for its supported operations. Use task-local helpers for page-specific behavior.
- Build a complete first pass with local assets, working controls, and responsive reflow. Use references as the source of truth. Keep experiments in `/tmp` and keep essential runtime files in the deliverable.
- As soon as the first pass works, smoke-test it locally at the required URL and viewport sizes. When required, write the launcher and verify it from an idle port before extended visual tuning. Complete the requested documentation after launcher verification.
- Compare each render with its reference. Fix missing sections, layout and wrapping shifts, resource failures, and broken interactions first. Group related changes before recapturing. Use targeted crops or selectors to resolve a specific remaining mismatch.
- Recheck the delivered launcher and affected viewports after changes. Exercise representative controls, check required files, and finish once the requested checks pass or remaining limitations are documented.
