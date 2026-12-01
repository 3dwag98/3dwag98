# Using the System Context Map from other skills, agents and MCP clients

The map is a local file (`docs/system-map/system-map.json`). There are three ways to consume it. None needs network access or a GitHub install.

## 1. MCP server (recommended for jira-to-pr and any MCP-capable agent)

The server is a stdlib-only Python script that speaks stdio. Register it once per repository.

Claude Code (project scope, written to `.mcp.json`, so the whole team gets it):
```bash
claude mcp add --scope project system-map -- python3 <SKILL_DIR>/scripts/mcp_server.py --map docs/system-map/system-map.json
```
Alternatively, run `python3 <SKILL_DIR>/install.py --project . --mcp`, which writes or merges `.mcp.json` for you.

Claude Desktop / Cursor / VS Code / Windsurf (generic `mcpServers` JSON):
```json
{
  "mcpServers": {
    "system-map": {
      "command": "python3",
      "args": ["/ABS/PATH/system-context-map/scripts/mcp_server.py", "--map", "/ABS/PATH/repo/docs/system-map/system-map.json", "--repo-root", "/ABS/PATH/repo"]
    }
  }
}
```
(VS Code uses `"servers"` instead of `"mcpServers"` in `.vscode/mcp.json`; Windows: `"command": "py"` or the full path to `python.exe`.)

Tools: `sysmap_overview`, `sysmap_ticket_context`, `sysmap_files_context`, `sysmap_test_context`, `sysmap_debug_context`,
`sysmap_feature_context`, `sysmap_machine`, `sysmap_search`, `sysmap_findings`, `sysmap_status`.
Resources: `sysmap://map`, `sysmap://overview`, `sysmap://machines/<id>`.
The server reloads the map automatically when the file changes.

## 2. CLI (any script, CI job or non-MCP agent)

```bash
S=<SKILL_DIR>/scripts
python3 -I $S/sysmap.py ticket  --text "$(cat ticket.txt)"               # jira-to-pr context
git diff --name-only origin/main... | python3 -I $S/sysmap.py files -    # PR impact
python3 -I $S/sysmap.py tests   orders.order                             # or a path, or free text
python3 -I $S/sysmap.py debug   --text "Order 123 stuck in pending since 09:12; log: 'capture failed for order 123'"
python3 -I $S/sysmap.py feature --text "Support partial refunds"
python3 -I $S/sysmap.py --format json ticket --text "..." > .context/system-map.json   # structured
```

## 3. Raw JSON
`system-map.json` follows `schemas/system-map.schema.json` (JSON Schema 2020-12), and `lookup.json` is a flat token→entity and file→entity index. Any language can read them.

---

## Drop-in step for jira-to-pr (or any implementation skill)

Paste this after "read the ticket" and before "plan the change":

```markdown
### Step: load system context
1. Call MCP `sysmap_ticket_context` with the ticket key, summary, description and acceptance criteria.
   (Without MCP, run `python3 -I <SKILL_DIR>/scripts/sysmap.py ticket --text "<same>"`.)
   Once you have a file list for the plan, call `sysmap_files_context` with it to see the blast radius.
2. Treat these as hard constraints of the plan: the **invariants**, **business rules**, **layering rules** and unit **conventions**.
3. State changes: route every write through the listed writers/transition point. If you add a state, transition or event:
   - update every **reader** listed (DTOs, UI switches, queries, consumers in other services);
   - follow the machine's `add_state_checklist` / `add_transition_checklist`;
   - check each **event consumer** in the blast radius for the new value.
4. Tests: call `sysmap_test_context` with the machine id(s). Use the `state_setup` recipes and fixtures, follow the test conventions,
   and implement the suggested tests that the change touches (always the p0 ones for a machine you modify). Run the listed commands.
5. If the pack lists open **confirmed/likely findings** on the code you touch, mention them in the PR. Fix them only if the ticket asks.
6. If `stale_files_since_map` is not empty, re-verify those writers/readers in code, and add "system map stale for: ..." to the PR.
7. PR description: add a "System context" section listing the capabilities, the machines and transitions touched, the invariants checked, and the tests added.
```

## Test-generation / maintenance agent
```markdown
1. `sysmap_test_context(target=<machine id | changed file | feature text>)`.
2. For each `uncovered` or `partial` transition in scope, write a test with the `state_setup` recipe, then trigger the transition,
   then assert the target state, the emitted events, the invariants and the guard (also try the trigger from an illegal source state).
3. For each p0 suggested test (a regression test for a confirmed finding), write it; mark it expected-to-fail if the fix is not in scope.
4. Follow `testing.conventions` (location, naming, fixtures, containers, mocks); run `commands`.
5. After merge, refresh the map (incremental) so that coverage reflects the new tests.
```

## Production-debugging agent
```markdown
1. `sysmap_debug_context(text=<incident summary + exact error / log lines + entity ids>)`.
2. Run the read-only `diagnostic_queries` / `stuck_detectors` (substitute ids) to find the entity's actual state.
3. Compare it with the transition table: which trigger should have moved it? Did its executor (job/consumer/webhook) run? Check its logs, metrics and spans.
4. Match the observed sequence against `likely_findings`; check `recent_changes` on the writer/reader files.
5. Propose a fix with a regression test (taken from the finding). Run `repair` steps only with human approval, and through the transition point.
```

## Feature-design agent
```markdown
1. `sysmap_feature_context(text=<feature description>)`.
2. Pick the owning unit and capability; follow `how_to_add_feature`, `patterns` and `layering_rules`.
3. For each machine affected: decide on the states/transitions, then apply `add_state_checklist` / `add_transition_checklist` at the `extension_points`.
4. List the contracts/consumers to change, the flags to add, and the tests (from `tests`); write the ADR if a listed decision is affected.
```

## Keep it fresh
Run the skill in `incremental` mode nightly or after each merge. Commit `docs/system-map/`, but not `.work/`, so that agents read a map pinned to a known commit. Check `sysmap_status` at the start of long tasks.
