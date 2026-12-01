# Bug taxonomy for state machines

Check each machine against every class below. A finding has five parts:
a **failing event sequence** with `path:line` per step, a **label**
(Confirmed / Likely / Smell), an **evidence method** (`static trace`,
`test read`, `test run`, `integration run`, `production evidence`), an
**impact** (money, data-integrity, security, user-visible, ops-only,
cosmetic), and **reachability** (normal use / edge / adversarial).

| # | Class (id) | Question to ask | Proof needed |
|---|---|---|---|
| 1 | `impossible_state` | Can two carriers disagree (`status=active` and `cancelled_at` set; `isLoading && isError`)? | a writer path that sets one carrier without the other |
| 2 | `stuck_state` | Is there a non-terminal state with no exit, or an exit only through an executor that may not run (a cron that is disabled, a callback that never comes, a manual runbook)? | list the exits; show that none fires on the failing path |
| 3 | `missing_transition` | Which events arrive in a state that has no handler (cancel during retry, refund before capture, a webhook for a deleted record)? | event source and a state where the handler is a no-op or throws |
| 4 | `illegal_transition` | Can a writer jump a step (shipped → pending) because writes are unguarded? | an unguarded writer plus a call path that reaches it |
| 5 | `check_then_act` | Is the read-check-write done without a lock, version, or conditional update? | non-atomic read and write; concurrent callers exist (HTTP, consumers > 1, replicas) |
| 6 | `double_apply` | Can retries, at-least-once delivery, a double click or a replay apply a side effect twice (charge, email, stock decrement)? | no idempotency key, dedup table or conditional state check before the side effect |
| 7 | `stale_result` | Can an async result or a late or out-of-order event overwrite newer state? | no request id, generation counter, sequence or version comparison |
| 8 | `incomplete_reset` | Do cancel/reset/close clear some carriers but not all, or leave timers, subscriptions or leases alive? | a diff between the fields set on entry and the fields cleared on exit |
| 9 | `retry_timer` | Is there a retry loop with no attempt limit, no terminal failure state, or one that is not stopped on teardown? Is there an expiry nobody enforces? | the loop/timer code; whether a max/terminal state exists |
| 10 | `error_path` | Does an exception between two writes leave a half-transition (status updated, event not sent; or event sent, DB rolled back)? | a dual write outside one transaction and no outbox |
| 11 | `stale_copy` | Does another service, cache, search index or client hold a mirror that drifts (enum missing a value, missed event, TTL)? | producer and consumer enums/handlers compared |
| 12 | `default_created_state` | Do DB defaults, bulk backfills, seeds or admin scripts create states or combinations the app never creates? | migration/script line plus app code that assumes otherwise |
| 13 | `orphan_transition` | Does a transition have no owner (an event nobody consumes, a state nobody leaves, a job only described in docs)? | producer with no consumer in scope, or a queue that only grows |
| 14 | `drifted_copies` | Is the same flow implemented twice with different transition sets? | side-by-side transition diff |
| 15 | `authz_by_state` | Does access control depend on a state that can be wrong (cancelled user keeps access, a trial restarted by a failed payment)? | an access check reading a carrier that can be stale or impossible |

## Labels
- **Confirmed**: every step of the failing sequence is traced in code. A complete static trace is sufficient.
- **Likely**: one step could not be verified (runtime config, broker semantics, a code path in another repo). Name that step.
- **Smell**: correct today only because of a convention, an ordering, or a guarantee held elsewhere. Name the contract it relies on.

## Ranking (highest first)
1. Reachable impossible/illegal state, or double-apply, with **money / data-integrity / security** impact.
2. User-visible stuck or wrong state reachable in normal use.
3. Distributed issues (ordering, dual writes, stale mirrors) with a plausible trigger.
4. Scattered writers with no demonstrated bug (Smell).
5. Cosmetic.

## Smallest fixes (suggest; do not apply unless asked)
- Parallel flags → one enum / tagged union / sum type.
- Scattered writers → one transition function or table that owns every write, plus a `canTransition(from, to)` check.
- Races on persisted state → conditional update (`UPDATE … SET status='b' WHERE id=? AND status='a'`, then check the affected rows), an optimistic version column, or `SELECT … FOR UPDATE`.
- Double-apply → an idempotency key or processed-message table in the same transaction as the state change.
- Dual write → transactional outbox / CDC.
- Stale async → request id, generation counter, AbortController, or event sequence/version comparison.
- Loops/timers → one owner, an attempt limit, a terminal error state, and stop on teardown.
- Impossible stored rows → a query that finds them, a read-path mapping, and a separate data migration.
- Statechart library (XState, Spring State Machine, Temporal …) only for hierarchy, parallel regions, or long-running timers, or when the repo already uses one.

Describe the regression test that **replays the failing sequence** for every
Confirmed/Likely finding.
