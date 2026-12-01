#!/usr/bin/env python3
"""system-context-map CLI (standard library only, offline).

Build pipeline
  sysmap.py bootstrap --scout .work/scout.json [--config system-map.config.json] [--out docs/system-map/system-map.json]
  sysmap.py merge     --map M  .work/fragments/*.json        # merge worker fragments (findings renumbered)
  sysmap.py finalize  --map M                                 # derive links/coverage/risk, write lookup.json, validate
  sysmap.py validate  --map M
  sysmap.py render-md --map M                                 # index.md, machines/*.md, findings.md next to the map
  (HTML: render_html.py --map M)

Context packs (for jira-to-pr, test agents, debugging, feature work; --format md|json)
  sysmap.py ticket   --text "<summary + description + AC>" [--files a.py b.py]
  sysmap.py files    a.py b.py   |  git diff --name-only main... | sysmap.py files -
  sysmap.py tests    <machine-id | path | free text>
  sysmap.py debug    --text "<symptom, error message or log line>" [--files ...]
  sysmap.py feature  --text "<feature description>"
  sysmap.py machine  <machine-id>
  sysmap.py search   "<query>" [--kinds machine,capability,...]
  sysmap.py findings [--label confirmed] [--impact money] [--machine id]
  sysmap.py overview | status

--map defaults to $SYSMAP_PATH or the nearest docs/system-map/system-map.json.
"""
from __future__ import annotations

import argparse
import glob
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smap_core as core  # noqa: E402


def _map_path(a) -> Path:
    p = Path(a.map) if a.map else core.find_map()
    if not p or not p.exists():
        sys.exit("system map not found: pass --map or set SYSMAP_PATH (run the skill first)")
    return p


def _emit(obj, fmt):
    if fmt == "json" or not isinstance(obj, dict) or "kind" not in obj:
        print(json.dumps(obj, indent=2, ensure_ascii=False))
    else:
        print(core.render_pack_md(obj))


def _files_arg(vals):
    out = []
    for v in vals or []:
        if v == "-":
            out += [l.strip() for l in sys.stdin if l.strip()]
        else:
            out.append(v)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--map")
    ap.add_argument("--format", choices=["md", "json"], default="md")
    ap.add_argument("--repo-root", help="git root for staleness/recent-change checks (default: guessed from map path)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bootstrap")
    b.add_argument("--scout", required=True)
    b.add_argument("--config")
    b.add_argument("--out", default="docs/system-map/system-map.json")
    b.add_argument("--force", action="store_true", help="overwrite an existing enriched map")
    mg = sub.add_parser("merge")
    mg.add_argument("fragments", nargs="+")
    sub.add_parser("finalize")
    sub.add_parser("validate")
    sub.add_parser("render-md")
    t = sub.add_parser("ticket")
    t.add_argument("--text", default="")
    t.add_argument("--text-file")
    t.add_argument("--files", nargs="*")
    f = sub.add_parser("files")
    f.add_argument("files", nargs="+")
    ts = sub.add_parser("tests")
    ts.add_argument("target", nargs="?", default="")
    ts.add_argument("--files", nargs="*")
    d = sub.add_parser("debug")
    d.add_argument("--text", default="")
    d.add_argument("--text-file")
    d.add_argument("--files", nargs="*")
    fe = sub.add_parser("feature")
    fe.add_argument("--text", default="")
    fe.add_argument("--text-file")
    mc = sub.add_parser("machine")
    mc.add_argument("id")
    se = sub.add_parser("search")
    se.add_argument("query")
    se.add_argument("--kinds")
    se.add_argument("--limit", type=int, default=20)
    fi = sub.add_parser("findings")
    fi.add_argument("--label")
    fi.add_argument("--impact")
    fi.add_argument("--machine")
    sub.add_parser("overview")
    sub.add_parser("status")
    a = ap.parse_args()

    if a.cmd == "bootstrap":
        out = Path(a.out)
        if out.exists() and not a.force:
            existing = core.load_json(out)
            if existing.get("machines"):
                sys.exit(f"{out} already has {len(existing['machines'])} machines; use --force to overwrite or run 'merge'")
        cfg = core.load_json(a.config) if a.config and Path(a.config).exists() else {}
        m = core.bootstrap_from_scout(core.load_json(a.scout), cfg)
        core.save_json(out, m)
        print(f"wrote {out}: {len(m['architecture']['units'])} units, {len(m['architecture']['entrypoints'])} entrypoints, "
              f"{sum(len(d['tables']) for d in m['architecture']['datastores'])} tables, {len(m['architecture']['messaging'])} topics, "
              f"{len(m['unreviewed_candidates'])} state-machine candidates to trace")
        return 0

    p = _map_path(a)
    m = core.load_json(p)
    if a.cmd == "merge":
        n = 0
        for pattern in a.fragments:
            for fp in sorted(glob.glob(pattern)) or [pattern]:
                core.merge_fragment(m, core.load_json(fp))
                n += 1
        core.save_json(p, m)
        print(f"merged {n} fragment(s) into {p}: {len(m['machines'])} machines, {len(m['findings'])} findings")
        return 0
    if a.cmd == "finalize":
        core.finalize(m)
        core.save_json(p, m)
        core.save_json(p.parent / "lookup.json", core.build_lookup(m))
        msgs = core.validate(m)
        errs = [x for x in msgs if not x.startswith("(")]
        print("\n".join(msgs[:200]))
        print(f"finalized {p}: {len(m['machines'])} machines, {len(m['findings'])} findings, {len(errs)} errors; wrote lookup.json")
        return 1 if errs else 0
    if a.cmd == "validate":
        msgs = core.validate(m)
        errs = [x for x in msgs if not x.startswith("(")]
        print("\n".join(msgs) or "ok")
        print(f"{len(errs)} errors")
        return 1 if errs else 0
    if a.cmd == "render-md":
        for w in core.render_docs_md(m, p.parent):
            print("wrote", w)
        return 0

    ctx = core.Context(m, p, a.repo_root)
    text = lambda: (Path(a.text_file).read_text(encoding="utf-8") if getattr(a, "text_file", None) else a.text)
    if a.cmd == "ticket":
        _emit(ctx.ticket(text(), _files_arg(a.files)), a.format)
    elif a.cmd == "files":
        _emit(ctx.files(_files_arg(a.files)), a.format)
    elif a.cmd == "tests":
        _emit(ctx.tests(a.target, files=_files_arg(a.files)), a.format)
    elif a.cmd == "debug":
        _emit(ctx.debug(text(), _files_arg(a.files)), a.format)
    elif a.cmd == "feature":
        _emit(ctx.feature(text()), a.format)
    elif a.cmd == "machine":
        if a.id not in ctx.machines:
            sys.exit(f"unknown machine {a.id}; known: {', '.join(ctx.machines)}")
        b = ctx.machine_brief(a.id, detail=True)
        print(json.dumps(b, indent=2) if a.format == "json" else core._machine_md(b) + "\n```mermaid\n" + core.mermaid_for(ctx.machines[a.id]) + "\n```")
    elif a.cmd == "search":
        res = ctx.idx.search(a.query, kinds=a.kinds.split(",") if a.kinds else None, limit=a.limit)
        if a.format == "json":
            print(json.dumps(res, indent=2))
        else:
            for r in res:
                print(f"{r['score']:>7}  {r['kind']:<11} {r['id']:<40} {r['title'][:70]}")
    elif a.cmd == "findings":
        print(json.dumps(ctx.findings_list(a.label, a.impact, a.machine), indent=2))
    elif a.cmd == "overview":
        print(json.dumps(ctx.overview(), indent=2))
    elif a.cmd == "status":
        print(json.dumps(ctx.status(), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
