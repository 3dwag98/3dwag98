# Prompt variants (copy-paste, no skill install needed)

Use the skill when you can: it adds deterministic scouting, a schema, packs, MCP and the HTML report.
These prompts are for tools without skills, or for a quick run.

---

## P0: The original one-liner (Steve Ruiz, Oct 2026)
```
find all of the implicit state machines in my app
```
A good first survey on a small repo. On a large repo it returns an unverified inventory with no
locations (Stately measured about 31% recall against maintainers' fixes, versus about 48% for a structured skill).

## P1: State-machine audit with evidence (single repo)
```
Audit this codebase for implicit state machines: lifecycles whose states and transitions are encoded indirectly
through status fields, boolean flags, nullable timestamps, retry counters/leases, timers, async callbacks or
events, with no single place that declares them.
For each machine: (1) state carriers with path:line; (2) real states, including reachable unnamed ones, and every
transition from -> to, with its trigger, guard (and how it is enforced) and every writer path:line; (3) readers that
branch on the state; (4) reachable impossible states, stuck states, missing transitions, races (check-then-act,
double-apply, stale results), incomplete resets, and retry/timer loops without a terminal state; (5) label each finding
Confirmed / Likely (name the unverified step) / Smell, with impact money / data-integrity / security /
user-visible / ops-only; (6) a Mermaid stateDiagram-v2 with the bad states marked; (7) invariants that any change must keep.
Rank by real bug risk. Read-only. End with what you did not cover.
```

## P2: Large monolith or legacy codebase, one context map plus one document
```
Goal: a SYSTEM CONTEXT MAP that agents (jira-to-pr, test writers, debuggers) and humans use. Read-only except for docs/system-map/.
Phase 1 (mechanical, no deep reading): from build files and the package structure, list units and modules, the tech
stack (with evidence), entrypoints (routes, consumers, jobs, CLI), tables/ORM models, topics/queues, test frameworks,
fixtures and commands, env vars and flags, metric and log names, the import graph between modules, and git churn per file.
Rank the hotspots where 2+ state signals meet (status writes, flag clusters, *_at timestamps, retries/leases, timers,
listeners).
Phase 2 (one subagent per module, in parallel): for each module add the unit responsibility and conventions,
capabilities (business-visible features, with runtime flow steps), business rules (atomic, each with enforced_at
path:line), glossary terms (business word <-> code name), and every state machine with: carriers, states (max_dwell),
transitions (all writers, guards), readers, contracts, invariants, testing (state setup recipe per state, fixtures,
coverage per transition, suggested Given/When/Then tests), observability (exact log templates, metrics, spans, errors,
gaps), debugging (symptoms, read-only diagnostic queries, stuck detectors, repair steps with risk) and change guide
(extension points, add-state/transition checklists, flags/config, pitfalls). Findings use the labels above.
Phase 3 (integrate): cross-module writers, duplicated flows, architecture summary/style/decisions (inferred ADRs),
crosscutting concerns, layering rules, how-to-add-a-feature, definition of done, risks/tech debt/open questions.
Phase 4 (verify): replay every Confirmed/Likely finding; drop the ones where a lock, conditional update, constraint or
idempotency check exists; report the count.
Phase 5 (write): docs/system-map/system-map.json (machine-readable, stable ids) plus ONE self-contained HTML document
with these sections: overview, architecture (context diagram, building blocks, stack, crosscutting, decisions,
deployment, commands), domain (capabilities, rules, glossary), data & integration (table ownership, messaging,
API catalogue, external systems), state machines, findings, testing, operations & debugging, change guide, insights
(hotspots, coupling, decomposition order), coverage & provenance. No external scripts or CDNs.
```

## P3: Microservices estate (distributed lifecycles)
```
Map these services: <list>. One subagent per service does P2 phase 2. Then integrate ACROSS services:
join local machines into distributed lifecycles (shared topics, ids, mirrored enums, HTTP/gRPC calls, sagas);
mark the owner, projections, executors and external parts; check single-writer ownership, dual writes without
outbox/CDC, idempotent consumers, ordering (partition key, version checks), enum drift, schema evolution, timeouts
with no owner, compensations, DLQ replay, webhook status mapping, stale caches used for authorization, and batch/cron
writers that bypass guards. Draw the dependency graph between services (sync vs event) and list orphan topics.
Write the same artifacts as P2.
```

## P4: Ticket context for jira-to-pr (with the map present)
```
Before planning <KEY>, call MCP sysmap_ticket_context (or: python3 -I <SKILL_DIR>/scripts/sysmap.py ticket --text "<summary + description + AC>").
Treat invariants, business rules, layering rules and conventions as constraints. Route state writes through the listed
writers. If adding a state/transition/event, update every listed reader and consumer, follow the add-state checklist,
use sysmap_test_context for the tests, and add a "System context" section to the PR.
```

## P5: Test creation for a machine
```
Call sysmap_test_context(target="<machine id>"). For every uncovered/partial transition: use the state_setup recipe,
trigger it, and assert the target state, events and invariants, and that the guard rejects illegal source states. Write the p0
regression tests for confirmed findings (mark them expected-to-fail if the fix is out of scope). Follow testing.conventions.
```

## P6: Production incident
```
Call sysmap_debug_context(text="<incident + exact log lines + error + entity ids>"). Run the read-only diagnostic queries and
stuck detectors, identify the entity's real state, find which executor should have moved it and whether it ran, match the
sequence against the likely findings, check recent_changes, and propose a fix plus a regression test. No repair without approval.
```

## P7: PR / diff review for state bugs
```
git diff --name-only main... | sysmap.py files -   (or sysmap_files_context). For every changed line that reads or writes a
state carrier, trigger, consumer/producer or guard: does it bypass the transition point, add an unhandled state/event,
create an impossible combination, a race, a double-apply or a stuck state, or break an invariant? Report only what
the diff makes worse, as event sequences with path:line.
```

## P8: Incremental refresh (CI nightly / post-merge)
```
git diff --name-only <meta.repos[0].commit>..HEAD; re-scout only those files; re-analyse the machines whose files changed,
plus new hotspots; verify; merge; append meta.history; finalize; re-render the HTML. Report the machines that were added,
changed or removed, and any new findings.
```
