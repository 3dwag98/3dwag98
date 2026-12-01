#!/usr/bin/env python3
"""Validate state-machine-map.json and (re)build lookup.json next to it.

Uses `jsonschema` when installed, plus built-in referential checks that a
schema cannot express (unknown machine ids, dangling finding refs, transitions
referencing undefined states, duplicate ids).

Usage: python3 -I validate_map.py docs/state-machines/state-machine-map.json [--no-lookup]
Exit code 1 on errors.
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

SCHEMA = Path(__file__).resolve().parent.parent / "schemas" / "state-machine-map.schema.json"
LOC = re.compile(r"^[^\s]+:[0-9]+(-[0-9]+)?$")


def variants(term: str) -> set[str]:
    """snake/camel/kebab/plural-insensitive keys for a term."""
    t = term.strip()
    if not t:
        return set()
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", t)
    words = [w for w in re.split(r"[\s_\-./:]+", spaced.lower()) if w]
    out = {" ".join(words), "_".join(words), "-".join(words), "".join(words)}
    for w in words:
        if len(w) > 2:
            out.add(w)
            out.add(w[:-1] if w.endswith("s") else w + "s")
    return {o for o in out if len(o) > 2}


def schema_validate(data: dict) -> list[str]:
    try:
        import jsonschema  # type: ignore
    except ImportError:
        return ["(info) jsonschema not installed; ran built-in checks only (pip install jsonschema for full validation)"]
    schema = json.loads(SCHEMA.read_text())
    v = jsonschema.Draft202012Validator(schema)
    return [f"schema: {'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}" for e in v.iter_errors(data)]


def ref_checks(data: dict) -> list[str]:
    errs: list[str] = []
    machines = data.get("machines", [])
    ids = [m.get("id") for m in machines]
    dup = {i for i in ids if ids.count(i) > 1}
    if dup:
        errs.append(f"duplicate machine ids: {sorted(dup)}")
    idset = set(ids)
    unit_ids = {u.get("id") for u in data.get("units", [])}
    fids = {f.get("id") for f in data.get("findings", [])}
    for m in machines:
        mid = m.get("id")
        if unit_ids and m.get("unit") not in unit_ids:
            errs.append(f"{mid}: unit '{m.get('unit')}' not in units[]")
        states = {s.get("name") for s in m.get("states", [])}
        for t in m.get("transitions", []):
            for end in ("from", "to"):
                if t.get(end) not in states and t.get(end) != "*":
                    errs.append(f"{mid}: transition {t.get('from')}->{t.get('to')} uses undefined state '{t.get(end)}'")
            for w in t.get("writers", []):
                if not LOC.match(w):
                    errs.append(f"{mid}: writer '{w}' is not path:line")
        if not any(s.get("initial") for s in m.get("states", [])):
            errs.append(f"(warn) {mid}: no initial state marked")
        for p in m.get("parts", []):
            if p.get("machine_id") not in idset and p.get("role") != "external":
                errs.append(f"{mid}: part '{p.get('machine_id')}' not found")
        for f in m.get("finding_ids", []):
            if f not in fids:
                errs.append(f"{mid}: finding '{f}' not in findings[]")
    for f in data.get("findings", []):
        if f.get("machine_id") not in idset:
            errs.append(f"{f.get('id')}: machine_id '{f.get('machine_id')}' not found")
        if f.get("label") == "likely" and not f.get("unverified_step"):
            errs.append(f"(warn) {f.get('id')}: likely finding without unverified_step")
    return errs


def build_lookup(data: dict) -> dict:
    idx: dict[str, dict[str, set]] = {k: defaultdict(set) for k in
                                      ("terms", "files", "tables", "topics", "endpoints", "jobs")}
    for m in data.get("machines", []):
        mid = m["id"]
        terms = [m.get("name", ""), *mid.split("."), *m.get("domain_terms", [])]
        terms += [c.get("name", "") for c in m.get("carriers", [])]
        terms += [s.get("name", "") for s in m.get("states", [])]
        for t in terms:
            for v in variants(t):
                idx["terms"][v].add(mid)
        for f in m.get("files", []):
            idx["files"][f].add(mid)
        for t in m.get("transitions", []):
            for w in t.get("writers", []):
                idx["files"][w.rsplit(":", 1)[0]].add(mid)
            trig = t.get("trigger", {})
            name = trig.get("name", "")
            if trig.get("type") in ("event", "webhook", "callback"):
                idx["topics"][name].add(mid)
            elif trig.get("type") == "api":
                idx["endpoints"][name].add(mid)
            elif trig.get("type") in ("job", "timer"):
                idx["jobs"][name].add(mid)
            for e in t.get("emits", []):
                idx["topics"][e].add(mid)
        for tb in m.get("tables", []):
            idx["tables"][tb].add(mid)
            for v in variants(tb):
                idx["terms"][v].add(mid)
        for c in m.get("contracts", []):
            key = "topics" if c.get("type") in ("topic", "queue", "webhook") else "endpoints"
            idx[key][c.get("name", "")].add(mid)
    return {k: {kk: sorted(vv) for kk, vv in sorted(v.items()) if kk} for k, v in idx.items()}


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    path = Path(sys.argv[1])
    data = json.loads(path.read_text())
    msgs = schema_validate(data) + ref_checks(data)
    errors = [m for m in msgs if not m.startswith("(")]
    for m in msgs:
        print(m)
    if "--no-lookup" not in sys.argv:
        lk = build_lookup(data)
        lk["_meta"] = {"source": path.name, "commit": [r.get("commit") for r in data.get("meta", {}).get("repos", [])]}
        (path.parent / "lookup.json").write_text(json.dumps(lk, indent=2))
        print(f"wrote {path.parent / 'lookup.json'}")
    print(f"{len(data.get('machines', []))} machines, {len(data.get('findings', []))} findings, {len(errors)} errors")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
