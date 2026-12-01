# Prior art this skill builds on (researched 2026-12-01)

## Finding implicit state machines

| Source | Contribution | Gap filled here |
|---|---|---|
| Steve Ruiz, X, 31 Oct 2026: "find all of the implicit state machines in my app" | the one-line prompt; a "find all X" category test | no locations, no verification, no durable output |
| Jamon Holmgren's variant (via kevin-wiki.vercel.app) | parallel subagents; a list plus a details doc | not machine-readable; no cross-service join |
| ravsau/god-tier-prompts `01-implicit-state-machines.md` | six-step audit prompt; field reports of about 70–100 machines per repo | an inventory without triage |
| Stately skill (statelyai/skills, 23 Nov 2026) | 12 state-bug classes; transition tables; 48% vs 31% recall over the one-liner | frontend/XState-centric; no export for other agents |
| kr4chinin/skills `find-implicit-state-machines` | 2+ signal threshold; Confirmed/Likely/Smell; evidence method kept separate from impact | single repo; report only |
| 2389-research/implicit-state-machine-finder | audit → gate → convert; pins first; stored impossible rows; "AX": expose states to agents | not built for multi-service estates |
| dykyi-roman/awesome-claude-code `extract-state-machine` | grep catalogue for enums and transition verbs | PHP only |
| Quickchat AI, "Implicit state machines hide bugs…" (16 Nov 2026) | PR review; every bug as a replayed event sequence; 85% vs 71% recall | diff-scoped only |

## Documenting large monoliths and legacy code as one functional + technical artifact

| Source | Contribution adopted |
|---|---|
| repowise ("How to auto-generate documentation…", 2026) | parse → dependency graph → **git history (churn, co-change, ownership)** → render structure deterministically, with prose only where needed; refresh only changed inputs on every merge; **serve the docs over MCP** |
| FSoft-AI4Code **CodeWiki** (ACL 2026) | dependency graph clustered into a module tree; one agent per leaf module, with parents written from children; validated diagrams; `metadata.json` with the commit; `--update` incremental mode; MCP server |
| **RepoDoc** (arXiv 2604.26523) | knowledge-graph-based docs; criticises file-structure (RepoAgent) and size-based (CodeWiki) splitting, and clusters by call/import density instead → slices here follow import/table/topic clusters |
| OpenBMB **RepoAgent** | AST-based per-object docs, git-change detection, pre-commit refresh |
| **RepoWiki** (he-yufeng) | PageRank "start here" reading path; **Test Map** (tests → sources via imports); self-contained HTML export |
| Google **Code Wiki** (Nov 2025) | every section hyperlinked to code; always-current architecture/class/sequence diagrams |
| Devin **DeepWiki** | `.devin/wiki.json` steering (`repo_notes`, pages) for large repos → `system-map.config.json` |
| KAVIA CodeWiki | SAD / PRD / API documents from one index |
| **AWS Transform** (mainframe; "From Monolith to Spec"; Claude Code / Codex forward-engineering posts, 2026) | business-rule extraction with rule ids and **source-line traceability**; data dictionary; **data ownership (every table → one domain)**; decomposition into business domains; **execution order tiers**; a requirements document with Given/When/Then acceptance criteria; one JSON manifest shared between modes; an interactive dashboard |
| arc42 (12 sections) and C4 | document skeleton: goals, constraints, context, solution strategy, building blocks, runtime, deployment, crosscutting, decisions, quality, risks/debt, glossary |
| "Documentation & Modernization" skill (getclaudeskills.com, by github) | one definitive **cited** document; tech-stack table with evidence; entry points; a verified **commands inventory**; C4 diagrams; crosscutting table; **inferred ADRs**; governance; "**how to add a feature**" |
| karun.me, "Reverse Engineering a 10,000-File Codebase With Agents" (Nov 2026) | Scout/Cartographer layers before any LLM; narrow agents per layer; read-only layer outputs; Choreographer for workflows |

## Design decisions
1. **Deterministic scout** (stdlib) harvests the stack, entrypoints, tables, topics, tests, telemetry, config, import graph, PageRank and git churn/co-change. The model never re-derives these.
2. **The bootstrap map** turns those facts into schema sections; the model only *enriches* it through validated fragments (merge, renumber, dedupe).
3. **Slices follow coupling**: modules and units from the import graph plus tables and topics, prioritised by steering notes and hotspot × churn.
4. **One schema serves every consumer**: v2 adds a domain (capabilities, rules, glossary), per-machine testing/observability/debugging/change-guide sections, operations, a change guide and insights.
5. **Context packs** (ticket, files, tests, debug, feature) are computed by a BM25 index plus a file index and graph expansion (capabilities → machines → writers/readers/tests → dependents/consumers/co-change). They are exposed through the CLI and a **stdlib MCP server**.
6. **One offline HTML document** rendered from the JSON (arc42 + C4 + functional + state machines + quality + ops + insights), with an inline graph renderer: no CDN and no drift.
7. **Local-first distribution**: `install.py` copies the skill and registers MCP; nothing depends on GitHub or the network.
