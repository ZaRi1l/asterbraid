---
name: architecture-design
description: AsterBraid design procedure. Used when architect writes task design notes (design.md) according to design depth (light/standard/deep). Defines interfaces, data, errors and task breakdown so multiple implementers can implement the same contract without guessing.
---

# Design procedure (architect)

The goal is not to write long documents. It is to eliminate ambiguity **so the implementer can implement without making important technical decisions alone**.
Omit inapplicable items or leave one line "Not applicable: reason".

## Depth
Follow `design_depth` from `sched next --pool design` (standard if absent).

| Depth | When used | Required contents |
|---|---|---|
| light | Small changes with clear scope | Files/interfaces to change, impact scope, major boundary/error conditions, testing method |
| standard | Ordinary features, multi-module integration | light + alternative comparison (reasons for adoption/rejection), module responsibilities and dependency direction, **public interface contracts**, data model, data flow, error handling, compatibility, assigned paths per task |
| deep | Core architecture, shared contracts, complex algorithms, important data integrity/security | standard + applicable items in `references/deep-checklist.md` (state transitions, concurrency/transactions, failures/recovery, security/trust boundaries, nonfunctional goals, migration) |

## design.md format
Default is one `docs/asterbraid/design/YYYY-MM-DD-HHMM-<task ID>.md` (called design.md here). At top: creation time, task ID, depth.
If it becomes long, split into e.g. `…-<task ID>-contracts.md` in the same folder and link from the main document.

```markdown
# <task ID> design (depth: standard)
## Requirements and scope
- Completion criteria to satisfy (verbatim), out of scope, unresolved items (user decision needed → manager)
## Decisions
| Decision | Adopted | Rejected alternatives and reasons |
## Architecture
- Responsibilities per module, dependency direction (who calls whom), owning module of shared contracts
## Contracts (implementer follows exactly)
- Function/API: name, inputs (type, required, defaults, range), outputs, errors (when, what), side effects, idempotency
- Data: fields, types, units, meaning of NULL, identifiers, invariants (things that must always be true)
## Failures and boundaries
- Behavior on invalid input, empty values, duplicates, external failures
## Task breakdown
| Task | Contract to implement | Assigned paths | Prerequisites | Test criteria |
## Acceptance test list
| Requirement | Input/situation | Expected result | Test name |
(At least one per requirement. Implementer converts to tests; design review checks it.)
```

## Rules
- Contracts must not describe only success paths. Without error/boundary behavior, each implementer builds differently.
- Settle contracts shared by multiple tasks before tasks depending on them. If code definitions must come first, propose them as prerequisite tasks.
- Do not state unmeasured performance figures as facts. Write required goals and measurement methods.
- Do not add unrequested abstractions or extension points. Do not leave contracts empty for speed.
- Do not decide matters for the user (product direction, breaking changes, new dependencies); report as questions.
- For tasks with UI, describe whether behavior promised by the screen matches the contract (avoid contracts different from the preview).

## Check before finishing
Are all important requirements linked to contracts/tests / do module responsibilities overlap / do contracts conflict /
is error behavior defined / would two implementers reading separately build the same thing / which decisions remain?

## Report (to manager)
Summary, note path, proposed task breakdown and dependencies (`--deps`), items needing user decisions.
