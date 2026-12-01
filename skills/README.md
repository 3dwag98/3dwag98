# system-context-map

A local, offline agent skill that turns a large monolith, a legacy codebase or a microservices estate into one
**evidence-backed system context map**: architecture (C4/arc42), the functional domain (capabilities, business rules,
glossary), every implicit and explicit **state machine** with its bugs, the test landscape, operations/debugging
playbooks and a change guide. The map is consumed by:

- **jira-to-pr and other implementation agents**: per-ticket context packs with invariants, writers, readers, files likely to change, blast radius, tests and a definition of done;
- **test creation and maintenance**: a transition coverage matrix, state-setup recipes, fixtures and prioritized Given/When/Then tests;
- **production debugging**: symptom, log line or error to machines, likely causes, diagnostic queries, stuck detectors and runbooks;
- **feature work**: extension points, checklists, patterns and contracts to review;
- **humans**: one self-contained offline HTML document (`system-map.html`).

Everything runs on Python 3.9+ with the **standard library only**: no pip, no network, no CDN, no GitHub needed to install or run it.

## Install (local)

Copy or unzip the `system-context-map/` folder anywhere (download this repo as a ZIP, or `git clone` it; nothing at runtime needs GitHub), then:

```bash
python3 system-context-map/install.py --user                 # all projects: ~/.claude/skills/system-context-map
python3 system-context-map/install.py --project /path/repo   # one repo: /path/repo/.claude/skills/system-context-map
python3 system-context-map/install.py --project /path/repo --mcp   # + register the MCP server in /path/repo/.mcp.json
python3 system-context-map/install.py --check                # self-test
```
For other agent tools, copy the folder into their skills directory (`--dest <dir>`), or point them at `SKILL.md`.
On Windows, use `py` instead of `python3`.

## Use

In Claude Code (or any agent that reads skills):
```
Build the system context map for this repo.
Find all of the implicit state machines in my app.
Map orders-svc, payments-svc and billing-svc and how their lifecycles connect.
Refresh the system map.
```
Output in `docs/system-map/`:

| File | What |
|---|---|
| `system-map.json` | canonical map ([schema v2](system-context-map/schemas/system-map.schema.json)) |
| `system-map.html` | single offline document: overview, architecture, domain, data and integration, state machines, findings, testing, operations, change guide, insights, provenance |
| `lookup.json` | token/file → entity index for non-Python consumers |
| `index.md`, `machines/*.md`, `findings.md` | git-diffable Markdown views with Mermaid |

A quick **structural map without any model passes** takes minutes, even on large repos:
```bash
S=~/.claude/skills/system-context-map/scripts
python3 -I $S/scout.py --root . --out docs/system-map/.work
python3 -I $S/sysmap.py bootstrap --scout docs/system-map/.work/scout.json --out docs/system-map/system-map.json
python3 -I $S/sysmap.py --map docs/system-map/system-map.json finalize
python3 -I $S/render_html.py --map docs/system-map/system-map.json
```

## Consume

```bash
python3 -I $S/sysmap.py ticket  --text "PROJ-42 Refund automatically when a cancelled order gets charged"
python3 -I $S/sysmap.py tests   orders.order
python3 -I $S/sysmap.py debug   --text "customer never got the confirmation email; log: email 7f3a failed attempt 5"
python3 -I $S/sysmap.py feature --text "partial refunds for shipped orders"
git diff --name-only main... | python3 -I $S/sysmap.py files -
```
MCP (Claude Code, Claude Desktop, Cursor, VS Code…): see [`templates/consumer-snippet.md`](system-context-map/templates/consumer-snippet.md). It contains
registration snippets and drop-in steps for jira-to-pr, test, debugging and feature agents.

## Try it on the example

```bash
cd system-context-map && cp examples/sample-map.json /tmp/system-map.json
python3 -I scripts/sysmap.py --map /tmp/system-map.json finalize
python3 -I scripts/render_html.py --map /tmp/system-map.json      # open /tmp/system-map.html
python3 -I scripts/sysmap.py --map /tmp/system-map.json debug --text "charged for a cancelled order"
```

## Contents

| Path | Purpose |
|---|---|
| `system-context-map/SKILL.md` | the workflow the agent follows |
| `scripts/scout.py` | deterministic harvest: units, stack, entrypoints, tables, topics, tests, config, telemetry, import graph, git churn, state signals |
| `scripts/sysmap.py` | bootstrap / merge / finalize / validate / render-md and the context packs (ticket, files, tests, debug, feature, machine, search) |
| `scripts/mcp_server.py` | stdio MCP server over the same packs |
| `scripts/render_html.py` | single-file offline HTML report |
| `scripts/smap_core.py` | shared library |
| `references/` | extraction guide and worker prompts, detection signals, bug taxonomy, distributed checks, document structure |
| `schemas/system-map.schema.json` | output contract (JSON Schema 2020-12) |
| `templates/` | worker fragment shape, consumer integration, steering config |
| `PROMPTS.md` | copy-paste prompt variants for tools without skills |
| `RESEARCH.md` | prior art this builds on |
