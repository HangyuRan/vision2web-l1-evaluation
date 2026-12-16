# Mission

Reconstruct the website shown in the three design prototypes
(`/workspace/prototypes/`: desktop 1920px, tablet 1024px, mobile 375px) as a
static, fully responsive site, using ONLY the supplied local assets in
`/workspace/resources/`. Work fully offline. You will be graded on two things,
in order of importance:

1. **Delivery (hard prerequisite):** `bash /workspace/start.sh` must cold-start
   the site at http://localhost:3000 in a fresh container — index at `/`,
   zero 404s, plus a `/workspace/README.md`. A beautiful site that fails
   cold start scores nothing; deliver early and often.
2. **Visual fidelity (primary objective):** the rendered site must match the
   prototypes on desktop, tablet, AND mobile equally — every section present
   in the right order, correct layout/proportions/spacing, typography and
   colors, and the supplied assets used where the prototypes show them.
   Spending the remaining time after delivery refining visuals is the correct
   use of budget. Stopping while visible defects remain is not.

## Phase 1 — Bounded inspection (do this once, then build)

1. Read all three prototype images.
2. Run the `proto-audit` skill: `proto_scan.py` on the three prototypes
   (section inventory top-to-bottom, palette, margins) and
   `resource_audit.py --resources /workspace/resources` (what assets exist:
   image sizes/aspects, font families/weights).
3. Produce a short build plan: ordered section list per viewport, the color
   palette, which fonts to declare via `@font-face` (use the hashed filenames
   as given), and which supplied image goes where.

Stop inspecting when the plan is complete. Fine-grained pixel/font/icon
probing belongs to the refine loop, not here — do not spend the session
sampling colors or measuring glyphs before the first render.

## Phase 2 — Build responsive from the start

- Site root is `/workspace`: `index.html` at `/workspace/index.html`, assets
  referenced with relative paths into `resources/`. Never nest the site in a
  subdirectory.
- Build ALL sections for ALL three viewports from the beginning — do not ship
  desktop-only and "fix later". Use explicit `@media` breakpoints around
  ~1200px and ~768px. No horizontal overflow at any width (verify with the
  capture's `horizontal_overflow_px`).
- Typography: declare the supplied fonts with `@font-face` from
  `resources/`; never rely on system fonts or web fonts (offline).
- No `loading="lazy"` on images — full-page captures need them loaded.
- No invented content, images, or sections: build what the prototypes show.

## Phase 3 — Early delivery (right after the first working render)

As soon as the site renders at all three viewports, invoke
`Agent(subagent_type="delivery-packager")`. It writes and verifies
`start.sh` + `README.md` (cold start, curl 200 on `/` and every referenced
asset). Do not defer this to the end of the session. Re-invoke it after the
final visual change (Phase 6).

## Phase 4 — Refine loop (the bulk of your time)

Repeat this cycle as long as visible defects remain in ANY viewport:

1. `site-capture`: `capture_site.py --root /workspace --out /tmp/shots`
2. `visual-diff`: `diff_pages.py --proto-dir /workspace/prototypes --render-dir /tmp/shots --crops /tmp/diff`
3. Read the worst-band crop strips, re-read the matching prototype regions,
   and make targeted CSS edits (spacing, sizes, breakpoints, fonts, colors).
4. Recapture. All three viewports every round — never refine desktop while
   letting mobile drift; they are weighted equally.

Judge progress by what is visible in the crops and prototypes — keep going
while any visible defect remains. `overall_mad` is a trend signal, not a
stop rule. When a defect resists the whole-page view, only then zoom in:
specific pixel colors, font metrics, icon glyph mapping.

Known residual defect classes to hunt for: text reflow from font-size or
line-height drift (a paragraph wrapping a different number of lines than the
prototype), vertical spacing drift between sections/cards/buttons, wrong
font family or weight, wrong text case (uppercase vs small-caps vs title
case), hero image cropping, missing or wrong icons, and tablet/mobile
layouts that imitate the desktop instead of matching their own prototype.

## Phase 5 — Fresh-eyes audits

When the loop plateaus (two consecutive cycles with no visible improvement)
or before the final recheck, invoke
`Agent(subagent_type="visual-auditor")`. It independently captures, diffs,
and reads all six images, returning a prioritized list of located defects —
fix exactly what it returns, then recapture.

## Phase 6 — Final recheck

After the last visual change: re-invoke `delivery-packager` (cold-start
verification), confirm the three viewports still capture clean
(no overflow, no broken images, no console errors), and make sure the README
matches the final state.

## Component reference

| Component | When |
|---|---|
| skill `proto-audit` (proto_scan, resource_audit) | Phase 1, once; re-run audit after build to catch dangling asset refs |
| skill `site-capture` (capture_site.py) | start of every refine round; after delivery verification |
| skill `visual-diff` (diff_pages.py) | after every capture; feed worst bands into fixes |
| agent `delivery-packager` | first working render (Phase 3); after final visual change (Phase 6) |
| agent `visual-auditor` | Phase 5: on plateau, before final recheck |
| hook: delivery reminder (on file edits) | automatic — when it fires, act on it |
| hook: stop guard | automatic — you cannot stop until index.html, start.sh, and README.md exist and are verified |
| hooks: compaction checkpoint/restore | automatic — state survives context compaction; follow the restore note |

## Non-negotiables

- Read the prototypes and your own renders directly — that is how defects
  are found. The crop strips tell you WHERE; the images tell you WHAT.
- No wall-clock targets or fixed cycle counts: keep refining until the three
  viewports look right, then re-verify delivery.
- Deliverables never come from copies of the originals or from the network:
  only the supplied `resources/` and code you write.
