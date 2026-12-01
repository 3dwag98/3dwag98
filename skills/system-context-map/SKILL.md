---
name: system-context-map
description: >
  Build a rich, evidence-backed SYSTEM CONTEXT MAP of a large monolith, legacy codebase or
  microservices estate. It covers architecture (C4/arc42), the functional domain (capabilities,
  business rules, glossary), every implicit and explicit state machine with its bugs, the test
  landscape, operations/debugging playbooks and a change guide. It writes the map as JSON plus a
  single offline HTML report, and serves it to other agents (jira-to-pr, test generation,
  production debugging, feature work) through a CLI and a local MCP server. Use when asked to
  "find all of the implicit state machines in my app", map, document or reverse-engineer a
  codebase, produce one architecture/functional document, build context for jira-to-pr or other
  agents, or refresh that map. Read-only on source code. Runs locally with the Python standard
  library only.
---

# System Context Map

This skill turns a codebase into **one durable context artifact** that both humans and agents use:

| Consumer | What it gets (pack) | How |
|---|---|---|
| jira-to-pr / implementation agents | capabilities, business rules, machines (writers, readers, invariants), entrypoints, files likely to change, blast radius, tests to add, definition of done | `sysmap.py ticket` / MCP `sysmap_ticket_context` |
| Test creation and maintenance | transition coverage matrix, state-setup recipes, fixtures, conventions, commands, prioritized Given/When/Then tests incl. regression tests for findings | `sysmap.py tests` / `sysmap_test_context` |
| Production debugging | symptom/log/error → machines, matched log templates, likely causes, SQL/log queries, stuck detectors, async executors, runbooks, repair steps, recent changes | `sysmap.py debug` / `sysmap_debug_context` |
| New features | extension points, add-state/transition checklists, patterns, layering rules, contracts to review, flags, blast radius, test plan | `sysmap.py feature` / `sysmap_feature_context` |
| Humans | one offline HTML document (arc42 + C4 + functional view + state machines + quality + ops + insights) | `render_html.py` → `system-map.html` |

Ground rules:
- **Read-only on source.** Write only under the output dir (default `docs/system-map/`). Create no tickets, comments or commits unless asked.
- **Evidence or it didn't happen.** Every state, transition, rule, finding and decision cites `path:line` (or a manifest path), pinned to the commit in `meta.repos`.
- **Deterministic first, model second.** The scripts harvest structure: units, stack, entrypoints, tables, topics, tests, config, logs, metrics, import graph, git churn and state-machine signals. Spend model reasoning only on meaning: responsibilities, capabilities, rules, machines, bugs and guidance. Never ask the model for something a script already produced.
- **Finding a machine is not the same as finding a bug.** Map every lifecycle; label defects separately (Confirmed / Likely / Smell).
- **Local and offline.** Python 3.9+ stdlib only. No network calls, no CDN in the HTML, no GitHub dependency. `jsonschema` is optional and only adds full schema validation.

`SKILL_DIR` below is the directory that contains this file. Scripts:
`scripts/scout.py`, `scripts/sysmap.py`, `scripts/render_html.py`, `scripts/mcp_server.py`, with the shared library `scripts/smap_core.py`.
References: `references/context-dimensions.md` (what to extract, worker prompts), `references/detection-signals.md`,
`references/bug-taxonomy.md`, `references/distributed-checks.md`, `references/document-structure.md`, `schemas/system-map.schema.json`,
`templates/fragment.example.json`, `templates/consumer-snippet.md`, `examples/sample-map.json` (a complete example; read it once to see the target richness).

---

## 0. Modes

| Request | Mode |
|---|---|
| "map / document / find implicit state machines / build context" | `full` (all phases) |
| "only service X / module Y" | `scoped`: `--only` on the scout; merge into the existing map |
| "refresh / update the map", or the map is older than HEAD | `incremental` (§8) |
| "quick structural map / no deep analysis" | `bootstrap`: phases 1, 2 and 7 only (deterministic, minutes, zero model tokens) |
| "review this diff for state bugs / impact" | `diff`: `sysmap.py files` on the diff, then the bug taxonomy on changed writers |
| "fix / convert machine M" | out of scope until the audit is done; see §9 |

Optional steering: `system-map.config.json` at the repo root (see `templates/system-map.config.example.json`), with `title`, `notes`, `only`, `exclude`, `focus`, `link`. It works like DeepWiki's `wiki.json`: use it on huge repos to prioritise areas and exclude noise.

## 1. Scout (deterministic, no source reading by the model)

```bash
OUT=docs/system-map
python3 -I "$SKILL_DIR/scripts/scout.py" --root . --out $OUT/.work [--config system-map.config.json]
# multi-repo estate:  --root ../orders --root ../payments ...      monolith subset:  --only src/billing
```
Read `$OUT/.work/summary.txt` (not the whole JSON). `scout.json` contains:
- units and modules
- tech stack with evidence
- entrypoints: HTTP, gRPC, GraphQL, consumers, jobs, CLI
- tables / ORM models
- messaging producers and consumers
- tests: frameworks, fixtures, and a test→source map
- env/config and feature flags
- metrics, spans, error classes and codes
- external hosts
- infra: Docker, compose, k8s, CI, terraform
- canonical commands
- module dependency graph and cycles, plus a PageRank "start here" list
- git churn and co-change
- state-machine signal hotspots

`signals.jsonl` and `logs.jsonl` are streams you grep on demand.

## 2. Bootstrap the map skeleton

```bash
python3 -I "$SKILL_DIR/scripts/sysmap.py" bootstrap --scout $OUT/.work/scout.json --out $OUT/system-map.json [--config system-map.config.json]
```
This turns every deterministic fact into schema-shaped sections. Model passes then **enrich** this file through fragments; they never rewrite it.

## 3. Plan the fan-out

Partition so that each worker reads a bounded, coherent slice:
- **Microservices:** one slice per unit, with shared libraries as their own slices.
- **Monolith:** one slice per module (`architecture.modules`). Split large modules to about 150 source files or fewer, clustering by import edges and shared tables (`scout.json → graph.module_edges`, `tables`).
- **Order:** `meta.notes`/`focus` first, then money/data/auth flows, then hotspot density × churn, then the rest.

Write `$OUT/.work/plan.json`: `[{slice, paths, hotspots, entrypoints, tables, topics, status}]`. Skip slices marked `done` on resume.
With subagents (Agent/Task tool), run **4–8 slice workers in parallel**. Otherwise process slices sequentially and checkpoint after each one.

## 4. Slice workers (model passes)

Give each worker:
- the slice prompt from `references/context-dimensions.md` §"Slice worker prompt", filled with the slice's scout facts (hotspots, entrypoints, tables, topics, tests, logs subset);
- `references/detection-signals.md` and `references/bug-taxonomy.md`;
- `templates/fragment.example.json` as the output shape.

Each worker returns **one JSON fragment** (`$OUT/.work/fragments/<slice>.json`) that may contain any subset of the map sections:
- `architecture.units[]`: the unit's `responsibility`, `conventions`, `key_files`. Ids must match the bootstrap ids.
- `architecture.entrypoints[]`: add `description`, `auth` and `machines` to existing ids. Never invent ids for scout-found entrypoints.
- `architecture.decisions[]` (inferred ADRs), `crosscutting[]`, `layering_rules[]`, and `external_systems[].purpose`.
- `domain.capabilities[]`, `domain.business_rules[]` (BR-ids with `enforced_at` `path:line`), and `domain.glossary[]` (term, definition, synonyms, code_names).
- `machines[]`: every lifecycle, with carriers, states, transitions (all writers), readers, contracts and invariants, **plus** `testing`, `observability`, `debugging` and `change_guide`.
- `findings[]` (bug taxonomy, with labels), `unreviewed_candidates[]` and `dismissed[]`.
- `testing.conventions`, `testing.fixtures` purposes, `operations.runbooks`, and `insights.risks/tech_debt/open_questions`.

Validate each fragment by merging it into a scratch copy (`sysmap.py --map <copy> merge <fragment>` then `validate`). If it is invalid, re-ask the worker once.

## 5. Integrate across slices

```bash
python3 -I "$SKILL_DIR/scripts/sysmap.py" --map $OUT/system-map.json merge "$OUT/.work/fragments/*.json"
```
Merging renumbers finding ids and dedupes by id or name. Then, as the integrator, write one more fragment for:
1. **Distributed lifecycles:** join machines that are one lifecycle (shared topics, ids, mirrored enums, sync calls) into `kind: "distributed"` machines with `parts[]`. Run `references/distributed-checks.md` on each.
2. **Cross-module writers:** a table or status written from outside its owning unit or module, by cron, admin scripts, migrations or triggers.
3. **Architecture summary:** `architecture.summary`, `style`, `quality_goals`, `constraints`, and system-level `decisions`.
4. **Domain summary:** `domain.summary`, `actors`, and capabilities that span units, with numbered `flow` steps (the arc42 runtime view).
5. **Change guide:** `change_guide.how_to_add_feature`, `definition_of_done`, `patterns`, `pitfalls` and `review_checklist`, derived from the actual conventions.
6. **Insights:** `risks`, `tech_debt`, `recommendations`, `open_questions` and `decomposition.candidate_boundaries`.

## 6. Verify (cut false positives)

Re-open the cited lines for every Confirmed or Likely finding, and replay the sequence. Drop or downgrade a finding when a guard exists: a lock, a conditional update, a version column, a constraint, an idempotency table, or a framework guarantee. Spot-check 10% of business rules and of `state_setup` recipes. Record `meta.coverage.findings_dropped_in_verification` and add the sections you enriched to `meta.coverage.enriched`.

## 7. Finalize, validate and render

```bash
python3 -I "$SKILL_DIR/scripts/sysmap.py" --map $OUT/system-map.json finalize     # links, coverage, risk scores, lookup.json, validation
python3 -I "$SKILL_DIR/scripts/sysmap.py" --map $OUT/system-map.json render-md    # index.md, machines/*.md, findings.md
python3 -I "$SKILL_DIR/scripts/render_html.py" --map $OUT/system-map.json [--link "vscode://file/$PWD/{path}:{line}"]
```
Fix every error that `finalize` reports. Warnings such as "no invariants" or "no testing context" mean the consumers will get thin packs, so fill those fields in.
Smoke-test the consumer packs with a realistic ticket and symptom:
`sysmap.py ticket --text "..."`, `sysmap.py debug --text "..."`, `sysmap.py tests <machine-id>`.

Output layout:
```
docs/system-map/
├── system-map.json      canonical map (schema v2): THE context artifact
├── system-map.html      single offline document for humans
├── lookup.json          token/file -> entities (for non-Python consumers)
├── index.md, findings.md, machines/<id>.md   git-diffable Markdown views (Mermaid)
└── .work/               scout output, plan, fragments (gitignore it)
```

## 8. Incremental refresh

1. `git diff --name-only <meta.repos[0].commit>..HEAD > $OUT/.work/changed.txt`, then re-scout only those files: `scout.py --files-from $OUT/.work/changed.txt --out $OUT/.work/delta`.
2. Run `sysmap.py status` to list the machines whose files changed. Re-run §4–§6 for those machines and for new hotspot candidates only. Merge the fragments. Leave unchanged machines alone.
3. Append `{at, commit, mode: "incremental", changed_machines}` to `meta.history`, update `meta.repos[].commit`, then finalize and render.
Suggest running this nightly in CI or as a post-merge hook, so that agents always read a current map.

## 9. Fix gate

This skill maps and audits. When the user asks for fixes, convert one machine per change. First pin the current behaviour with characterisation tests. Then use the lightest explicit form: an enum or tagged union, a single transition function, or a conditional update/constraint. Handle rows already stored in impossible states, and keep external contracts unless the user approves a change. If no machine is named, stop and offer the ranked `fix_candidates[]`; each one is a Jira-ready item with acceptance criteria.

## 10. Report back (chat)

Keep the chat output short. The detail lives in the artifacts:
1. One sentence: units, machines (and how many distributed), findings by label, transition test coverage %, and slice coverage.
2. The top five findings: id, `path:line`, problem, label, impact.
3. What was not covered.
4. The paths to `system-map.html` and `system-map.json`, plus how to wire up consumers: the MCP registration line from `templates/consumer-snippet.md`, or the CLI.

## Anti-patterns
- Don't paste the one-line prompt into a single pass on a 10k-file repo. Scout, partition, fan out, join, verify.
- Don't let the model re-derive what `scout.json` already has (stack, routes, tables, topics, churn).
- Don't produce prose-only docs. Every claim needs a location, and every section needs to be queryable by agents.
- Don't stop at service boundaries. The worst bugs, and the most useful context, are in the joins.
- Don't skip non-code writers: migrations, backfills, cron, admin scripts, DB triggers and runbook SQL.
- Don't leave `testing`, `debugging` or `change_guide` empty on important machines. That is what makes the packs useful.
