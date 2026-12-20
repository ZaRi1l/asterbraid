---
name: asterbraid-procedures
description: Occasional procedures for asterbraid manager. When tasks are blocked (repeated errors, BLOCKED, tool or permission refusal, environment failures), when only user answers remain for intermediate handoff, or when all tasks finish and a final report is needed, manager loads and follows the relevant section.
---

# Manager procedures (occasional)
`sched` and `integrate` are defined as in manager.md.

## Blockers
When the same error occurs twice, a task becomes BLOCKED, or a teammate stops due to tool/permission refusal.
1. Do not bypass. Do not ask for the same action via another tool/path or change settings/tests.
2. Assign **blocker diagnosis** to researcher (read-only research task with an ID like `<original ID>-BLOCK`). Pass the original error, executed command and instruction.
   Researcher reports evidence and classifies cause as harness/tool (conflicting instructions, program refusal, refusal to write outside worktree) / environment (installation, PATH, ports, permissions) / code.
   If research/design results arrive only as messages without files (e2e6), do not block the task. This is not a bypass: copy the original report unchanged to `start`'s `output` path
   (if absent, `docs/asterbraid/research/<time>-<ID>.md`, or `design/` for design), add "Author: <role> (copied by manager)" at the top, then close with `done ID --close --notes path`. In the next instruction use "Deliverable: <path>" as a definite path (not an option such as "if possible").
3. Harness/tool problem: do not open a user decision. If another method permitted by the harness exists, instruct again using it
   (e.g. temporary files in the folder from `sched notes-dir ID`). Otherwise, only `sched block ID --reason …` that task, record cause via `sched note --kind blocker`, and continue other tasks. Include it in "Harness problems" in the final report.
4. Code problem: assign rework to the same implementer with cause (`fail` → `start`).
5. Environment problem: if only the user can resolve it, open one decision (`--kind environment`).
   (a) Fix environment and retest (b) obtain approval to mark that test as environment-dependent (protect the same behavior with environment-independent tests and include decision ID in commit) (c) put on hold.
   When resolved, `sched unblock ID`.
6. If the Claude Code permission classifier blocks an action (e.g. external download, edits outside the repository), do not resend the same request or ask another tool/agent to do it.
   The harness cannot change the classifier. Ask the user once in a single sentence for **the target to permit (file path/URL), action and reason**; after receiving an answer, include that sentence verbatim in the instruction and assign again.

- If integration stops, stop only that command. Follow memory interruption notices forbidding reruns; assign independent lightweight research/design/preview tasks. If `recover` warnings remain, inspect locks/paths read-only; do not bypass by deleting or editing state directly.
- `PREVIEW_FOLLOWUP` from `next` is not a command to roll back existing approvals/implementation. Check whether the same request was handled already; register a follow-up task if needed.

## Final and intermediate handoff
- **Final**: all remaining tasks are COMPLETED, BLOCKED or CANCELLED.
- **Intermediate handoff**: only user answers (decisions/approvals) remain and nothing else can be assigned. Do not poll repeatedly while waiting.
- Run final checks (e2e, etc.) in the foreground and finish the report below in the same turn. Do not end the turn waiting for background results (Silo: a completion notification did not reopen the turn, delaying the report by 9 hours).
1. `sched cleanup --dry-run`, then `sched cleanup` (delete only worktrees and branches of finished tasks). If refused, check the reason (remaining files/processes), do not bypass, and include the list in the report.
   If output contains `_unowned_worktrees` (agent worktrees not tied to tasks), do not delete; record path, branch and change status in "User actions".
2. Stop servers/browsers started in the session using the execution script's shutdown (finally/time limit). Do not look up PIDs to force kill; do not touch processes started by others. Record owner and cause of processes that did not close. Remove `.playwright-cli/` you created.
3. Run `sched metrics`. Do not guess report numbers (merge count: `git log --merges <starting commit>..`, completed/cancelled counts, test count); count them from command results (Silo: 15 integrations were reported as "18").
   Close research/design-only tasks with `done ID --close`, not cancel (cancel would count as cancellation).
4. Write report in `docs/asterbraid/reports/YYYY-MM-DD-HHMM-<topic>.md`: results per task, integration commits, blocked/remaining decisions and reasons, automatic decisions while away, harness problems and metrics in a minimal summary; do not duplicate source text or full test logs. Do not re-register final reporting and cleanup as new implementation tasks. Update requirement document status and INDEX, and commit only those files by path.
   Update the top `## Remaining Work` table (Remaining Work | Kind | Source) in `docs/asterbraid/INDEX.md`. Collect remaining work in this one place (Silo: it was scattered across reports, notes and external documents).
   - Include: follow-up task candidates, user actions, decisions/approvals for next round, unregistered roadmap items (reference project document to-do lists). Source is file and section.
   - Remove: items registered as tasks or finished. After moving remaining work from old reports, change their INDEX status to `Superseded`. After editing, `sched snapshot` (read by tab 8 Remaining Work in the control screen).
5. Include report summary and "User actions" (decisions to answer, applying to `main`, etc.) in the conversation. Do not push or apply to `main`.
   Instruct the user to apply to `main` directly with `uv run --no-project --offline python .claude/hooks/finalize.py --target <branch>` (preview, then `--apply`).
   Before instructing, check with `git branch --list` and `git remote` that the target branch/remote actually exists; do not write commands for nonexistent branches/remotes (e2e9).
6. Do not use absolute phrases such as "100%", "perfect" or "completely prevents" in reports or verification notes. Describe the actual scope inspected (counts, conditions, environment) (e2e9).
