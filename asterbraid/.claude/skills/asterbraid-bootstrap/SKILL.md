---
name: asterbraid-bootstrap
description: AsterBraid initial setup (once). Used when manager fills CLAUDE.md, verify.config.json and .gitignore (preserving existing contents), creates the integration branch, verifies baseline tests and runs sched init for a new repository or existing project where the user installed the harness with asterbraid.py install.
---

# Initial setup (manager, once)
The user already installed harness files, settings.json, .gitignore harness lines and the CLAUDE.md import line with `asterbraid.py install`. Fill the rest from documents and code. Below, `sched` means the same as in manager.md.

0. `git rev-parse --show-toplevel`. If it fails (not a git repository), run `git init -b main` in the current folder.
   If the result differs from the current folder (subfolder of another repository), ask whether to use that repository or run a new `git init` here.
   If `sched status` warns about Hooks or `.claude/asterbraid.lock.json` is missing, do not edit `.claude/settings.json` directly (permission classifier blocks it).
   Tell the user to run `uv run --no-project python <template>/asterbraid/asterbraid.py install <this folder>` (`update` if already installed), restart the session, and stop.
   For existing projects (with code/commit history), do not delete existing file contents in steps 2–4.
1. Find design/requirement documents (user-provided path; otherwise `docs/` and root `*.md`). If absent, obtain from README/code/conversation.
   For an existing project, read language, test tooling and directory structure from code, and ask if domain review criteria are empty.
2. Determine values to fill. Ask only about things not in documents.
   - TODOs in `CLAUDE.md`: project description, current phase, prohibited paths, test command, commit rules, domain review criteria (append only sections missing from existing CLAUDE.md)
     (project-specific issues that can be wrong despite passing tests: value ranges/units, boundaries, security, data preservation).
     Do not copy the attribution line (`Co-Authored-By: …`) received in this session into commit rules (varies by client/model).
   - `.claude/hooks/verify.config.json`: table below. Follow design documents for language and test tooling.
   - `.gitignore`: harness lines (`.claude/settings.local.json`, `.claude/worktrees/`, `.playwright-cli/`) were inserted on installation. Add only language-specific artifacts (e.g. `__pycache__/`, `.no-pycache/`, `node_modules/`).
     Do not ignore `docs/asterbraid/` (commit it). Keep `docs/` (or `docs/asterbraid/`) in `ignored_prefixes` in `verify.config.json` so document-only changes skip tests.
3. Summarize all proposed changes at once and confirm with `AskUserQuestion` (recommendation first). Ask only about settings here.
   Design decisions (storage method, screen direction, etc.) are opened with `sched decide add` after 8, then asked (so they appear in control screen and records).
4. Apply. Editing `verify.config.json` triggers approval. Do not install packages (tell user commands if needed).
5. If the main checkout is on a protected branch (`main`/`master`), **before committing** run `git switch -c integration` (do not commit on `main`).
   If already on another branch, ask whether to use it. In a repo with no commits, `git switch -c integration` creates an unborn branch.
6. Commit (`chore: initial harness setup`). If other user changes are mixed in, do not commit; ask.
7. If existing code is present, run all tests once in the current state before `sched init` to check the baseline
   (`uv run --no-project --offline python .claude/hooks/verify.py --target . --force`). Since failure blocks all integration,
   show failure list and get a user decision on fixing first (register as tasks). Do not delete or skip tests.
8. `sched init`. Then open any design decisions together with `sched decide add` and ask with one `AskUserQuestion`.
9. If existing code exists, assign a project map to researcher (other tasks do not wait):
   `sched add --id MAP --title "Project map" --profile research --risk low --paths docs/asterbraid/research/ --criteria "Structure map document"`
   → `start MAP --pool research` → researcher (instruction: project map and code conventions CONVENTIONS) → `sched done MAP --close --notes <map path>` → commit both files.

| `verify.config.json` key | Meaning |
|---|---|
| `test_command` | Full test command (list). `{python}` is chosen interpreter; `{root}` is target worktree. Exit code 0 passes |
| `success_pattern` | Regex required in output. If missing, FAIL. Use `null` if tool has no fixed phrase |
| `relevant_suffixes` / `relevant_prefixes` / `relevant_files` | Test only when a file matching any is changed. Match extensions first |
| `ignored_prefixes` / `ignored_suffixes` | Paths excluded first. Put test-generated artifacts here or in `.gitignore` |
| `python_candidates` | `{python}` candidates (virtual environment paths) |
| `blocked_patterns`, `preflight` | Treat environment issues as BLOCKED rather than FAIL / environment checks before testing |
| `timeout_s` | Test time limit (less than 300) |
| `test_env` | Extra environment variables for tests. Do not delete the two default bytecode-related entries |
| `base_refs` | Candidate base branches for computing committed changes |

Examples: Python `unittest` (default, requires `tests/__init__.py` to discover tests; zero tests means FAIL),
pytest `["{python}","-m","pytest","-q"]` + `success_pattern: null`, Node built-in `["node","--test"]` + `success_pattern: null` + `relevant_suffixes: [".js",".mjs"]`.
