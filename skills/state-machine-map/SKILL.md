---
name: state-machine-map
description: >
  Find every implicit (and explicit) state machine in a large monolith or a
  microservices estate - status fields, boolean-flag clusters, nullable
  timestamps, retry/lease/job lifecycles, sagas, event-driven status mirrors,
  workflow engines - and write a versioned, machine-readable STATE MACHINE MAP
  (JSON + Markdown + Mermaid) that other skills such as jira-to-pr, code-review,
  planning or test generation load as context. Use when asked to "find all of
  the implicit state machines in my app", map lifecycles/workflows/statuses,
  audit for stuck, impossible or racy states, build a domain/workflow context
  map, or refresh that map after code changes. Read-only unless asked to fix.
---

# State Machine Map

An **implicit state machine** is a lifecycle that the code enforces by
convention rather than by structure. Its states and transitions are spread
across fields, flags, timestamps, handlers, jobs, events and services, and no
single place declares them, so nobody checks that every state can be left,
that every transition has one owner, or that two writers cannot race.

This skill does two jobs:

1. **Audit**: find the machines and the defects in them (stuck, impossible,
   racy, or drifted states).
2. **Map**: write a durable context artifact
   (`docs/state-machines/state-machine-map.json` and friends) that later agents
   can query by ticket keywords, file paths, entity names or events.
   Example: "PROJ-123 touches refunds, so which machines, invariants, writers
   and tests are involved?"

Ground rules:
- **Read-only.** Do not edit source code, create tickets or post comments
  unless the user explicitly asks. Only files under the output directory
  are written.
- **Evidence or it didn't happen.** Every state, transition and finding cites
  `path:line`, pinned to the audited commit SHA.
- **Finding a machine is not the same as finding a bug.** Record the
  machine anyway; that is what the map is for. Label defects separately.
- **Deterministic first, LLM second.** Use `scripts/scout.py` and grep for
  the mechanical harvesting. Spend model reasoning on interpretation, joining
  the pieces, and verification.

Reference files (read when the step says to):
- `references/detection-signals.md`: signals and grep patterns per stack (Java/Spring, .NET, Node/TS, Python, Go, Ruby, SQL, messaging, workflow engines, frontend).
- `references/bug-taxonomy.md`: the defect classes to check and how to prove each.
- `references/distributed-checks.md`: cross-service checks (events, sagas, outbox, idempotency, ordering, mirrors).
- `schemas/state-machine-map.schema.json`: the output contract. Follow it exactly.
- `templates/machine.md`, `templates/index.md`: Markdown layouts.
- `templates/consumer-snippet.md`: how jira-to-pr and other skills load the map.

---

## 0. Parse the request and choose a mode

| User says | Mode | Output |
|---|---|---|
| "find all implicit state machines", "audit state", "map lifecycles" | `full` | full map plus findings |
| "only service X / module Y / path Z" | `scoped` | map for that scope, merged into the existing map if one exists |
| "refresh / update the map", or the map exists and is older than HEAD | `incremental` | re-analyse only machines whose files changed since `map.meta.commit` |
| "review this PR/diff for state bugs" | `diff` | findings limited to what the diff makes worse; map unchanged unless asked |
| "fix / convert machine M" | out of scope | finish the audit, then stop and ask (see §9) |

Default output dir: `docs/state-machines/`. Honour a user-given path, or the
repo's existing docs location.

If the scope is ambiguous in a huge estate (for example 40 services and no
focus), do not ask; run `full` with the prioritisation in §2. State the
coverage at the end.

## 1. Scout the estate (deterministic, cheap, no source reading)

Run the scout script. It parses no code: it detects deployable units, stacks and
messaging/persistence infrastructure, and harvests candidate signal hits.

```bash
python3 -I "<skill_dir>/scripts/scout.py" --root . --out docs/state-machines/.work
# multi-repo estate: pass several roots
python3 -I "<skill_dir>/scripts/scout.py" --root ../orders-svc --root ../payments-svc --out docs/state-machines/.work
```

It writes:
- `.work/units.json`: deployable units / services / modules (build files, Dockerfiles, helm charts, k8s manifests) with stack, size and path.
- `.work/signals.jsonl`: one line per signal hit `{unit, file, line, kind, text}`.
- `.work/hotspots.json`: files and units ranked by the density of distinct signal kinds. Two or more kinds meeting in one file is the strongest predictor.
- `.work/messaging.json`: topics/queues/exchanges/event names, with producer and consumer files.

If Python is unavailable, reproduce the same harvest with `rg` using the
patterns in `references/detection-signals.md`.

Also read cheaply (do not read whole source trees):
- architecture docs, ADRs, `AGENTS.md`/`CLAUDE.md`, README files
- DB migrations / schema files (columns named `status`, `state`, `phase`, `step`, `*_at`, `is_*`, `has_*`, enum types, CHECK constraints, triggers, defaults)
- API specs (OpenAPI/AsyncAPI/proto/GraphQL): enums in payloads are often the public face of a machine
- workflow definitions: Temporal, Camunda/BPMN, Step Functions ASL, Airflow DAGs, Spring State Machine, Symfony Workflow, AASM, XState, django-fsm, transitions, Stateless (.NET), looplab/fsm

## 2. Plan the fan-out

Partition the work so that each worker reads a bounded, coherent slice:

- **Microservices:** one slice per service (unit). Shared libraries become their own slice.
- **Monolith:** one slice per bounded context or top-level module (package, namespace, app). If the monolith has no modules, cluster by the tables/entities that hotspot files share, then split each cluster to about 150 source files or fewer.
- Order the slices by: user-facing money/data flows first (payments, orders, billing, auth, provisioning, compliance), then hotspot density, then everything else.

Write the plan to `.work/plan.json` (`[{slice, paths, reason, status}]`). This
makes long runs resumable: on restart, skip slices whose status is `done`.

If you can spawn subagents (Agent/Task tool), dispatch **one subagent per
slice in parallel**, about 4–8 at a time. Give each one the slice prompt in
§3, the slice's signal hits, and the schema. Otherwise process the slices
sequentially yourself, checkpointing after each one.

## 3. Per-slice extraction (the worker prompt)

Send this to each slice worker, filled in:

> You are auditing slice **{slice}** (paths: {paths}) of commit {sha} for
> state machines. You are read-only. Candidate signal hits: {hits}.
> Messaging facts: {messaging subset}. Read `references/detection-signals.md`
> and `references/bug-taxonomy.md` first.
>
> 1. Treat a unit (entity, aggregate, component, job, connection, session,
>    workflow) as a candidate when two or more signals meet there, or when one
>    signal comes with a concrete reachable failure. Search by meaning as well
>    as pattern: a lifecycle can live in the presence of rows, locks, files,
>    cache keys or Redis TTLs.
> 2. For each machine, reconstruct:
>    - **state carrier(s)**: the fields/columns/keys/flags that together encode the state, and where they are stored (DB table.column, in-memory, cache, URL, client).
>    - **states**: the real ones, named. Include states the code never names but that are reachable (for example `paid_at != null AND status='pending'`).
>    - **transitions**: from → to, trigger (API endpoint, event/topic, job/cron, UI action, timer, admin script, migration/backfill), guard, side effects, and *every* writer `path:line`.
>    - **entry/terminal states**, and what creates the record (including DB defaults and bulk stamps).
>    - **external contracts**: events emitted or consumed per transition, API fields exposing the state, other services that mirror it.
>    - **tests** that exercise transitions (`path`), and transitions without tests.
> 3. Check every machine against the bug taxonomy. Label each finding
>    **Confirmed** (every step traced in code), **Likely** (name the
>    unverified step), or **Smell** (correct today only because of a named
>    convention). Give impact: money, data-integrity, user-visible,
>    ops-only, or cosmetic.
> 4. Return JSON fragments that conform to `machines[]` and `findings[]` in
>    the schema, plus `unreviewed_candidates[]` (signal hits you did not
>    trace, with the reason). Do not return prose.

Validate each fragment against the schema before merging it. Re-ask the
worker once if the fragment is invalid.

## 4. Cross-service / cross-module correlation (the step single-pass prompts miss)

After all slices return, act as the integrator:

1. **Join machines that are one lifecycle.** Use the event/topic names, shared
   IDs (order_id …), API calls and mirrored enums. Payment-service
   `PaymentStatus` plus order-service `order.payment_status` plus the
   `payment.captured` topic make up one distributed machine with local
   projections. Record it as `kind: "distributed"` with `parts[]` that point
   to the local machine IDs.
2. Run `references/distributed-checks.md` on every distributed machine:
   out-of-order/duplicate events, missing idempotency keys, dual writes
   without an outbox, compensations that are missing or not idempotent,
   timeouts with no owner, DLQ messages that never return, stale mirrors,
   enum drift between producer and consumer, and versioning of event schemas.
3. **Find the orphans.** These are events produced that nobody consumes,
   events consumed that nobody produces in scope (mark them `external`),
   states with no exit, and transitions whose only executor is a manual
   runbook or admin script.
4. **Detect duplicated flows.** The same lifecycle copied into several
   services/modules and drifted. Group them and diff their transition sets.

## 5. Verify (cut the false positives)

For every Confirmed/Likely finding, re-open the cited lines and replay the
failing sequence step by step. Downgrade or drop the finding if:
- a guard exists that the worker missed (DB constraint, unique index, optimistic lock/version column, `SELECT … FOR UPDATE`, conditional `UPDATE … WHERE status=…`, idempotency table, framework guarantee);
- the "independent booleans" really are independent (not every flag cluster is a machine; record a one-line rationale);
- the path is dead code (feature flag permanently off, unreachable route).

Record how many findings were dropped and why. Never inflate the count.

## 6. Write the map

Write these files to the output dir (create it if needed):

```
docs/state-machines/
├── state-machine-map.json     # canonical, schema-valid; THE context artifact
├── index.md                   # human overview (templates/index.md)
├── machines/<machine-id>.md   # one per machine (templates/machine.md) with Mermaid
├── findings.md                # ranked defects
├── lookup.json                # inverted index: keyword|file|table|topic|endpoint -> machine ids
└── .work/                     # scout output, plan, raw fragments (gitignore-able)
```

Rules:
- `machine.id` is stable kebab-case `<context>.<entity>` (for example `billing.invoice`, `orders.order-fulfilment`), so IDs survive refreshes and Jira text can refer to them.
- `meta`: commit SHA, branch, timestamp, scope, mode, coverage stats, and the tool versions used.
- Mermaid: `stateDiagram-v2`, at most about 12 states (split nested machines), with bad states marked by `classDef bad`. Use a `sequenceDiagram` for a race or a cross-service flow.
- `lookup.json` is built mechanically from the map. Index the following:
  - entity, table, column, enum and state names (with snake/camel/kebab and plural variants)
  - business synonyms found in code comments and docs (for example "chargeback" → `payments.dispute`)
  - every writer file, endpoint, topic and job
- Run `python3 -I <skill_dir>/scripts/validate_map.py docs/state-machines/state-machine-map.json` and fix any errors. It validates the schema and builds or refreshes `lookup.json`.

## 7. Incremental refresh mode

1. Read `meta.commit` from the existing map, then run `git diff --name-only <commit>..HEAD`.
2. A machine is stale if any of its `files[]`/writers changed, or if a changed file has new signal hits (re-run the scout on the changed files only).
3. Re-run §3–§5 only for the stale machines, plus any new candidates. Keep unchanged machines byte-identical.
4. Update `meta`, and append to `meta.history[]` with what changed.

## 8. Report back to the user (chat)

Keep the chat output short. The detail lives in the files.
1. One sentence: N machines (x distributed), M findings (c Confirmed / l Likely / s Smell), and the coverage %.
2. A table of the top findings (rank, `path:line`, machine, problem, label, impact).
3. What was **not** covered: slices skipped, unreviewed candidates count, and runtime checks not done.
4. The paths of the written artifacts, and a reminder of how to feed them to other skills (`templates/consumer-snippet.md`).

## 9. Fix gate

This skill audits and maps. If the user asks for fixes:
- If they named the machines, convert one machine per commit. First pin the current behaviour with characterisation tests. Then choose the lightest explicit form: an enum or tagged union, a single transition function/table, a DB CHECK constraint or conditional update, and a statechart library only when there is hierarchy, parallel regions or timers. Handle the rows already stored in impossible states, and keep external contracts unchanged unless the user approves a change.
- If they did not name any, stop and ask which machines to convert. Offer the ranked list.
- Each fix becomes a Jira-sized unit. Emit a `fix_candidates[]` entry per machine (title, scope, acceptance criteria, risk), so the user can create tickets that jira-to-pr can implement.

## Anti-patterns (do not)
- Do not paste the one-liner and trust a single pass on a 10k-file repo. Partition, fan out, join, verify.
- Do not report "about 70 machines" with no locations. Every item needs `path:line` and a status.
- Do not treat every pair of booleans as a machine. Do not skip machines because they have no bug: the map needs them.
- Do not stop at service boundaries. The worst bugs are in the joins (§4).
- Do not ignore non-code writers: migrations/backfills, cron, admin scripts, DB triggers, ops runbooks, and manual SQL in docs.
