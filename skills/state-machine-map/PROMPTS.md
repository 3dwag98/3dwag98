# Prompt variants (copy-paste, no skill install needed)

All variants assume a coding agent with repo access. Use the skill when you
can. These are for tools without skills, or for a quick run.

---

## P0: The original one-liner (Steve Ruiz, Oct 2026)
```
find all of the implicit state machines in my app
```
This is a good first survey on a small repo. On a large repo it returns an
unverified inventory with no locations (Stately measured about 31% recall
against maintainers' fixes, versus about 48% for a structured skill).

## P1: Audit with evidence (single repo, up to about 1–2k files)
```
Audit this codebase for implicit state machines: lifecycles whose states and
transitions are encoded indirectly through status fields, boolean flags,
nullable timestamps, retry counters/leases, timers, async callbacks or events,
with no single place that declares them.

For each machine:
1. Name it; list the state carriers (fields/columns/flags) with path:line.
2. List the real states (including reachable unnamed ones) and every
   transition: from -> to, trigger, guard, and every writer path:line.
3. List reachable impossible/contradictory states, stuck states, missing
   transitions, races (check-then-act, double-apply, stale async result),
   incomplete resets, and retry/timer loops without a terminal state.
4. Label each finding Confirmed (fully traced), Likely (name the unverified
   step) or Smell (correct only by convention; name it). Give impact:
   money / data-integrity / security / user-visible / ops-only / cosmetic.
5. Draw a Mermaid stateDiagram-v2 per machine, with the bad states marked.
6. Rank by real bug risk. Say whether an explicit machine (enum + single
   transition function / conditional update) would help or if it is fine as is.
Read-only: do not modify code. Concrete issues before theoretical ones.
End with what you did NOT cover.
```

## P2: Large monolith (fan-out plus a durable map)
```
Goal: build a STATE MACHINE MAP of this monolith that other agents will load
as context. Read-only except for docs/state-machines/.

Phase 1 (mechanical, do not read source yet): list modules/bounded contexts
from build files and the package structure; grep for state signals (status/
state/phase fields and enums, setStatus/UPDATE ... SET status, is_*/has_*
flags, *_at timestamps, retry/attempt/lease/lock columns, @Scheduled/cron,
listeners/consumers/publishers, select_for_update/@Version, workflow
libraries, migrations adding status columns or defaults). Rank the files where
2+ signal kinds meet. Write docs/state-machines/.work/plan.json with one
slice per module (max ~150 files each), money/data flows first.

Phase 2 (one subagent per slice, in parallel; checkpoint each to .work/):
for each slice, reconstruct every machine (carriers, states, transitions with
every writer path:line, triggers, guards and how they are enforced, emitted
events, tests) and check it for: impossible, stuck, missing/illegal
transition, check-then-act, double-apply, stale result, incomplete reset,
retry/timer, half-applied error path, stale copy, DB-default/backfill-created
states, orphan transitions, drifted copies, authz-by-state.
Label Confirmed/Likely/Smell.

Phase 3 (integrate): merge machines that share entities/tables across
modules; find duplicated flows; find writers outside the module that owns the
entity (other modules, cron, admin scripts, migrations, DB triggers).

Phase 4 (verify): re-open every Confirmed/Likely finding and replay it; drop
any finding where a lock, conditional update, constraint or idempotency check
exists. Report how many were dropped.

Phase 5 (write): docs/state-machines/state-machine-map.json (stable ids like
<context>.<entity>; machines[], findings[], unreviewed_candidates[],
meta{commit, coverage}), index.md, machines/<id>.md with Mermaid,
findings.md, lookup.json (term/file/table/topic/endpoint -> machine ids).
Each machine gets "invariants": rules any future change must preserve.
```

## P3: Microservices estate (distributed lifecycles)
```
Map the state machines across these services: <list repos/paths>.
Treat each service as a slice (parallel subagents). Per service, do what P2's
Phase 2 does. Then integrate ACROSS services:
- Join local machines into distributed lifecycles using topic/queue names,
  shared ids (order_id...), mirrored enums, HTTP/gRPC calls and saga/workflow
  definitions. Mark the owner (source of truth), projections (mirrors/caches/
  read models), executors (consumers, jobs, sagas) and external parts.
- For each distributed lifecycle check: single writer/ownership; dual write
  without outbox/CDC; at-least-once delivery without idempotent consumers;
  ordering (partition key, version/sequence check); enum drift between
  producer and consumer (unknown values); event schema evolution; timeouts
  with no owner (stuck awaiting_*); missing or non-idempotent compensations;
  DLQ with no safe replay; webhook/3rd-party status mapping gaps; stale caches
  used for authorization; batch/cron/backfill writers that bypass guards.
- Draw a sequenceDiagram for the happy path and for each race.
- List events produced without consumers and consumed without producers in
  scope (mark external).
Write the same artifact set as P2, with kind="distributed" machines that hold
parts[] and contracts[].
```

## P4: PR / diff review for state bugs
```
Using docs/state-machines/state-machine-map.json (if present), review this
diff for state-machine regressions only. For each changed line that reads or
writes a state carrier, a transition trigger, a consumer/producer or a guard:
- does it add a writer that bypasses the machine's transition point/guard?
- does it add a state or event that some reader/consumer/mirror does not handle?
- does it create a reachable impossible combination, a race, a double-apply,
  or a stuck state?
- does it violate any listed invariant?
Report only what the diff makes worse. Give each finding as a failing event
sequence with path:line per step. Labels: Confirmed/Likely/Smell.
```

## P5: Jira-ticket context lookup (before implementing)
```
Before planning ticket <KEY>, run:
python3 -I .claude/skills/state-machine-map/scripts/query_map.py \
  --map docs/state-machines/state-machine-map.json --text "<summary + description + AC>"
Treat the listed invariants as constraints. Route state writes through the
listed writers. If the ticket adds a state/transition/event, update all
readers and consumers listed, add a test per touched transition, and add a
"State machines touched" section to the PR.
```

## P6: Incremental refresh (CI nightly / post-merge)
```
Refresh docs/state-machines/ for changes since meta.commit:
git diff --name-only <meta.commit>..HEAD -> re-scout only those files ->
re-analyse machines whose files/writers changed plus new candidates -> verify
-> update the map, keeping unchanged machines byte-identical -> append
meta.history. Run validate_map.py. Report the machines that were added,
changed or removed, and any new findings.
```
