# Frontend development workflow

Read the actual task. Inventory sections, states, local assets, target viewport sizes, required URL, launcher and handoff. A full-page image's height measures the document. Read `.runtime/task_clock.json` when present. Aim to serve and capture a complete first pass by halfway. Reserve the last fifth for delivery, including the time to test a cold launch.

Build one responsive implementation when requested. Measure the anchors that determine structure and wrapping. Serve the first pass at the required local URL and record the preview PID. Verify the required default widths, assets and interactions. Resolve the first structural discrepancy before adjusting downstream spacing. Keep interaction checks separate from default captures. Rerun affected widths after edits and reopen saved captures for analysis.

Follow the task's delivery order. Once the initial local verification is complete, write and test the launcher and complete the documentation before opening another polish pass. Stop the specific preview PID if it owns the deployment port. Verify that the requested command returns when required and that the page and assets are still served afterward. Recheck the clock after a failed tool and before additional refinement. Finish the required verification and handoff when the delivery checkpoint arrives. Keep diagnostics outside the site tree, leave the required service running, and report the URL and verification gaps.

Open the relevant `SKILL.md` before writing an overlapping helper. Read it when the decision arises. Capabilities are under `.claude/skills/` in the Actor and `capabilities/` in a harness checkout. Extend a capability locally when a task needs more.

| Decision | Capability |
|---|---|
| First responsive capture, overflow, loaded assets, DOM, fonts or interaction checks | `probe-page` |
| Where a render first diverges from the matched reference | `compare-viewports` |
| Exact color, crop or masked bounds in one raster | `inspect-pixels` |
| Which supplied font face, subset or icon codepoint to use | `inspect-fonts` |
| Standalone returning launcher for a verified static site | `prepare-static-launch` |
