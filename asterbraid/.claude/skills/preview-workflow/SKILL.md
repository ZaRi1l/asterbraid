---
name: preview-workflow
description: AsterBraid preview creation and registration procedure. Used when designer creates preview HTML for a task ID and registers a version with sched.py, and when verifier compares the approved preview with implementation.
---

# Preview procedure

Design skills handle how to make good screens; this procedure handles **where, what and how to register**. If they conflict, this procedure takes precedence.
Below, `sched` means `uv run --no-project --offline python .claude/hooks/sched.py`.

## 1. Check
- Confirm the task ID from `[auto-task id=… pool=preview attempt=…]` on the instruction's first line. Ask manager if missing.
- Read `title`, `criteria`, `preview.versions`, `preview.feedback` (previous revision requests) for that task in `sched status --json`.
- Find existing project screens and design rules (colors, fonts, components). Follow them if present.

## 2. Choose design skills (optional)
Invoke via `Skill` only when listed in the session's available skills. If absent, create using this procedure alone. Do not install.

| Task | Skill (name varies by installation method) |
|---|---|
| Screen/component prototype | `frontend-design` (`frontend-design:frontend-design`) |
| Design system/tokens/accessibility rules | `ui-ux-pro-max` |
| Structural diagram/flowchart/ERD/state machine/alternative comparison | `visual-explainer` (`visual-explainer:visual-explainer`) |
| Quality review of completed screen | `impeccable` |

Invoke only those needed for one task. Do not use external CDN/font/package installations suggested by skills due to rules below.

## 3. Create
- Working folder: folder from `sched notes-dir <task ID>` (ignored by git). Do not write to other repository files.
- Single HTML file (including CSS and JS). No external network requests, CDN or remote fonts. Must open by double-clicking.
- Do not include real credentials, production data or personal information. Use plausible fake data.
- Do not include code touching approval flow such as reading local files, system commands or `sched` calls. Dashboard opens previews in a sandbox iframe.
- Make it interactive (state transitions, errors/empty screens, narrow screens). If alternatives exist, show them in tabs or side by side in one file and describe their differences on screen.
- If not UI, make it visually assessable, e.g. diagram, ERD, API example response, simulation.
- At bottom, put a "Points to review" list: things user must decide and behaviors implementation must follow.

## 4. Register
```
sched preview <task ID> --file <notes folder>/preview.html --summary "One line: what changed"
```
- Program copies to `previews/<ID>/vN.html` and records hash. Previous/approved versions are not overwritten. Do not edit registered files (hash changes and approval is refused).
- If revision is requested, register again with a new file. Describe how requests were reflected in summary.

## 5. Report (to manager)
Registered version, first 12 characters of hash, matters user must decide, pros/cons and recommendations for alternatives. Only user approves.

## When verifier uses it
- Open `preview.approval` (version/hash) in `sched status --json` and `previews/<ID>/v<N>.html`. Check that file hash matches record.
- Check whether implementation matches approved screen structure, wording, state transitions and error handling. Even if tests pass, differences from approved behavior are FAIL.
