# Using the State Machine Map from other skills

The map is a plain file contract, so any skill or prompt can consume it:
`docs/state-machines/state-machine-map.json` (+ `lookup.json`).

## 1. Get a context pack for a ticket (recommended)

```bash
# from ticket text (summary + description + acceptance criteria)
python3 -I .claude/skills/state-machine-map/scripts/query_map.py \
  --map docs/state-machines/state-machine-map.json \
  --text "$(cat ticket.txt)" --format md > .context/state-pack.md

# or from files you already plan to touch / a diff
git diff --name-only origin/main... | python3 -I .claude/skills/state-machine-map/scripts/query_map.py \
  --map docs/state-machines/state-machine-map.json --files - --format json
```

The pack contains, for each matching machine: summary, states, the
transitions touched, **every writer**, guards, emitted events and consumers,
**invariants**, open findings, tests to extend, and a staleness warning if
`meta.commit` is behind `HEAD` for the files involved.

## 2. Paste this block into jira-to-pr (or any implementation skill)

Add it as a step right after "read the ticket" and before "plan the change":

```markdown
### Step: load state-machine context
1. If `docs/state-machines/state-machine-map.json` exists, run
   `python3 -I .claude/skills/state-machine-map/scripts/query_map.py --map docs/state-machines/state-machine-map.json --text "<ticket summary + description + AC>" --format md`.
   Also run it with `--files` on the files in your plan once you have one.
2. Treat each matched machine's **invariants** as hard constraints of the plan.
3. If the change adds or removes a state or transition, or adds a writer:
   - route the write through the machine's existing transition point (or say in the PR why not);
   - update every reader listed for that state (switch/match, consumers, mirrors in other services);
   - add or extend a test per transition touched (use the listed tests as the starting point);
   - if an event/enum crosses a service boundary, list the consumers in the PR description and check that they handle the new value.
4. If the ticket touches a machine with open **confirmed/likely** findings, mention them in the PR. Fix them only if the ticket asks for it.
5. If the pack reports the map is stale for these files, run the `state-machine-map` skill in `incremental` mode first, or note this in the PR.
6. In the PR description add a "State machines touched" section: machine ids, transitions added/changed, invariants checked.
```

## 3. Other consumers
- **code-review / PR review**: run `query_map.py --files` on the diff and check every changed writer against the machine's guards and invariants (`diff` mode of this skill does this in full).
- **Test generation**: `untested_transitions[]` is a ready-made test backlog.
- **Planning / epics**: `fix_candidates[]` hold Jira-sized items with acceptance criteria.
- **Onboarding / docs**: `index.md` plus `machines/*.md` render on GitHub (Mermaid included).
- **Non-Claude tools**: the JSON follows `schemas/state-machine-map.schema.json` (JSON Schema 2020-12).

## 4. Keep it fresh
Run `state-machine-map` in `incremental` mode in a nightly CI job or a
post-merge hook. Commit `docs/state-machines/` (but not `.work/`), so that PR
agents always read a map pinned to a known commit.
