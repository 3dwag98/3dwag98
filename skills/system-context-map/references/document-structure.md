# The single document: structure and rationale

`render_html.py` produces one offline HTML file. Its sections combine the established
templates for documenting large and legacy systems with what agents and engineers
actually need. Every section is rendered **deterministically from `system-map.json`**:
the model writes facts into the map, never HTML, so the document cannot drift from the data.

| # | Section | Source template / prior art | Map fields |
|---|---|---|---|
| 1 | Overview: summary, style, stat tiles, top risks, "start here", quality goals and constraints, coverage | arc42 §1–2, §4; RepoWiki "start here" reading path (PageRank) | `architecture.summary/style/quality_goals/constraints`, `insights.start_here/risks`, `meta.coverage` |
| 2 | Architecture: context diagram, building blocks, modules, tech stack with evidence, crosscutting concepts, decisions, layering rules, deployment, commands | arc42 §3, §5, §7, §8, §9; C4 L1–L2; "Documentation & Modernization" skill (stack table with evidence, command inventory, inferred ADRs, crosscutting table) | `architecture.*` |
| 3 | Domain & functional view: capabilities with runtime flows, business rules (BR-ids, traceability), glossary | AWS Transform business-rule extraction (rule ids, source-line traceability), arc42 §6 runtime view and §12 glossary, DDD ubiquitous language | `domain.*` |
| 4 | Data & integration: table ownership, messaging topology (orphans), API/entrypoint catalogue, external systems | AWS Transform data ownership (every table to one owner), C4 containers, AsyncAPI-style topology | `architecture.datastores/messaging/entrypoints/external_systems` |
| 5 | State machines: diagram, carriers, states, transitions (guards, writers, coverage), readers, contracts, testing, observability, debugging, change guide | implicit-state-machine skills (Stately, kr4chinin, 2389-research), Quickchat review | `machines[]` |
| 6 | Findings and fix candidates | bug taxonomy; Confirmed/Likely/Smell labels | `findings[]`, `fix_candidates[]` |
| 7 | Quality & testing: coverage matrix, suggested tests, frameworks/commands, conventions, gaps, fixtures, test map | arc42 §10; RepoWiki test map | `testing.*`, `machines[].testing` |
| 8 | Operations & debugging: runbooks, symptom index, stuck detectors, scheduled jobs, flags, config, telemetry names, error catalogue | SRE runbook practice | `operations.*`, `machines[].debugging/observability` |
| 9 | Change guide: how to add a feature, DoD, review checklist, pitfalls, patterns, extension points | "how to add a feature" guides (Documentation & Modernization skill) | `change_guide.*`, `machines[].change_guide` |
| 10 | Insights: hotspots (churn × signals × importance), risks, tech debt, recommendations, open questions, change coupling, module graph, cycles, decomposition tiers, candidate boundaries | repowise (git churn, co-change, hotspots), CodeWiki/RepoDoc (dependency-graph clustering), arc42 §11, AWS Transform execution order | `insights.*`, scout `module_edges` |
| 11 | Coverage & provenance: generator, scope, steering notes, unreviewed candidates, dismissed, history | DeepWiki steering (`repo_notes`), CodeWiki `metadata.json` | `meta.*`, `unreviewed_candidates`, `dismissed` |

Principles taken from the research:
1. **Structure first, prose second** (repowise, karun.me, CodeWiki). Parse and graph deterministically; the model writes only explanations and judgements.
2. **Hierarchical decomposition by coupling, not by folder size** (RepoDoc criticises splits by size alone). Slices follow the import, table and topic clusters taken from scout.
3. **Every claim is linked to code** (Google Code Wiki, the Documentation & Modernization skill's "verify as you go"). Location chips copy `path:line`, or open in an editor or forge with `--link`.
4. **Incremental regeneration** keyed by the commit (repowise, CodeWiki `--update`, RepoAgent pre-commit).
5. **Serve the same knowledge to agents** (repowise MCP, CodeWiki MCP). Here that is `mcp_server.py` plus `sysmap.py`, so humans and agents read one source.
6. **Steerable for large repos** (DeepWiki `.devin/wiki.json`): `system-map.config.json` with `notes`, `focus`, `only` and `exclude`.

Rendering rules: one self-contained file; diagrams are drawn by an inline layered-graph renderer (no Mermaid or CDN, so it works offline and from `file://`); light/dark/auto themes; usable at phone width; a filter box over every row and card; print styles expand all sections.
