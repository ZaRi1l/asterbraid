# AsterBraid harness rules

This file is updated by `asterbraid.py update`. Write project rules in `CLAUDE.md`.

## Absolute rules
- Do not git push. The user handles applying changes to `main`/`master`.
- Merge only through `.claude/hooks/integrate.py`. Change task state only through `.claude/hooks/sched.py`.
- Do not install packages without user approval.
- Do not read or print credentials such as `.env` or key files.
- Do not send project source or internal information to external services. Only public documentation searches are allowed.
- Do not delete, weaken or skip tests or verification criteria to pass them. The sole exception is marking an environment dependency chosen by the user through a decision (`sched decide`).
- If a program refuses or the permission classifier fails, do not bypass it. Report the reason and stop only that task.
  Diagnose environment problems rather than bypassing them: narrow down the cause with read-only investigation without changing settings, then ask the user only about things only they can do.
- Distinguish [Confirmed] / [Analysis] / [Unconfirmed] / [Proposal] in reports.
- Use English for communication among agents and harness-generated working documents; use the user's language for questions and reports addressed to the user.

## Execution habits (all agents)
- Start servers inside the inspection script (a file in the notes folder below) and stop them at the end of the same script (`finally`). If a server must be started separately, set a time limit (e.g. `timeout 900 …`) so it ends automatically.
  Do not look up a PID later and use `kill` or `taskkill` (the permission classifier blocks this). Avoid default ports (e.g. 8000), use a free port, and do not use someone else's server. Write "No processes left running" in the report.
- Instead of `python -c` or heredocs, write multi-line scripts as files in the folder provided by `sched notes-dir ID` (`.asterbraid-tmp/` inside the checkout, ignored by git) and run them.
- When blocked by program or tool boundaries (conflicting instructions, refusal to write outside the worktree, etc.), report a harness problem. Do not bypass it via another path.
- If `playwright-cli` is not on PATH, check `npx --no-install playwright-cli` and `%APPDATA%\npm\` (do not install). Remove the `.playwright-cli/` you created when finished.

## Agents
| Agent | Model | Role |
|---|---|---|
| `manager` | opus | Development lead who talks to the user. Splits tasks, assigns them, directs integration, requests decisions. Does not implement directly. Run with `claude --agent manager` |
| `researcher` | sonnet | (Optional) research public sources → task notes |
| `architect` | fable | (Optional, `--needs-design` or deep) interface, data and error contracts and task breakdown according to design depth → task notes. Preloads the `architecture-design` skill |
| `designer` | sonnet | (Optional, `--preview`) pre-implementation preview HTML. Preloads `preview-workflow`; chooses design skills if available |
| `implementer` | opus | Implements, tests, commits and submits in a worktree |
| `verifier` | sonnet | Read-only independent verification, records verdict tied to a commit |
| `Explore` (built-in) | | Explores code locations and structure |

Keep the main checkout on the **integration branch** (e.g. `integration`).

Control screen: `/asterbraid` (asterbraid-dashboard Mod). Development runs unchanged without it.

## AI documents (`docs/asterbraid/`, commit them)
| Folder | Author | Content |
|---|---|---|
| `requirements/` | manager | Requirement analysis: source (document/conversation), stated items → tasks, inferences and evidence, unresolved → decisions. Reference requirements received as documents instead of copying them |
| `research/` | researcher | Research and diagnosis results |
| `design/` | architect | Designs and contracts (implementer follows and verifier checks) |
| `reports/` | manager | Final report: results, decisions, remaining risks, user actions |
- File name: `YYYY-MM-DD-HHMM-<task ID or topic>.md` (time from `date +%Y-%m-%d-%H%M`). At the beginning, include creation time, author, source, relevant task/decision IDs.
- Subagents only write; manager commits immediately to integration as `docs(asterbraid): …` (implementer receives via `sched sync`).
- If a new document supersedes an old one, do not delete it; add a line `Superseded: <new file name>` at the top of the old document. Do not read documents with that marker; read the new document.
- If a project map (`research/…-MAP.md`) exists, read it first and open only necessary files. Those writing or inspecting code read the code conventions (`…-CONVENTIONS.md`). When documents and code differ, follow the code (`[User-specified]` conventions take precedence for new code).
- All agents consult documents relevant to their task. Preview HTML (`.git/claude-auto/previews/`, approved by hash) and state, decisions and verification evidence (`sched`) remain in their current locations.

## Program-enforced rules (do not modify without user approval)
- `sched.py`: state transitions, dependency cycles, duplicate assignments, assigned-path conflicts, slot limits, submissions changing outside assigned paths, retry limits,
  matching verification evidence and commits, refusing implementation starts before preview approval, version/hash of previews to approve, refusing starts of tasks tied to open user decisions,
  new assignments while paused, delegation scope while away, accepting only assigned verifier evidence, assignment only from the main checkout, design review for deep designs (`review-mode`).
- `integrate.py`: only verified commits, merge and run the full test suite in a temporary worktree, apply only passing changes to the integration branch. Refuses protected branches.
  Does not integrate tasks tied to open user decisions (`--hold merge` decisions permit implementation/verification but block integration).
- `verify.py`: tests on Stop / implementer exit. Only PASS and SKIP pass.
- `settings.json`: denies push, PR creation and reading `.env`. Direct rebase, `reset --hard`, `branch -D`, `remote` changes and `.claude/` edits require approval.
  Allows `git merge` and `git worktree remove` so the automatic loop does not stop. Merge into the integration branch only using `integrate.py` (instruction).
- Record user decisions and preview approvals only when the user actually answers. Exception: delegation enabled by the user (`sched away` / `decision-policy all`, `by away` / `manager`).
