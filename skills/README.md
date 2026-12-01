# state-machine-map

An agent skill for Claude Code and other agents that read skills. It finds the **implicit state machines** in a
large monolith or a microservices estate: status fields, boolean-flag clusters, nullable timestamps,
retry/lease/job lifecycles, sagas, event-driven status mirrors and workflow engines. It reports the ones that
can get stuck, reach impossible states or race, and writes a **schema-validated context map** that other
skills (jira-to-pr, code review, test generation, planning) can query per ticket.

It builds on Steve Ruiz's prompt *"find all of the implicit state machines in my app"* and on the skills
and write-ups listed in [`RESEARCH.md`](state-machine-map/RESEARCH.md).

## Install

```bash
# Claude Code, personal (all projects)
git clone --depth 1 https://github.com/3dwag98/3dwag98 /tmp/sms
cp -r /tmp/sms/skills/state-machine-map ~/.claude/skills/

# or per project
cp -r /tmp/sms/skills/state-machine-map <your-repo>/.claude/skills/
```

The scripts need Python 3.9+ and nothing else. Install `jsonschema` (`pip install jsonschema`) for full schema validation.

## Use

```
Find all of the implicit state machines in my app and build the state machine map.
Map the state machines across services orders-svc, payments-svc and billing-svc.
Refresh the state machine map.
Review this PR for state-machine regressions.
```

The output goes to `docs/state-machines/`:

| File | Purpose |
|---|---|
| `state-machine-map.json` | Canonical map ([schema](state-machine-map/schemas/state-machine-map.schema.json)): machines, states, transitions, every writer `path:line`, guards, events, invariants, findings |
| `lookup.json` | Inverted index: term / file / table / topic / endpoint → machine ids |
| `index.md`, `machines/<id>.md`, `findings.md` | Human-readable pages with Mermaid diagrams |

## How it works

1. **Scout** (`scripts/scout.py`, deterministic): finds services/modules, signal hits, hotspot files and messaging topics. It reads no code for meaning, so it costs no model tokens.
2. **Plan**: one slice per service or module, money and data flows first. Progress is checkpointed, so a run can resume.
3. **Extract**: one subagent per slice, in parallel. Every state, transition and finding cites `path:line`. Findings are labelled Confirmed, Likely or Smell.
4. **Correlate**: lifecycles that span services are joined into one. They are then checked for dual writes, idempotency, ordering, enum drift, compensations, DLQ handling and timeouts.
5. **Verify**: every finding is re-traced, and false positives are dropped and counted.
6. **Write** the map, then **refresh** it incrementally from `git diff`.

## Feed it to other skills

```bash
python3 -I .claude/skills/state-machine-map/scripts/query_map.py \
  --map docs/state-machines/state-machine-map.json --text "<Jira summary + description + AC>"
git diff --name-only main... | python3 -I .claude/skills/state-machine-map/scripts/query_map.py \
  --map docs/state-machines/state-machine-map.json --files - --format json
```

[`templates/consumer-snippet.md`](state-machine-map/templates/consumer-snippet.md) has a ready-made
step to paste into jira-to-pr or any implementation skill.

## Without the skill

[`PROMPTS.md`](state-machine-map/PROMPTS.md) has copy-paste prompt variants: the one-liner, a single-repo
audit, a large monolith, microservices, PR review, a Jira context lookup and an incremental refresh.

## Try it

```bash
python3 -I skills/state-machine-map/scripts/scout.py --root /path/to/repo --out /tmp/sm-work
python3 -I skills/state-machine-map/scripts/validate_map.py skills/state-machine-map/examples/sample-map.json
python3 -I skills/state-machine-map/scripts/query_map.py --map skills/state-machine-map/examples/sample-map.json \
  --text "customer charged after cancelling order" --no-stale-check
```
