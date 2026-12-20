# Deep design checklist

For deep depth, write only applicable sections. If not applicable, one line "Not applicable: reason".

## Requirement traceability
- Functional/nonfunctional requirements, existing system contracts, domain invariants, user decisions, out of scope
- Which design element and test checks each major requirement

## Alternative comparison
- Comparison axes: implementation/design complexity, stability, maintainability, portability, security, failure isolation, testability, existing compatibility, change cost, external dependencies
- Reasons for acceptance and rejection. Unmeasured values are "Unmeasured"

## State and flow
- State transition table (allowed and prohibited transitions), event order, termination conditions, scope requiring determinism
- Handling out-of-order and duplicate inputs, time/space complexity

## Concurrency and transactions
- Shared state, lock scope, atomicity, transaction boundaries, races, duplicate requests, possible deadlocks
- Are invariants maintained when rerun after failure (idempotency, partial success)?

## Failure and recovery
- Invalid inputs, corrupted files, external service failures, timeouts, forced termination, partial writes, version mismatch
- Retry/backoff/rollback/compensation; explicitly mark unsupported recovery "Not supported"

## Security
- Trust boundaries, authentication/authorization, least privilege, input validation, file/path access, secrets, secure defaults, permissions on failure
- Are there APIs easy to misuse? How can rules be enforced in code rather than documents?

## Data
- Schema, field meaning/type/unit/range, meaning of NULL/empty values, identifiers, referential integrity, indexes
- Lifecycle, serialization, versions, migration, loss prevention, deletion policy

## Nonfunctional
- Performance/latency/memory goals and measurement methods, platform compatibility, observability (logs/metrics)

## Compatibility and migration
- Breaking APIs/data/configuration, phased transition, rollback feasibility. Breaking changes require user decision through manager

## Verification strategy
- Normal, boundary values, invalid input, state transitions, invariants, errors/recovery, concurrency, backward compatibility, integration/regression
- Record properties that must hold across the full input range as property-based test candidates (only libraries already available)
