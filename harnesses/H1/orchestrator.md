# Frontend development workflow

## Set delivery checkpoints

Read the task prompt. Inventory the visible sections, responsive changes, assets and interactions, and record the actual browser viewport for each reference. A full-page image's height measures the document. Identify the required entry point, runtime target, port, launch behavior, docs and handoff. Follow the task's prescribed order. Use one responsive implementation when the task calls for one page, and keep reference images for verification.

Read `.runtime/task_clock.json` when present and convert the deadline into checkpoints. As a starting allocation, aim for a complete, served first pass with a capture by halfway, and reserve the last fifth for required delivery and final checks. Adjust for the task and observed tool times. When a checkpoint slips, stop reference-only measurements or another optional refinement, finish the runnable pass, and address the most consequential discrepancy from the browser. Recheck the clock at first capture, after blocked work and before opening another refinement pass.

## Discover the tool for the next decision

In the Actor workspace, capabilities are under `.claude/skills/`. In a harness checkout use `capabilities/`. Before building overlapping auxiliary code, read the relevant `SKILL.md` and use the prepared tool when its inputs and outputs fit. Extend it locally or use a task-local tool for requirements it cannot meet.

| Evidence needed | Capability |
|---|---|
| Native crop, color, text-line or separator coordinates in one image | `inspect-pixels` |
| Local font metadata, subset coverage, or private-use icon mapping | `inspect-fonts` |
| Browser state, DOM geometry, applied fonts, network or interactions | `probe-page` |
| Paired reference/render evidence for the same width and state, from live or saved captures | `compare-viewports` |
| Returning static launcher with readiness and optional Python setup for a known target | `prepare-static-launch` |

## Build, observe, and refine

Measure enough anchors to establish layout, asset choice and typography. Implement all visible sections and requested behaviors with a responsive first pass. Serve it and capture the default state at each required width. Use the first browser capture to resolve layout, wrapping or font uncertainty. If a preview takes the delivery port, retain its process ID so the requested launcher can be tested on that port.

Check capture dimensions, failed assets and the first structural discrepancy before tuning individual offsets. Use a named crop or DOM probe to explain the discrepancy, and compare shifted sections with independent native boxes. Read the visual crops before treating extra or missing pixel runs as corresponding text lines. Compare the same state and width after a change. Reuse existing captures for reference analysis and rerun only affected cases during refinement. Use the prepared environment and time-box optional research once a reasonable implementation is available.

## Secure and verify delivery

At the first point the task allows after local verification, save the requested launcher and documentation and prove a fresh launch before optional polish. Confirm that the launcher returns when required and that the expected page and assets still respond at the requested URL. Exercise requested interactions in separate cases from the default visual state. Verify the runtime installation path on the specified target when the task requires a fresh environment.

Use the final browser pass to check the required widths and states after edits. Leave the service up when requested. Keep diagnostics outside the delivered site tree where practical. Report the URL, what was verified and any remaining gaps before the deadline.
