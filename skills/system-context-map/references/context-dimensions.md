# Context dimensions: what to extract, and the worker prompts

The map is only as useful as its thinnest section. This file lists, for each consumer,
what the model passes must add on top of the deterministic scout facts, and gives
the prompts to send to workers.

## What each consumer needs

| Need | Map fields | Typical source of evidence |
|---|---|---|
| **Implement a ticket** (jira-to-pr) | `domain.capabilities[].flow/files`, `domain.business_rules[].enforced_at`, `machines[].transitions[].writers`, `machines[].readers`, `machines[].invariants`, `units[].conventions`, `change_guide.*`, `architecture.layering_rules` | controllers/services, validators, policy classes, enums, DTOs, UI switches |
| **Write or maintain tests** | `machines[].testing.{state_setup, fixtures, coverage, suggested_tests, commands}`, `testing.{conventions, frameworks, commands, fixtures, test_map, gaps}` | test dirs, factories, conftest, base test classes, CI config, Testcontainers setup |
| **Debug production** | `machines[].observability.{logs, metrics, spans, errors, gaps}`, `machines[].debugging.{symptoms, queries, stuck_detectors, repair}`, `states[].max_dwell`, `findings[].detect_in_prod`, `operations.runbooks` | log statements (`logs.jsonl`), metric definitions, exception classes, scheduled jobs, docs/runbooks, migrations |
| **Add a feature** | `machines[].change_guide.{extension_points, add_state_checklist, add_transition_checklist, feature_flags, config, pitfalls}`, `change_guide.{how_to_add_feature, patterns, definition_of_done, review_checklist}`, `architecture.decisions` | transition tables/maps, enum files, registries, plugin points, config files, ADRs |
| **Understand the system** | `architecture.{summary, style, units[].responsibility, decisions, crosscutting}`, `domain.{summary, actors, glossary}`, `insights.*` | READMEs, docs, package structure, manifests, deployment files |

## Field-writing rules (keep the packs sharp)
- **invariants**: imperative rules that a coding agent can check: "Only X may write Y", "A is NULL iff state in (...)". Write two to five per important machine.
- **state_setup.recipe**: the shortest *existing* way to put a record into that state in a test (fixture/factory call, API sequence, SQL as a last resort), with the location.
- **suggested_tests**: Given/When/Then, with a `priority` (p0 for confirmed money/data findings), a `type`, and a `file_hint` that follows the repo's test layout.
- **observability.logs[].message**: copy the template *exactly* as written in code (with `{}`, `%s`, `${}` placeholders). `debug` matches real log lines against it.
- **debugging.queries**: runnable read-only SQL / LogQL / PromQL / KQL / Splunk, with placeholders such as `<order_id>`. Never write DML except under `repair`, and give it a risk.
- **states[].max_dwell**: the expected maximum time in a state (from timeouts, cron intervals or business rules). Stuck detectors are derived from it.
- **business_rules**: one atomic rule each; `kind`; `enforced_at` with every enforcement site; `configurable_by` when the rule is driven by config or a flag; `confidence`.
- **capabilities**: a user- or business-visible name (not a class name), `flow` as 3–8 numbered runtime steps across units, and `entrypoints` ids taken from the bootstrap.
- **conventions**: how code is actually written in this unit (layering, naming, where transitions live, error handling, how tests are structured). Each one must be observable in at least two places.
- **decisions**: inferred ADRs (`inferred: true`) with context, decision, consequences and evidence. Only include decisions that a change could violate.

## Slice worker prompt

> You are mapping slice **{slice}** (paths: {paths}) of commit {sha}. Read-only: do not edit any file.
> These deterministic facts are already known; do not re-derive them:
> unit/module ids {ids}; entrypoints {entrypoints subset with ids}; tables {tables}; topics {topics};
> test files/fixtures {tests subset}; log statements {logs subset}; state-signal hotspots {hotspots}.
> Read `references/detection-signals.md`, `references/bug-taxonomy.md` and `templates/fragment.example.json`.
>
> Produce ONE JSON fragment (schema `schemas/system-map.schema.json`, any subset of sections) containing:
> 1. `architecture.units[{id, responsibility, conventions, key_files}]` for this slice's unit(s), using the existing ids.
> 2. `architecture.entrypoints[{id, description, auth, machines}]` for the existing ids you inspected.
> 3. `domain.capabilities`, `domain.business_rules` (every rule you can see enforced, with `path:line`), and `domain.glossary` (business terms ↔ code names).
> 4. `machines[]`: every lifecycle in the slice (status fields, flag clusters, nullable timestamps, jobs, retries, leases, connections, UI flows, sagas). For each one, give the carriers, states (including reachable unnamed ones and `max_dwell`), transitions (every writer `path:line`, trigger, guard and `guard_enforcement`), readers, contracts, invariants, and
>    - `testing`: frameworks, commands, fixtures, state_setup per state, coverage per transition (read the tests), and suggested_tests;
>    - `observability`: the logs/metrics/spans/errors emitted on its transitions, plus gaps;
>    - `debugging`: symptoms a user or operator would report, read-only diagnostic queries, stuck_detectors, and repair steps (with risk);
>    - `change_guide`: extension_points, add_state_checklist, add_transition_checklist, flags/config, and pitfalls.
> 5. `findings[]` per the bug taxonomy, labelled confirmed, likely (name the unverified step) or smell, with an impact, a failing `sequence` (path:line per step), the smallest fix, a regression test, and a `detect_in_prod` query.
> 6. `unreviewed_candidates[]` for hotspots you could not trace, and `dismissed[]` for flag clusters that are not lifecycles (with a reason).
> 7. Optional: `operations.runbooks`, `insights.risks/tech_debt/open_questions`, `architecture.decisions/crosscutting/layering_rules`, and `testing.conventions`.
> Use machine ids `<context>.<entity>` (kebab-case). Cite only lines you have read. Return JSON only.

## Integrator prompt (after the merge)

> You have the merged map (`sysmap.py overview`, then `machine <id>` as needed) plus `scout.json`.
> Write one fragment that adds:
> - distributed machines (`kind: "distributed"`, `parts[]`, `contracts[]`), checked against `references/distributed-checks.md`;
> - `architecture.summary`, `style`, `quality_goals`, `constraints`, system-level `decisions`, and `dependencies[]` of type http/grpc/event/db_shared with evidence;
> - `domain.summary`, `actors`, and capabilities that cross units, with `flow`;
> - `change_guide.{how_to_add_feature, definition_of_done, patterns, pitfalls, review_checklist}`, all derived from the observed conventions;
> - `insights.{risks, tech_debt, recommendations, open_questions, decomposition.candidate_boundaries}`, each with evidence;
> - `fix_candidates[]` (Jira-ready: title, Given/When/Then acceptance criteria, risk, estimated files) for the confirmed money/data findings.
> Return JSON only.
