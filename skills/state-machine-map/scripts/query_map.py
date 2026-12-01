#!/usr/bin/env python3
"""Build a compact state-machine context pack for a ticket, plan or diff.

Feed it to jira-to-pr or any implementation/review skill.

Usage:
  query_map.py --map docs/state-machines/state-machine-map.json --text "Refund fails when ..." [--format md|json]
  git diff --name-only main... | query_map.py --map ... --files - [--format md|json]
  query_map.py --map ... --machine billing.invoice
Options: --top N (default 5), --no-stale-check
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_map import build_lookup, variants  # noqa: E402

STOP = set("the a an and or of to in on for with when is are be it this that from by as at not no should must can will user users".split())


def tokens(text: str) -> set[str]:
    words = re.findall(r"[A-Za-z][A-Za-z0-9_\-.]{2,}", text)
    out: set[str] = set()
    for w in words:
        if w.lower() in STOP:
            continue
        out |= variants(w)
    # bigrams for multi-word domain terms ("payment intent")
    plain = [w.lower() for w in re.findall(r"[A-Za-z]{3,}", text) if w.lower() not in STOP]
    for a, b in zip(plain, plain[1:]):
        out |= {f"{a} {b}", f"{a}_{b}", f"{a}-{b}", f"{a}{b}"}
    return out


def stale_files(commit: str, files: list[str]) -> list[str]:
    if not commit or not files:
        return []
    try:
        r = subprocess.run(["git", "diff", "--name-only", f"{commit}..HEAD", "--", *files],
                           capture_output=True, text=True, timeout=30)
        return [l for l in r.stdout.splitlines() if l.strip()] if r.returncode == 0 else []
    except (OSError, subprocess.SubprocessError):
        return []


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", required=True)
    ap.add_argument("--text")
    ap.add_argument("--files", help="newline list of paths, or '-' for stdin")
    ap.add_argument("--machine", action="append", default=[])
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--format", choices=["md", "json"], default="md")
    ap.add_argument("--no-stale-check", action="store_true")
    a = ap.parse_args()

    mp = Path(a.map)
    data = json.loads(mp.read_text())
    lk_path = mp.parent / "lookup.json"
    lookup = json.loads(lk_path.read_text()) if lk_path.exists() else build_lookup(data)
    machines = {m["id"]: m for m in data.get("machines", [])}
    findings = {f["id"]: f for f in data.get("findings", [])}

    score: Counter = Counter()
    why: dict[str, set] = {}

    def hit(mid: str, w: float, reason: str):
        score[mid] += w
        why.setdefault(mid, set()).add(reason)

    for mid in a.machine:
        if mid in machines:
            hit(mid, 100, "requested")
    if a.text:
        for t in tokens(a.text):
            for mid in lookup.get("terms", {}).get(t, []):
                hit(mid, 3 if " " in t or "_" in t else 1, f"term:{t}")
            for kind in ("topics", "endpoints", "jobs", "tables"):
                for name, mids in lookup.get(kind, {}).items():
                    if t == name.lower() or (len(t) > 5 and t in name.lower()):
                        for mid in mids:
                            hit(mid, 4, f"{kind[:-1]}:{name}")
    if a.files:
        src = sys.stdin if a.files == "-" else open(a.files, encoding="utf-8")
        for f in (l.strip() for l in src):
            if not f:
                continue
            for path, mids in lookup.get("files", {}).items():
                if path == f or path.endswith("/" + f) or f.endswith("/" + path):
                    for mid in mids:
                        hit(mid, 10, f"file:{path}")

    chosen = [mid for mid, _ in score.most_common(a.top)]
    # pull in distributed parents/parts of chosen machines
    for m in data.get("machines", []):
        parts = {p.get("machine_id") for p in m.get("parts", [])}
        if parts & set(chosen) and m["id"] not in chosen:
            chosen.append(m["id"])
            why.setdefault(m["id"], set()).add("distributed-parent")

    commit = (data.get("meta", {}).get("repos") or [{}])[0].get("commit", "")
    pack = []
    for mid in chosen:
        m = machines[mid]
        fs = [findings[f] for f in m.get("finding_ids", []) if f in findings]
        stale = [] if a.no_stale_check else stale_files(commit, m.get("files", []))
        pack.append({
            "id": mid, "name": m.get("name"), "unit": m.get("unit"), "kind": m.get("kind"),
            "explicitness": m.get("explicitness"), "why_matched": sorted(why.get(mid, []))[:8],
            "summary": m.get("summary", ""),
            "states": [s["name"] + (" (initial)" if s.get("initial") else "") + (" (terminal)" if s.get("terminal") else "")
                       + ("" if s.get("intended", True) else " [UNINTENDED]") for s in m.get("states", [])],
            "transitions": [{"from": t["from"], "to": t["to"], "trigger": f"{t['trigger']['type']}:{t['trigger']['name']}",
                             "guard": t.get("guard", ""), "enforced_by": t.get("guard_enforcement", "unknown"),
                             "writers": t["writers"], "emits": t.get("emits", []), "tests": t.get("tests", [])}
                            for t in m.get("transitions", [])],
            "invariants": m.get("invariants", []),
            "contracts": m.get("contracts", []),
            "parts": m.get("parts", []),
            "open_findings": [{"id": f["id"], "label": f["label"], "impact": f["impact"], "title": f["title"]} for f in fs],
            "tests": m.get("tests", []), "untested_transitions": m.get("untested_transitions", []),
            "doc": m.get("doc", ""), "stale_files_since_map": stale,
        })

    if a.format == "json":
        print(json.dumps({"map_commit": commit, "machines": pack}, indent=2))
        return 0

    if not pack:
        print("<!-- state-machine context: no machine matched; the change may not touch a mapped lifecycle -->")
        return 0
    print(f"## State-machine context (map @ {commit[:12]})\n")
    print("Treat **invariants** as hard constraints. Route new writes through existing writers/transition points. "
          "Update every reader and consumer when adding a state.\n")
    for p in pack:
        print(f"### {p['name']} `{p['id']}` ({p['unit']}, {p['explicitness']})")
        print(f"_matched: {', '.join(p['why_matched'])}_\n")
        if p["summary"]:
            print(p["summary"] + "\n")
        print("**States:** " + ", ".join(p["states"]) + "\n")
        print("| From → To | Trigger | Guard (enforced) | Writers | Emits |\n|---|---|---|---|---|")
        for t in p["transitions"]:
            print(f"| {t['from']} → {t['to']} | {t['trigger']} | {t['guard'] or '-'} ({t['enforced_by']}) | "
                  f"{'<br>'.join(t['writers'])} | {', '.join(t['emits']) or '-'} |")
        if p["invariants"]:
            print("\n**Invariants:**\n" + "\n".join(f"- {i}" for i in p["invariants"]))
        if p["contracts"]:
            print("\n**Cross-boundary contracts:** " + "; ".join(
                f"{c['type']} `{c['name']}` consumers={len(c.get('consumers', []))}" + (" (external)" if c.get("external") else "")
                for c in p["contracts"]))
        if p["open_findings"]:
            print("\n**Open findings:**\n" + "\n".join(
                f"- {f['id']} [{f['label']}/{f['impact']}] {f['title']}" for f in p["open_findings"]))
        if p["tests"] or p["untested_transitions"]:
            print(f"\n**Tests:** {', '.join(p['tests']) or 'none'}; untested: {', '.join(p['untested_transitions']) or 'none'}")
        if p["stale_files_since_map"]:
            print(f"\n> ⚠ map is stale for: {', '.join(p['stale_files_since_map'])}. Re-verify writers before relying on it.")
        if p["doc"]:
            print(f"\nDetails: `{p['doc']}`")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
