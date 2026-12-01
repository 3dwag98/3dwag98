#!/usr/bin/env python3
"""Deterministic scout for the state-machine-map skill.

Reads build files and greps source for state-machine signals. It never
interprets code: everything here is cheap, mechanical and repeatable.

Outputs (in --out):
  units.json      deployable units / modules with stack + file counts
  signals.jsonl   one signal hit per line {unit, file, line, kind, text}
  hotspots.json   files and units ranked by distinct signal kinds
  messaging.json  topic/queue/event names -> producer/consumer files
  summary.txt     human-readable summary

Usage:
  python3 -I scout.py --root . [--root ../other-repo] --out docs/state-machines/.work
         [--only path/prefix] [--files-from changed.txt] [--max-file-kb 512]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "vendor", "dist", "build", "out", "target",
    ".next", ".nuxt", ".venv", "venv", "env", "__pycache__", ".mypy_cache", ".pytest_cache",
    ".gradle", ".idea", ".vscode", "coverage", ".terraform", "bin", "obj", "Pods",
    ".tox", "site-packages", ".cache", "tmp", "logs",
}
SOURCE_EXT = {
    ".java", ".kt", ".kts", ".scala", ".groovy", ".cs", ".fs", ".vb",
    ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte",
    ".py", ".go", ".rb", ".php", ".rs", ".ex", ".exs", ".erl", ".swift", ".m", ".dart",
    ".sql", ".xml", ".yaml", ".yml", ".json", ".properties", ".conf", ".tf", ".bpmn",
    ".proto", ".avsc", ".graphql", ".gql", ".toml", ".ini",
}
CONFIG_EXT = {".xml", ".yaml", ".yml", ".json", ".properties", ".conf", ".tf", ".toml", ".ini"}
BUILD_FILES = {
    "pom.xml": "java", "build.gradle": "jvm", "build.gradle.kts": "jvm", "settings.gradle": "jvm",
    "package.json": "node", "go.mod": "go", "pyproject.toml": "python", "setup.py": "python",
    "requirements.txt": "python", "Pipfile": "python", "Gemfile": "ruby", "Cargo.toml": "rust",
    "composer.json": "php", "mix.exs": "elixir", "Chart.yaml": "helm", "Dockerfile": "docker",
    "serverless.yml": "serverless", "template.yaml": "sam", "pubspec.yaml": "dart",
}
TEST_HINT = re.compile(r"(^|/)(tests?|__tests__|spec|specs|it|e2e)(/|$)|(_test|\.test|\.spec|Test|Tests|IT)\.\w+$")

I = re.IGNORECASE
SIGNALS: list[tuple[str, re.Pattern]] = [
    ("enum_def", re.compile(
        r"\benum\s+(class\s+)?\w*(Status|State|Phase|Stage|Step|Lifecycle)\b"
        r"|class\s+\w*(Status|State|Phase|Stage)\w*\s*\((str,\s*)?(Enum|StrEnum|IntEnum|TextChoices|IntegerChoices)"
        r"|type\s+\w*(Status|State|Phase|Stage)\s*=\s*['\"]"
        r"|type\s+\w*(Status|State|Phase)\s+(string|int)\b"
        r"|\b(const|final)\s+\w*\s*(STATUS|STATE)_[A-Z_]+\s*=")),
    ("status_field", re.compile(
        r"\b(status|state|phase|stage|lifecycle_state|workflow_state)\s*[:=]\s*(models\.|Column|mapped_column|Field|\w*(Status|State)\b|['\"]?\w+['\"]?\s*$)"
        r"|\b(status|state|phase)\s+(varchar|text|enum|int|smallint|character varying)", I)),
    ("status_write", re.compile(
        r"\.(status|state|phase|stage)\s*=(?!=)"
        r"|\bset_?(Status|State|Phase|Stage)\s*\("
        r"|\b(update|update_all|update_column|update_columns|filter\(.*\)\.update)\s*\(.*\b(status|state)\b"
        r"|\bUPDATE\s+\w+\s+SET\b.*\b(status|state|phase)\b"
        r"|\b(transition_?to|change_?status|mark_?as_?\w+|moveTo|advance)\s*\(", I)),
    ("status_branch", re.compile(
        r"\b(switch|match|when)\s*\(?.*\b(status|state|phase)\b"
        r"|\bcase\s+\w*(Status|State)\w*[.:]"
        r"|\b(status|state|phase)\s*(===?|!==?|==|!=|\bin\b|\bis\b)\s*['\"A-Z]", I)),
    ("bool_cluster", re.compile(
        r"\b(is|has|was|did|should)_?[A-Za-z]*(ing|ed|Done|Complete|Ready|Active|Open|Locked|Pending|Sent|Processed|Paid|Cancel\w*)\b\s*[:=]"
        r"|\b(processed|completed|cancelled|canceled|locked|archived|deleted|sent|paid|verified|confirmed)\s*[:=]\s*(true|false|True|False|Boolean|bool|models\.BooleanField)"
        r"|useState<boolean>|\bset(Is)?[A-Z]\w*(Loading|ing|Open)\(")),
    ("nullable_ts", re.compile(
        r"\b\w+_(at|on)\b\s*(:|=|\s)(\s*(Optional|datetime|timestamp|TIMESTAMP|DateTime|models\.DateTimeField|Column\(DateTime|Instant|LocalDateTime|time\.Time|Date))"
        r"|\b(paid|cancell?ed|deleted|archived|expires?|completed|shipped|refunded|failed|started|finished|locked|claimed|published|verified|confirmed)_?(At|_at|On|_on)\b", I)),
    ("retry_lease", re.compile(
        r"\b(retry_count|retries|attempts?|max_attempts|max_retries|backoff|retry_after|next_retry|lease|locked_until|lock_expires|heartbeat|claimed_by|visibility_timeout|dead_letter|dlq)\b"
        r"|@Retryable|retry_on|\.retry\(|sidekiq_options.*retry", I)),
    ("timer", re.compile(
        r"\bset(Timeout|Interval)\s*\(|@Scheduled|\bcron\b|beat_schedule|apscheduler|time\.(After|NewTicker|NewTimer)"
        r"|\b(sweeper|reaper|expire[rs]?|ttl|schedule[dr]?|countdown|eta)\b\s*[:=(]|CronJob|ScheduledExecutorService|Hangfire|Quartz|BackgroundService", I)),
    ("event_emit", re.compile(
        r"\b(publish|produce|emit|dispatch|send_message|sendMessage|send_task|apply_async|delay)\s*\("
        r"|KafkaTemplate|RabbitTemplate|\.send\s*\(\s*['\"]?[\w.\-]+['\"]?|outbox|DomainEvent|ApplicationEventPublisher|EventBridge|SNS|sns\.publish|PutEvents", I)),
    ("event_consume", re.compile(
        r"@(KafkaListener|RabbitListener|SqsListener|JmsListener|EventListener|TransactionalEventListener|StreamListener|Subscribe)"
        r"|IConsumer<|\b(subscribe|consume|on_message|onMessage|handle_event|handleEvent|webhook)\b\s*\(|@(shared_task|app\.task|celery\.task)"
        r"|\bconsumer\b\s*[:=]|perform_later|def perform\b", I)),
    ("lock_guard", re.compile(
        r"FOR\s+UPDATE|select_for_update|PESSIMISTIC_WRITE|LockModeType|@Lock\(|@Version\b|\bversion\s*[:=]|RowVersion|ConcurrencyCheck"
        r"|compare_?and_?(set|swap)|\bCAS\b|SETNX|\bSET\b.*\bNX\b|pg_advisory|with_lock|lock!|WHERE\s+.*\b(status|state)\s*=|\.filter\(.*(status|state).*\)\.update", I)),
    ("idempotency", re.compile(
        r"idempoten|dedup|de_dup|processed_(events|messages)|message_id|event_id|exactly.?once|upsert|ON\s+CONFLICT|get_or_create|update_or_create|INSERT\s+IGNORE", I)),
    ("cancel_reset", re.compile(
        r"\b(cancel|abort|reset|rollback|compensat\w*|revert|undo|teardown|dispose|cleanup|close)\w*\s*\(", I)),
    ("workflow_engine", re.compile(
        r"StateMachine(Factory|Builder|Config|<)|EnumStateMachineConfigurerAdapter|withExternal\(\)|@WithStateMachine"
        r"|\bStateless\b|MassTransitStateMachine|\baasm\b|\bstate_machine\b|statesman|\bFSMField\b|@transition\b|transitions\.Machine|\bMachine\(model"
        r"|createMachine|\bxstate\b|looplab/fsm|temporal|@WorkflowMethod|workflow\.ExecuteActivity|camunda|zeebe|bpmn|StepFunctions|\"StartAt\"\s*:|airflow|DAG\(", I)),
    ("migration_state", re.compile(
        r"(ADD|ALTER)\s+COLUMN\s+\w*(status|state|phase)\w*|CREATE\s+TYPE\s+\w+\s+AS\s+ENUM|CHECK\s*\(.*(status|state)"
        r"|DEFAULT\s+'(pending|new|draft|active|created|queued|open|initial)'|CREATE\s+(OR\s+REPLACE\s+)?TRIGGER"
        r"|add_column.*:(status|state)|op\.add_column\(.*(status|state)|AddColumn<.*(Status|State)", I)),
]

MSG_NAME = re.compile(
    r"""(?:topic|topics|queue|queues|exchange|routing_?key|subject|stream|channel|event_?type|eventName|event_name)\s*[:=]\s*['"]([\w.\-:/]{3,80})['"]"""
    r"""|@(?:KafkaListener|RabbitListener|SqsListener|JmsListener)\s*\(\s*(?:topics?\s*=\s*|queues?\s*=\s*|destination\s*=\s*)?\{?\s*['"]([\w.\-:/]{3,80})['"]"""
    r"""|\.(?:send|publish|produce|emit|subscribe)\s*\(\s*['"]([\w.\-:/]{3,80})['"]""",
    I,
)
PRODUCER_HINT = re.compile(r"send|publish|produce|emit|Template|outbox|dispatch", I)
CONSUMER_HINT = re.compile(r"Listener|subscribe|consume|on_message|onMessage|handle|webhook|queues?\s*=|topics?\s*=", I)


def detect_units(roots: list[Path]) -> list[dict]:
    units: dict[str, dict] = {}
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
            stacks = sorted({BUILD_FILES[f] for f in filenames if f in BUILD_FILES}
                            | {"dotnet" for f in filenames if f.endswith((".csproj", ".sln", ".fsproj"))})
            if not stacks:
                continue
            p = Path(dirpath)
            rel = str(p.relative_to(root)) or "."
            uid = f"{root.name}/{rel}" if len(roots) > 1 else rel
            units[uid] = {"id": uid, "path": str(p), "repo": root.name, "stack": stacks, "files": 0, "source_files": 0}
    if not units:
        for root in roots:
            units[root.name] = {"id": root.name, "path": str(root), "repo": root.name, "stack": [], "files": 0, "source_files": 0}
    return list(units.values())


def unit_for(path: Path, units: list[dict]) -> str:
    best, best_len = "?", -1
    sp = str(path)
    for u in units:
        up = u["path"].rstrip("/") + "/"
        if (sp.startswith(up) or sp == u["path"]) and len(up) > best_len:
            best, best_len = u["id"], len(up)
    return best


def classify_unit(u: dict) -> str:
    s, p = set(u["stack"]), u["path"].lower()
    if {"helm"} & s or "/infra" in p or "/deploy" in p or "terraform" in p:
        return "infra"
    if any(k in p for k in ("frontend", "/web", "/ui", "/app/client", "dashboard")):
        return "frontend"
    if any(k in p for k in ("/lib", "/libs", "/common", "/shared", "/packages")):
        return "library"
    if any(k in p for k in ("worker", "job", "cron", "consumer")):
        return "job"
    return "service" if s else "unknown"


def iter_files(roots: list[Path], only: list[str], files_from: set[str] | None, max_bytes: int):
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
            for f in filenames:
                p = Path(dirpath) / f
                if p.suffix.lower() not in SOURCE_EXT and f not in ("Dockerfile",):
                    continue
                rel = str(p.relative_to(root))
                if only and not any(rel.startswith(o) for o in only):
                    continue
                if files_from is not None and rel not in files_from and str(p) not in files_from:
                    continue
                if f in ("package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "go.sum"):
                    continue
                try:
                    if p.stat().st_size > max_bytes:
                        continue
                except OSError:
                    continue
                yield root, p, rel


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", action="append", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", action="append", default=[], help="limit to relative path prefix (repeatable)")
    ap.add_argument("--files-from", help="file with relative paths to scan (incremental mode); '-' for stdin")
    ap.add_argument("--max-file-kb", type=int, default=512)
    ap.add_argument("--max-text", type=int, default=160)
    args = ap.parse_args()

    roots = [Path(r).resolve() for r in args.root]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    files_from = None
    if args.files_from:
        src = sys.stdin if args.files_from == "-" else open(args.files_from, encoding="utf-8")
        files_from = {l.strip() for l in src if l.strip()}

    units = detect_units(roots)
    for u in units:
        u["kind"] = classify_unit(u)
    by_file_kinds: dict[str, Counter] = defaultdict(Counter)
    unit_kinds: dict[str, Counter] = defaultdict(Counter)
    msg: dict[str, dict] = defaultdict(lambda: {"producers": set(), "consumers": set(), "mentions": set()})
    n_hits = 0

    with open(out / "signals.jsonl", "w", encoding="utf-8") as sig_out:
        for root, p, rel in iter_files(roots, args.only, files_from, args.max_file_kb * 1024):
            uid = unit_for(p, units)
            is_test = bool(TEST_HINT.search(rel))
            for u in units:
                if u["id"] == uid:
                    u["files"] += 1
                    if p.suffix.lower() not in CONFIG_EXT:
                        u["source_files"] += 1
            try:
                text = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            disp = f"{root.name}//{rel}" if len(roots) > 1 else rel
            for ln, line in enumerate(text.splitlines(), 1):
                if len(line) > 2000:
                    continue
                for kind, rx in SIGNALS:
                    if rx.search(line):
                        n_hits += 1
                        if not is_test:
                            by_file_kinds[disp][kind] += 1
                            unit_kinds[uid][kind] += 1
                        sig_out.write(json.dumps({"unit": uid, "file": disp, "line": ln, "kind": kind,
                                                  "test": is_test, "text": line.strip()[: args.max_text]}) + "\n")
                for m in MSG_NAME.finditer(line):
                    name = next(g for g in m.groups() if g)
                    loc = f"{disp}:{ln}"
                    entry = msg[name]
                    if CONSUMER_HINT.search(line):
                        entry["consumers"].add(loc)
                    elif PRODUCER_HINT.search(line):
                        entry["producers"].add(loc)
                    else:
                        entry["mentions"].add(loc)

    def score(c: Counter) -> int:
        distinct = len(c)
        bonus = 3 if ("status_write" in c and ("status_branch" in c or "enum_def" in c)) else 0
        bonus += 2 if ("retry_lease" in c or "timer" in c) and ("status_write" in c or "nullable_ts" in c) else 0
        bonus += 2 if ("event_consume" in c and "status_write" in c) else 0
        return distinct * 4 + bonus + min(sum(c.values()), 40) // 4

    files_ranked = sorted(
        ({"file": f, "score": score(c), "kinds": dict(c)} for f, c in by_file_kinds.items() if len(c) >= 2),
        key=lambda x: -x["score"])
    units_ranked = sorted(
        ({"unit": u, "score": score(c), "kinds": dict(c)} for u, c in unit_kinds.items()),
        key=lambda x: -x["score"])

    (out / "units.json").write_text(json.dumps(units, indent=2))
    (out / "hotspots.json").write_text(json.dumps({"files": files_ranked[:500], "units": units_ranked}, indent=2))
    msg_out = {k: {kk: sorted(vv) for kk, vv in v.items()} for k, v in sorted(msg.items())}
    for k, v in msg_out.items():
        v["orphan_hint"] = ("no_consumer_in_scope" if v["producers"] and not v["consumers"]
                            else "no_producer_in_scope" if v["consumers"] and not v["producers"] else None)
    (out / "messaging.json").write_text(json.dumps(msg_out, indent=2))

    lines = [f"roots: {', '.join(map(str, roots))}",
             f"units: {len(units)}  signal hits: {n_hits}  files with >=2 signal kinds: {len(files_ranked)}",
             f"messaging names: {len(msg_out)}", "", "top units:"]
    lines += [f"  {u['score']:>4}  {u['unit']}  {sorted(u['kinds'])}" for u in units_ranked[:20]]
    lines += ["", "top files:"]
    lines += [f"  {f['score']:>4}  {f['file']}  {sorted(f['kinds'])}" for f in files_ranked[:30]]
    (out / "summary.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
