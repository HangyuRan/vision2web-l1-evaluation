# Frontend development workflow

## Establish the task and delivery milestone

Read the actual task, identify the reference states, supplied assets and constraints, and make a short inventory of visible sections and requested interactions at each viewport. Record viewport dimensions separately from full-page image dimensions. Identify the required entry point, port, docs, deployment behavior, and verification before starting detailed measurements. Use one responsive implementation when the task calls for one page. Keep reference images as verification inputs.

If the environment provides a deadline, read it at the start and again when the first render becomes available, before any extended refinement, and before final delivery. In the Actor environment `.runtime/task_clock.json` contains Unix timestamps and the time budget. Estimate the wall time of implementation, one capture across required viewports, prioritized fixes, and final delivery. Reserve enough time for a fresh launch, verification and a final response. Reassess after a blocked attempt or mismatch that needs another pass. If the remaining window is tight, secure the complete runnable deliverables first and spend the rest on the highest-impact verified gaps.

## Discover capabilities when the need arises

Locate the installed capability directories and use their names and descriptions as an index. In a source checkout they are under `capabilities/`; in a skill-enabled runtime use the discovered skill paths. Before manually implementing an auxiliary operation whose purpose overlaps with a capability, inspect that capability's `SKILL.md` and check its applicable inputs, outputs and limits. Reuse a sufficient capability. Extend it locally or build a task-local alternative when the requirement exceeds its interface.

| When the decision arises | Capability to inspect |
|---|---|
| At intake or during diagnosis, when a reference detail needs crops, colors, or coordinates | `inspect-pixels` |
| When selecting local font files, weight ranges, subsets, or matching icon glyphs | `inspect-fonts` |
| When a page is serving and you need geometry, font and network evidence, or repeatable interaction checks | `probe-page` |
| When each live viewport needs to be checked against a corresponding raster reference | `compare-viewports` |
| When a built static page needs a detached single-command launcher on a known Bash/Python target | `prepare-static-launch` |

## Build and measure

Use supplied assets and establish layout landmarks, typography, and response to width before polishing minor details. Implement a complete first pass through all visible sections, then serve that pass and capture the required states early enough for the evidence to change the implementation. Fit the launcher into this milestone once the static root or build path is known, subject to the task's required sequence.

Compare like-for-like states and correct upstream causes before tuning downstream offsets. Start from missing sections, incorrect viewport or body geometry, wrapping, out-of-flow content, or failed assets. Use a focused crop or a targeted DOM probe when a broad comparison has several plausible causes. Keep the same inputs across reruns so you can tell which change improved the result. Repeated attempts should test a changed hypothesis or a corrected input. Use the available, preflight-prepared tools for verification and time-box optional research when a usable approximation exists.

## Deliver

Test the actual requested entry point from launch through a served page. When the task requires the launcher to return, verify both return and continued service. Check the relevant asset responses and UI interactions. Confirm each required viewport and default screenshot state after the final changes. Add requested documentation early enough to verify it against the delivered workflow. Keep diagnostic files out of the product tree where practical. Report the live URL, what you verified, and any known gaps with concrete evidence. Leave the server running when requested.
