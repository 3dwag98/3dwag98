# Prior art this skill builds on (researched 2026-12-01)

| Source | What it contributes | Gap this skill fills |
|---|---|---|
| Steve Ruiz, X, 31 Oct 2026: "find all of the implicit state machines in my app" | The original one-liner; "find all X" with a precise category test | No locations, no verification, no durable output |
| Jamon Holmgren's longer variant (via kevin-wiki.vercel.app/wiki/agent-prompts/find-implicit-state-machines) | Parallel subagents per area; list (title, one-liner, key files) plus a details doc | Not machine-readable; no cross-service join |
| ravsau/god-tier-prompts, `01-implicit-state-machines.md` | The six-step audit prompt (states, files, invalid states, races, ranking, "is an explicit machine worth it?"); field reports (around 70 to 100 machines found in real repos) | An inventory without triage gets labelled "not-important" |
| Stately skill (`npx skills add statelyai/skills`, blog 23 Nov 2026) | 12 state-bug classes; transition tables with path:line; model checking; XState conversion; measured 48% vs 31% recall over the one-liner | Frontend/XState-centric; no context-pack export for other skills |
| kr4chinin/skills `find-implicit-state-machines` | Candidate rule (2+ signals); Confirmed/Likely/Smell labels; evidence method separate from impact; coverage reporting; Mermaid conventions | Single-repo; report-only |
| kr4chinin `convert-state-machines-to-actors` | DB-backed machines → one owner + guarded atomic write | Fix phase (out of scope here; see §9) |
| 2389-research/implicit-state-machine-finder | Audit→gate→convert phases; pins before conversion; stored impossible rows; conversion record; "AX": expose states for agents | Not built for multi-service estates |
| dykyi-roman/awesome-claude-code `extract-state-machine` | Grep catalogue for enums/status/transition verbs/Symfony Workflow | PHP-only patterns |
| Quickchat AI, "Implicit state machines hide bugs that line-by-line review approves" (16 Nov 2026) | PR review mode: focused reviewers, every bug given as an event sequence and replayed; 85% vs 71% recall | Diff-scoped only |
| karun.me, "Reverse Engineering a 10,000-File Codebase With Agents" (17 Nov 2026) | Deterministic Scout/Cartographer before the LLM; narrow agents per layer; read-only layer outputs; Choreographer for workflows | General architecture recovery, not state-specific |

Design decisions taken from the above:
1. Deterministic scouting (`scripts/scout.py`) before any LLM reading (karun.me).
2. Partition and fan out per service/module, with checkpoints so huge estates can resume (Holmgren, karun.me).
3. Candidate threshold and the Confirmed/Likely/Smell labels (kr4chinin).
4. A bug taxonomy merged from Stately, kr4chinin and 2389, extended with distributed classes (dual write, ordering, enum drift, compensation, DLQ, default-created states).
5. A verification pass that replays every sequence (Quickchat).
6. **New:** a schema-validated JSON map, an inverted lookup index, and `query_map.py`, so jira-to-pr and other skills can pull per-ticket context with invariants. None of the prior skills export a reusable context artifact.
