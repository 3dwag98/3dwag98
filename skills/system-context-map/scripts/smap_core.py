"""Core library for the system-context-map skill (standard library only).

Load / bootstrap / merge / finalize / validate a System Context Map, build a
search index over it, and build *context packs* for consumers:

  ticket   - jira-to-pr / implementation agents
  files    - code review, "what does touching these files affect"
  tests    - automated test creation & maintenance
  debug    - production issue investigation
  feature  - new feature design / impact analysis
  machine  - full detail of one state machine
  overview - architecture summary

Used by sysmap.py (CLI), mcp_server.py (MCP over stdio) and render_html.py.
"""
from __future__ import annotations

import copy
import datetime as _dt
import json
import math
import os
import re
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

SKILL_VERSION = "2.0.0"
SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schemas" / "system-map.schema.json"
LOC_RX = re.compile(r"^[^\s]+:[0-9]+(-[0-9]+)?$")
STOP = set("""the a an and or of to in on for with when is are be it this that from by as at not no should must can will
user users we our you your they them it's its into via per after before then than but if else also only all any some
get set new add use using make need needs want wants able so do does did done has have had was were been being there
here what which who whom how why where while each every more most less least other such same very just about ticket
story issue bug task feature please""".split())


# ------------------------------------------------------------------ io
def now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_json(path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save_json(path, data) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def find_map(start: str | None = None) -> Path | None:
    """Locate docs/system-map/system-map.json from start (or cwd) upwards, or $SYSMAP_PATH."""
    env = os.environ.get("SYSMAP_PATH")
    if env and Path(env).exists():
        return Path(env)
    p = Path(start or os.getcwd()).resolve()
    for d in [p, *p.parents]:
        for cand in (d / "docs" / "system-map" / "system-map.json", d / "system-map.json"):
            if cand.exists():
                return cand
    return None


def git(cwd, *args, timeout=60) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=timeout)
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def loc_file(loc: str) -> str:
    return loc.rsplit(":", 1)[0] if LOC_RX.match(loc or "") else (loc or "")


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "x"


# ------------------------------------------------------------------ tokenizing / search
def words(text: str) -> list[str]:
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text or "")
    out = []
    for w in re.split(r"[^A-Za-z0-9]+", text.lower()):
        if len(w) < 3 or w in STOP or w.isdigit():
            continue
        if w.endswith("ies") and len(w) > 4:
            w = w[:-3] + "y"
        elif w.endswith("s") and not w.endswith("ss") and len(w) > 3:
            w = w[:-1]
        out.append(w)
    return out


def tokens(text: str) -> list[str]:
    ws = words(text)
    return ws + [f"{a}_{b}" for a, b in zip(ws, ws[1:])]


class Index:
    """Small BM25 index over map entities."""

    def __init__(self, sysmap: dict):
        self.m = sysmap
        self.entities: list[dict] = []
        self._build()
        self.df = Counter()
        for e in self.entities:
            self.df.update(set(e["bag"]))
        self.N = max(1, len(self.entities))
        self.avg = sum(e["len"] for e in self.entities) / self.N if self.entities else 1

    def add(self, kind, eid, title, text="", files=(), machines=(), weight=1.0, extra=None):
        bag = Counter()
        for t in tokens(title):
            bag[t] += 3
        for t in tokens(text):
            bag[t] += 1
        for f in files:
            for t in words(Path(loc_file(f)).stem):
                bag[t] += 1
        self.entities.append({"kind": kind, "id": eid, "title": title, "files": [loc_file(f) for f in files if f],
                              "machines": list(machines), "bag": bag, "len": sum(bag.values()) or 1, "weight": weight, "extra": extra or {}})

    def _build(self):
        m = self.m
        arch = m.get("architecture", {})
        dom = m.get("domain", {})
        for mc in m.get("machines", []):
            files = list(mc.get("files", []))
            for t in mc.get("transitions", []):
                files += t.get("writers", [])
            files += [r.get("location", "") for r in mc.get("readers", [])]
            text = " ".join([mc.get("summary", ""), " ".join(mc.get("domain_terms", [])),
                             " ".join(c.get("name", "") for c in mc.get("carriers", [])),
                             " ".join(s.get("name", "") + " " + s.get("description", "") for s in mc.get("states", [])),
                             " ".join(t.get("trigger", {}).get("name", "") + " " + " ".join(t.get("emits", [])) for t in mc.get("transitions", [])),
                             " ".join(mc.get("tables", [])), " ".join(mc.get("invariants", []))])
            self.add("machine", mc["id"], mc.get("name", mc["id"]) + " " + mc["id"].replace(".", " "), text, files, [mc["id"]], 1.3)
            obs = mc.get("observability", {})
            for lg in obs.get("logs", []):
                self.add("log", f"{mc['id']}#log:{lg.get('message', '')[:40]}", lg.get("message", ""), lg.get("transition", ""),
                         [lg.get("location", "")], [mc["id"]], 0.9, {"message": lg.get("message", ""), "location": lg.get("location", "")})
            for er in obs.get("errors", []):
                self.add("error", f"{mc['id']}#err:{er.get('name')}", er.get("name", ""), er.get("meaning", ""), [er.get("location", "")], [mc["id"]], 1.1)
            for sy in mc.get("debugging", {}).get("symptoms", []):
                self.add("symptom", f"{mc['id']}#sym:{sy.get('symptom', '')[:40]}", sy.get("symptom", ""),
                         " ".join(sy.get("likely_causes", [])), [], [mc["id"]], 1.1)
        for c in dom.get("capabilities", []):
            self.add("capability", c["id"], c.get("name", ""), c.get("description", "") + " " + " ".join(c.get("flow", [])),
                     c.get("files", []), c.get("machines", []), 1.2)
        for r in dom.get("business_rules", []):
            self.add("rule", r["id"], r.get("rule", ""), r.get("kind", ""), r.get("enforced_at", []),
                     [a for a in r.get("applies_to", []) if "." in a], 1.0)
        for g in dom.get("glossary", []):
            self.add("term", "term:" + g["term"], g["term"] + " " + " ".join(g.get("synonyms", [])),
                     g.get("definition", "") + " " + " ".join(g.get("code_names", [])), [], g.get("machines", []), 1.0)
        for e in arch.get("entrypoints", []):
            self.add("entrypoint", e["id"], f"{e.get('method', '')} {e.get('name', '')}",
                     " ".join([e.get("handler", ""), e.get("description", ""), e.get("type", "")]), [e.get("loc", "")], e.get("machines", []), 0.9)
        for u in arch.get("units", []):
            self.add("unit", u["id"], u.get("name", u["id"]) + " " + u["id"], u.get("responsibility", "") + " " + " ".join(u.get("stack", [])),
                     [], [], 0.8, {"path": u.get("path", "")})
        for ds in arch.get("datastores", []):
            for t in ds.get("tables", []):
                self.add("table", f"table:{t['name']}", t["name"], t.get("description", ""), t.get("evidence", []), t.get("machines", []), 1.0)
        for q in arch.get("messaging", []):
            self.add("topic", f"topic:{q['name']}", q["name"].replace(".", " ") + " " + q["name"], q.get("schema", ""),
                     q.get("producers", []) + q.get("consumers", []), q.get("machines", []), 1.0)
        for d in arch.get("decisions", []):
            self.add("decision", d["id"], d.get("title", ""), " ".join([d.get("context", ""), d.get("decision", "")]), d.get("evidence", []), [], 0.7)
        for f in m.get("findings", []):
            self.add("finding", f["id"], f.get("title", ""), f.get("consequence", "") + " " + f.get("class", ""),
                     [s.get("location", "") for s in f.get("sequence", [])], [f.get("machine_id", "")], 1.0)
        for rb in m.get("operations", {}).get("runbooks", []):
            self.add("runbook", "runbook:" + slug(rb["title"]), rb["title"], rb.get("symptom", "") + " " + " ".join(rb.get("steps", [])),
                     [], rb.get("machines", []), 1.0)

    def search(self, query: str, kinds=None, limit=20) -> list[dict]:
        q = Counter(tokens(query))
        if not q:
            return []
        res = []
        for e in self.entities:
            if kinds and e["kind"] not in kinds:
                continue
            s = 0.0
            for t, qtf in q.items():
                tf = e["bag"].get(t)
                if not tf:
                    continue
                idf = math.log(1 + (self.N - self.df[t] + 0.5) / (self.df[t] + 0.5))
                s += idf * (tf * 2.2) / (tf + 1.2 * (0.5 + 0.5 * e["len"] / self.avg)) * (1.6 if "_" in t else 1.0)
            if s > 0:
                res.append({"kind": e["kind"], "id": e["id"], "title": e["title"], "score": round(s * e["weight"], 3),
                            "machines": e["machines"], "files": e["files"][:5], "extra": e["extra"]})
        res.sort(key=lambda r: -r["score"])
        return res[:limit]

    def by_files(self, files: list[str]) -> list[dict]:
        res = []
        norm = [f.strip().lstrip("./") for f in files if f.strip()]
        for e in self.entities:
            hits = [f for f in e["files"] if any(f == n or f.endswith("/" + n) or n.endswith("/" + f) for n in norm)]
            if e["kind"] == "unit" and e["extra"].get("path"):
                p = e["extra"]["path"].rstrip("/") + "/"
                if p != "./" and any(n.startswith(p) for n in norm):
                    hits.append(p)
            if hits:
                res.append({"kind": e["kind"], "id": e["id"], "title": e["title"], "score": 5.0 * len(hits) * e["weight"],
                            "machines": e["machines"], "files": hits[:5], "extra": e["extra"]})
        res.sort(key=lambda r: -r["score"])
        return res


# ------------------------------------------------------------------ bootstrap from scout
def topo_tiers(nodes: list[str], edges: list[tuple[str, str]]) -> list[list[str]]:
    """Dependency-free first: tier 0 depends on nothing (in-scope)."""
    deps = defaultdict(set)
    for a, b in edges:
        if a != b and a in nodes and b in nodes:
            deps[a].add(b)
    tiers, placed = [], set()
    remaining = set(nodes)
    while remaining:
        tier = sorted(n for n in remaining if deps[n] <= placed)
        if not tier:  # cycle: place the least-dependent nodes together
            tier = sorted(remaining, key=lambda n: len(deps[n] - placed))[:max(1, len(remaining) // 4)]
        tiers.append(tier)
        placed |= set(tier)
        remaining -= set(tier)
    return tiers


def bootstrap_from_scout(scout: dict, config: dict | None = None) -> dict:
    config = config or {}
    heads = scout.get("git", {}).get("heads") or [{"repo": Path(r).name, "commit": "unknown", "branch": ""} for r in scout.get("roots", [])]
    units = [{"id": u["id"], "name": u["id"].split("/")[-1], "path": u["path"], "kind": u.get("kind", "unknown"),
              "stack": u.get("stack", []), "languages": u.get("languages", {}), "files": u.get("files", 0), "loc": u.get("loc", 0),
              "test_files": u.get("test_files", 0), "responsibility": "", "owns_tables": []} for u in scout.get("units", [])]
    churn_by_unit = Counter()
    file_unit = {}
    for m in scout.get("modules", []):
        pass
    for c in scout.get("history", {}).get("churn", []):
        u = next((u for u in sorted(units, key=lambda x: -len(x["path"])) if u["path"] in (".", "") or c["file"].startswith(u["path"].rstrip("/") + "/")), None)
        if u:
            churn_by_unit[u["id"]] += c["commits"]
            file_unit[c["file"]] = u["id"]
    for u in units:
        u["churn"] = churn_by_unit.get(u["id"], 0)
    stack = defaultdict(lambda: {"units": set(), "evidence": set(), "category": ""})
    for s in scout.get("stack", []):
        k = (s["category"], s["technology"])
        stack[k]["category"] = s["category"]
        stack[k]["units"].add(s["unit"])
        stack[k]["evidence"].add(s["evidence"])
    tech_stack = [{"category": c, "technology": t, "units": sorted(v["units"]), "evidence": sorted(v["evidence"])} for (c, t), v in sorted(stack.items())]
    entry = []
    for i, e in enumerate(scout.get("entrypoints", []), 1):
        entry.append({"id": f"EP-{i:04d}", "unit": e["unit"], "type": e["type"] if e["type"] in ("http", "grpc", "graphql", "consumer", "job", "cli") else "other",
                      "method": e.get("method", ""), "name": e.get("name", ""), "handler": e.get("handler") or "", "loc": e.get("loc", ""),
                      "machines": [], "capabilities": []})
    data_tech = [s["technology"] for s in tech_stack if s["category"] == "data"]
    tables = [{"name": t["name"], "owner_unit": (t.get("units") or [""])[0], "written_by": [], "read_by": [], "machines": [],
               "evidence": t.get("locs", [])[:5]} for t in scout.get("tables", [])]
    datastores = [{"id": "primary-db", "type": "relational" if any(x in " ".join(data_tech) for x in ("sql", "psycopg", "pg", "jpa", "hibernate", "prisma", "gorm", "mysql", "Entity")) else "unknown",
                   "technology": ", ".join(data_tech[:6]), "used_by": sorted({t["owner_unit"] for t in tables if t["owner_unit"]}), "tables": tables}] if tables or data_tech else []
    messaging = [{"name": n, "type": "topic/queue", "broker": ", ".join(s["technology"] for s in tech_stack if s["category"] == "messaging")[:80],
                  "producers": v.get("producers", []), "consumers": v.get("consumers", []), "machines": [], "orphan": v.get("orphan_hint")}
                 for n, v in scout.get("messaging", {}).items()]
    ext = []
    for i, h in enumerate(scout.get("external_hosts", [])[:60], 1):
        ext.append({"id": "ext-" + slug(h["host"]), "name": h["host"], "type": "http", "used_by": [], "purpose": "", "evidence": h["locs"][:5]})
    for s in tech_stack:
        if s["category"] == "integrations":
            ext.append({"id": "ext-" + slug(s["technology"]), "name": s["technology"], "type": "sdk", "used_by": s["units"], "purpose": "", "evidence": s["evidence"]})
    deps = [{"from": e["from"], "to": e["to"], "type": "import", "count": e["count"]} for e in scout.get("graph", {}).get("unit_edges", [])]
    for q in messaging:
        pu = {_unit_of(p, units) for p in q["producers"]}
        cu = {_unit_of(c, units) for c in q["consumers"]}
        for a in pu:
            for b in cu:
                if a and b and a != b:
                    deps.append({"from": a, "to": b, "type": "event", "detail": q["name"]})
    deployment = []
    for d in scout.get("infra", {}).get("docker", []):
        deployment.append({"unit": _unit_of(d["file"] + ":1", units) or "?", "runtime": "container " + ", ".join(d.get("base_images", [])[:2]), "infra": "Dockerfile", "evidence": [d["file"]]})
    for s in scout.get("infra", {}).get("compose_services", []):
        deployment.append({"unit": s["name"], "runtime": s.get("image") or "build", "infra": "docker-compose", "evidence": [s["file"]]})
    for k in scout.get("infra", {}).get("k8s", []):
        if k["kind"] in ("Deployment", "StatefulSet", "CronJob", "Job", "DaemonSet"):
            deployment.append({"unit": k["name"], "runtime": k["kind"] + (f" schedule {k['schedule']}" if k.get("schedule") else ""), "infra": "kubernetes", "evidence": [k["file"]]})
    modules = [{"id": m["id"], "unit": m["unit"], "name": m["name"], "files": m["files"], "loc": m["loc"], "test_files": m["test_files"]} for m in scout.get("modules", [])]
    mod_edges = [(e["from"], e["to"]) for e in scout.get("graph", {}).get("module_edges", [])]
    rank = scout.get("graph", {}).get("file_rank", [])
    churn = {c["file"]: c for c in scout.get("history", {}).get("churn", [])}
    hot = []
    for h in scout.get("hotspots", {}).get("files", [])[:60]:
        c = churn.get(h["file"], {}).get("commits", 0)
        hot.append({"file": h["file"], "churn": c, "signals": h["score"],
                    "why": f"{len(h['kinds'])} state-signal kinds ({', '.join(sorted(h['kinds'])[:5])}); {c} commits"})
    imp = {r["file"]: r["score"] for r in rank}
    for h in hot:
        h["importance"] = imp.get(h["file"], 0)
    test_cmds = [{"command": c["command"], "scope": c.get("unit", ""), "purpose": c["purpose"], "evidence": c.get("evidence", "")}
                 for c in scout.get("commands", []) if c["purpose"] in ("test", "e2e")]
    fw = [{"name": k, "units": v} for k, v in scout.get("tests", {}).get("frameworks", {}).items()]
    m = {
        "schema_version": "2.0",
        "meta": {"title": config.get("title") or (heads[0]["repo"] if heads else "System"),
                 "repos": [{"name": h["repo"], "commit": h["commit"], "branch": h.get("branch", "")} for h in heads],
                 "generated_at": now_iso(), "mode": "bootstrap", "scope": config.get("only", []),
                 "generator": {"skill": "system-context-map", "version": SKILL_VERSION, "scout": scout.get("scout_version")},
                 "notes": config.get("notes", []),
                 "coverage": {"slices_total": 0, "slices_done": 0, "candidates_total": len(scout.get("hotspots", {}).get("files", [])),
                              "candidates_traced": 0, "findings_dropped_in_verification": 0, "enriched": [], "not_covered": []},
                 "history": [], "counts": scout.get("counts", {})},
        "architecture": {"summary": "", "style": "", "tech_stack": tech_stack, "units": units, "modules": modules,
                         "dependencies": deps, "external_systems": ext, "datastores": datastores, "messaging": messaging,
                         "entrypoints": entry, "crosscutting": _crosscutting(scout, tech_stack), "decisions": [], "deployment": deployment,
                         "commands": [{"unit": c.get("unit", ""), "purpose": c["purpose"], "command": c["command"], "detail": c.get("detail", ""),
                                       "evidence": c.get("evidence", "")} for c in scout.get("commands", [])],
                         "layering_rules": []},
        "domain": {"summary": "", "actors": [], "glossary": [], "capabilities": [], "business_rules": []},
        "machines": [], "findings": [],
        "testing": {"frameworks": fw, "commands": test_cmds, "conventions": [],
                    "fixtures": [{"name": f["name"], "location": f["loc"], "unit": f.get("unit", "")} for f in scout.get("tests", {}).get("fixtures", [])[:400]],
                    "test_map": scout.get("tests", {}).get("test_map", [])[:2000], "coverage_summary": {}, "gaps": []},
        "operations": {"observability": {"logging": "", "metrics": "", "tracing": "",
                                         "metric_names": scout.get("observability", {}).get("metrics", [])[:300],
                                         "span_names": scout.get("observability", {}).get("spans", [])[:300],
                                         "error_catalog": (scout.get("observability", {}).get("error_classes", [])
                                                           + [{"name": e["code"], "loc": (e["locs"] or [""])[0]} for e in scout.get("observability", {}).get("error_codes", [])])[:400]},
                       "runbooks": [],
                       "config": [{"name": e["name"], "locs": e["locs"], "secret": bool(re.search(r"SECRET|TOKEN|PASSWORD|KEY|CREDENTIAL", e["name"]))} for e in scout.get("config", {}).get("env", [])],
                       "feature_flags": [{"name": f["name"], "locs": f["locs"]} for f in scout.get("config", {}).get("flags", [])],
                       "scheduled_jobs": [e for e in entry if e["type"] == "job"]
                       + [{"name": k["name"], "schedule": k.get("schedule", ""), "loc": k["file"]} for k in scout.get("infra", {}).get("k8s", []) if k["kind"] == "CronJob"]},
        "change_guide": {"how_to_add_feature": [], "definition_of_done": [], "pitfalls": [], "review_checklist": [], "patterns": []},
        "insights": {"start_here": [{"path": r["file"], "why": f"imported by {r['imported_by']} files (rank {r['score']})"} for r in rank[:12]],
                     "hotspots": hot, "co_change": scout.get("history", {}).get("co_change", [])[:60],
                     "module_cycles": scout.get("graph", {}).get("module_cycles", []), "risks": [], "tech_debt": [], "recommendations": [],
                     "open_questions": [],
                     "decomposition": {"tiers": topo_tiers([m["id"] for m in modules if m["loc"] > 0], mod_edges), "candidate_boundaries": []}},
        "unreviewed_candidates": [{"location": h["file"] + ":1", "signals": sorted(h["kinds"]), "reason": "not yet traced (bootstrap)"}
                                  for h in scout.get("hotspots", {}).get("files", [])[:300]],
        "dismissed": [], "fix_candidates": [],
    }
    return m


def _unit_of(loc: str, units: list[dict]) -> str:
    f = loc_file(loc)
    best = ""
    for u in sorted(units, key=lambda x: -len(x["path"])):
        p = u["path"].rstrip("/")
        if p in (".", "") or f.startswith(p + "/"):
            return u["id"]
    return best


def _crosscutting(scout: dict, stack: list[dict]) -> list[dict]:
    cc = []
    cats = defaultdict(list)
    for s in stack:
        cats[s["category"]].append(s)
    names = {"observability": "logging / metrics / tracing", "auth": "authentication / authorization", "feature_flags": "feature flags",
             "messaging": "asynchronous messaging", "data": "persistence", "workflow": "workflow / state machine library", "http_client": "outbound HTTP"}
    for cat, label in names.items():
        if cats.get(cat):
            cc.append({"concern": label, "approach": ", ".join(s["technology"] for s in cats[cat]),
                       "evidence": sorted({e for s in cats[cat] for e in s["evidence"]})[:5]})
    env = scout.get("config", {}).get("env", [])
    if env:
        cc.append({"concern": "configuration", "approach": f"{len(env)} environment variables read in code",
                   "evidence": sorted({l for e in env[:10] for l in e["locs"][:1]})[:5]})
    return cc


# ------------------------------------------------------------------ merge fragments
_LIST_KEYS = {
    ("architecture", "units"): "id", ("architecture", "modules"): "id", ("architecture", "entrypoints"): "id",
    ("architecture", "external_systems"): "id", ("architecture", "datastores"): "id", ("architecture", "messaging"): "name",
    ("architecture", "decisions"): "id", ("architecture", "crosscutting"): "concern", ("architecture", "tech_stack"): "technology",
    ("architecture", "dependencies"): None, ("architecture", "deployment"): None, ("architecture", "commands"): "command",
    ("architecture", "layering_rules"): "rule",
    ("domain", "glossary"): "term", ("domain", "capabilities"): "id", ("domain", "business_rules"): "id", ("domain", "actors"): "name",
    ("testing", "frameworks"): "name", ("testing", "commands"): "command", ("testing", "fixtures"): "name", ("testing", "conventions"): None,
    ("testing", "gaps"): None, ("operations", "runbooks"): "title",
    ("insights", "risks"): "title", ("insights", "tech_debt"): "title", ("insights", "recommendations"): "title",
    ("insights", "open_questions"): "question", ("insights", "start_here"): "path",
    ("change_guide", "how_to_add_feature"): None, ("change_guide", "definition_of_done"): None, ("change_guide", "pitfalls"): None,
    ("change_guide", "review_checklist"): None, ("change_guide", "patterns"): "name",
}


_NAT_KEYS = ("id", "machine_id", "name", "term", "title", "state", "transition", "symptom", "situation", "purpose", "message", "location", "path", "key", "rule", "concern", "command", "question", "test")


def _nat_key(d: dict):
    if "from" in d and "to" in d:
        return ("t", d.get("from"), d.get("to"), (d.get("trigger") or {}).get("name"))
    for k in _NAT_KEYS:
        if d.get(k) not in (None, ""):
            return (k, str(d[k]).lower())
    return ("json", json.dumps(d, sort_keys=True))


def _merge_obj(dst: dict, src: dict) -> dict:
    for k, v in src.items():
        if v in (None, "", [], {}):
            continue
        cur = dst.get(k)
        if isinstance(v, dict) and isinstance(cur, dict):
            _merge_obj(cur, v)
        elif isinstance(v, list) and isinstance(cur, list) and all(isinstance(x, str) for x in v + cur):
            dst[k] = list(dict.fromkeys(cur + v))
        elif isinstance(v, list) and isinstance(cur, list) and all(isinstance(x, dict) for x in v + cur):
            idx = {_nat_key(x): x for x in cur}
            for x in v:
                kk = _nat_key(x)
                if kk in idx:
                    _merge_obj(idx[kk], x)
                else:
                    cur.append(copy.deepcopy(x))
                    idx[kk] = cur[-1]
        else:
            dst[k] = copy.deepcopy(v)
    return dst


def _merge_list(dst: list, src: list, key: str | None) -> list:
    if key is None:
        for x in src:
            if x not in dst:
                dst.append(copy.deepcopy(x))
        return dst
    idx = {str(x.get(key)).lower(): x for x in dst if isinstance(x, dict)}
    for x in src:
        k = str(x.get(key)).lower()
        if k in idx:
            _merge_obj(idx[k], x)
        else:
            dst.append(copy.deepcopy(x))
            idx[k] = dst[-1]
    return dst


def merge_fragment(sysmap: dict, frag: dict) -> dict:
    """Merge a worker fragment. Findings / business rules are renumbered to stay unique."""
    frag = copy.deepcopy(frag)
    # renumber findings
    used = {f["id"] for f in sysmap.get("findings", [])}
    nxt = max([int(i.split("-")[1]) for i in used if re.match(r"SM-\d+$", i)] + [0]) + 1
    ren = {}
    for f in frag.get("findings", []):
        if f.get("id") in used or not re.match(r"SM-\d{3,}$", f.get("id", "")):
            ren[f.get("id")] = f"SM-{nxt:03d}"
            f["id"] = ren[f.get("id")]
            nxt += 1
        used.add(f["id"])
    if ren:
        for mc in frag.get("machines", []):
            mc["finding_ids"] = [ren.get(i, i) for i in mc.get("finding_ids", [])]
        for fc in frag.get("fix_candidates", []):
            fc["finding_ids"] = [ren.get(i, i) for i in fc.get("finding_ids", [])]
        for mc in frag.get("machines", []):
            for st in mc.get("testing", {}).get("suggested_tests", []):
                if st.get("finding"):
                    st["finding"] = ren.get(st["finding"], st["finding"])
            for sy in mc.get("debugging", {}).get("symptoms", []):
                sy["findings"] = [ren.get(i, i) for i in sy.get("findings", [])]
    sysmap.setdefault("findings", []).extend(frag.get("findings", []))
    _merge_list(sysmap.setdefault("machines", []), frag.get("machines", []), "id")
    for (sec, sub), key in _LIST_KEYS.items():
        if sub in frag.get(sec, {}):
            _merge_list(sysmap.setdefault(sec, {}).setdefault(sub, []), frag[sec][sub], key)
    for sec in ("architecture", "domain", "testing", "operations", "insights", "change_guide"):
        for k, v in frag.get(sec, {}).items():
            if (sec, k) not in _LIST_KEYS and v not in (None, "", [], {}):
                tgt = sysmap.setdefault(sec, {})
                if isinstance(v, dict) and isinstance(tgt.get(k), dict):
                    _merge_obj(tgt[k], v)
                elif isinstance(v, str) and tgt.get(k) and v not in tgt[k]:
                    tgt[k] = tgt[k] + "\n\n" + v if len(tgt[k]) < 4000 else tgt[k]
                else:
                    tgt[k] = copy.deepcopy(v)
    for k in ("unreviewed_candidates", "dismissed", "fix_candidates"):
        if frag.get(k):
            sysmap.setdefault(k, []).extend(frag[k])
    if frag.get("meta", {}).get("coverage"):
        cov = sysmap["meta"]["coverage"]
        for k, v in frag["meta"]["coverage"].items():
            if isinstance(v, int):
                cov[k] = cov.get(k, 0) + v
            elif isinstance(v, list):
                cov[k] = list(dict.fromkeys(cov.get(k, []) + v))
    return sysmap


# ------------------------------------------------------------------ finalize
def finalize(sysmap: dict) -> dict:
    m = sysmap
    arch = m.setdefault("architecture", {})
    dom = m.setdefault("domain", {})
    machines = m.setdefault("machines", [])
    findings = {f["id"]: f for f in m.setdefault("findings", [])}
    # traced hotspots leave unreviewed_candidates
    traced_files = {loc_file(w) for mc in machines for t in mc.get("transitions", []) for w in t.get("writers", [])} | {f for mc in machines for f in mc.get("files", [])}
    m["unreviewed_candidates"] = [c for c in m.get("unreviewed_candidates", []) if loc_file(c["location"]) not in traced_files]
    ep_by_name = defaultdict(list)
    for e in arch.get("entrypoints", []):
        ep_by_name[e.get("name", "")].append(e)
        ep_by_name[f"{e.get('method', '')} {e.get('name', '')}".strip()].append(e)
    topics = {q["name"]: q for q in arch.get("messaging", [])}
    tables = {t["name"].lower(): t for ds in arch.get("datastores", []) for t in ds.get("tables", [])}
    total = covered = partial = 0
    for mc in machines:
        for i, t in enumerate(mc.get("transitions", []), 1):
            t.setdefault("id", f"{mc['id']}:t{i}")
            name = t.get("trigger", {}).get("name", "")
            for e in ep_by_name.get(name, []):
                if mc["id"] not in e.setdefault("machines", []):
                    e["machines"].append(mc["id"])
            for tp in [name] + t.get("emits", []):
                if tp in topics and mc["id"] not in topics[tp].setdefault("machines", []):
                    topics[tp]["machines"].append(mc["id"])
        for tb in mc.get("tables", []):
            if tb.lower() in tables and mc["id"] not in tables[tb.lower()].setdefault("machines", []):
                tables[tb.lower()]["machines"].append(mc["id"])
        mc["finding_ids"] = sorted(set(mc.get("finding_ids", [])) | {f["id"] for f in findings.values() if f["machine_id"] == mc["id"]})
        cov = {c["transition"]: c for c in mc.get("testing", {}).get("coverage", [])}
        untested = []
        for t in mc.get("transitions", []):
            key = f"{t['from']}->{t['to']}"
            c = cov.get(t["id"]) or cov.get(key)
            status = c["status"] if c else ("covered" if t.get("tests") else "uncovered")
            total += 1
            covered += status == "covered"
            partial += status == "partial"
            if status == "uncovered":
                untested.append(key)
        mc["untested_transitions"] = list(dict.fromkeys(mc.get("untested_transitions", []) + untested))
        if "risk_score" not in mc:
            sev = {"money": 30, "security": 30, "data_integrity": 25, "user_visible": 15, "ops_only": 8, "cosmetic": 2}
            lab = {"confirmed": 1.0, "likely": 0.7, "smell": 0.3}
            s = sum(sev.get(findings[f]["impact"], 5) * lab.get(findings[f]["label"], 0.5) for f in mc["finding_ids"] if f in findings)
            s += {"implicit": 15, "partial": 8, "explicit": 0}.get(mc.get("explicitness"), 5)
            s += min(10, len(mc.get("untested_transitions", [])) * 2)
            mc["risk_score"] = int(min(100, s))
        mc.setdefault("doc", f"machines/{mc['id']}.md")
    m.setdefault("testing", {})["coverage_summary"] = {"transitions_total": total, "covered": covered, "partial": partial,
                                                       "uncovered": total - covered - partial,
                                                       "percent_covered": round(100 * covered / total, 1) if total else None}
    for cap in dom.get("capabilities", []):
        for mid in cap.get("machines", []):
            mc = next((x for x in machines if x["id"] == mid), None)
            if mc and cap["id"] not in mc.setdefault("capabilities", []):
                mc["capabilities"].append(cap["id"])
    order = {"confirmed": 0, "likely": 1, "smell": 2}
    impact = {"money": 0, "security": 0, "data_integrity": 1, "user_visible": 2, "ops_only": 3, "cosmetic": 4}
    for i, f in enumerate(sorted(m["findings"], key=lambda f: (order.get(f["label"], 3), impact.get(f["impact"], 5), f["id"])), 1):
        f["rank"] = i
    m["findings"].sort(key=lambda f: f["rank"])
    cov = m["meta"].setdefault("coverage", {})
    cov["candidates_traced"] = max(cov.get("candidates_traced", 0), len(traced_files & {loc_file(c["location"]) for c in m.get("unreviewed_candidates", [])}) + len(machines))
    if machines and m["meta"].get("mode") == "bootstrap":
        m["meta"]["mode"] = "full"
    m["meta"]["generated_at"] = now_iso()
    return m


# ------------------------------------------------------------------ validate
def validate(sysmap: dict) -> list[str]:
    msgs: list[str] = []
    try:
        import jsonschema  # type: ignore
        v = jsonschema.Draft202012Validator(load_json(SCHEMA_PATH))
        msgs += [f"schema: {'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message[:300]}" for e in v.iter_errors(sysmap)]
    except ImportError:
        msgs.append("(info) jsonschema not installed; built-in checks only (pip install jsonschema for full validation)")
        for k in ("schema_version", "meta", "architecture", "machines", "findings"):
            if k not in sysmap:
                msgs.append(f"missing top-level key '{k}'")
    ids = [m.get("id") for m in sysmap.get("machines", [])]
    for d in {i for i in ids if ids.count(i) > 1}:
        msgs.append(f"duplicate machine id {d}")
    idset = set(ids)
    units = {u["id"] for u in sysmap.get("architecture", {}).get("units", [])}
    fids = {f["id"] for f in sysmap.get("findings", [])}
    caps = {c["id"] for c in sysmap.get("domain", {}).get("capabilities", [])}
    rules = {r["id"] for r in sysmap.get("domain", {}).get("business_rules", [])}
    for mc in sysmap.get("machines", []):
        mid = mc.get("id")
        if units and mc.get("unit") not in units:
            msgs.append(f"{mid}: unit '{mc.get('unit')}' not in architecture.units")
        states = {s.get("name") for s in mc.get("states", [])}
        for t in mc.get("transitions", []):
            for end in ("from", "to"):
                if t.get(end) not in states and t.get(end) != "*":
                    msgs.append(f"{mid}: transition {t.get('from')}->{t.get('to')} uses undefined state '{t.get(end)}'")
            for w in t.get("writers", []):
                if not LOC_RX.match(w):
                    msgs.append(f"{mid}: writer '{w}' is not path:line")
        if not any(s.get("initial") for s in mc.get("states", [])):
            msgs.append(f"(warn) {mid}: no initial state marked")
        for p in mc.get("parts", []):
            if p.get("machine_id") not in idset and p.get("role") != "external":
                msgs.append(f"{mid}: part '{p.get('machine_id')}' not found")
        for f in mc.get("finding_ids", []):
            if f not in fids:
                msgs.append(f"{mid}: finding '{f}' not in findings")
        for c in mc.get("capabilities", []):
            if caps and c not in caps:
                msgs.append(f"(warn) {mid}: capability '{c}' not in domain.capabilities")
        for r in mc.get("business_rules", []):
            if rules and r not in rules:
                msgs.append(f"(warn) {mid}: business rule '{r}' not in domain.business_rules")
        if not mc.get("invariants"):
            msgs.append(f"(warn) {mid}: no invariants (consumers rely on them)")
        if not mc.get("testing"):
            msgs.append(f"(warn) {mid}: no testing context")
    for f in sysmap.get("findings", []):
        if f.get("machine_id") not in idset:
            msgs.append(f"{f.get('id')}: machine_id '{f.get('machine_id')}' not found")
        if f.get("label") == "likely" and not f.get("unverified_step"):
            msgs.append(f"(warn) {f.get('id')}: likely finding without unverified_step")
    for c in sysmap.get("domain", {}).get("capabilities", []):
        for mid in c.get("machines", []):
            if mid not in idset:
                msgs.append(f"{c['id']}: machine '{mid}' not found")
    return msgs


def build_lookup(sysmap: dict) -> dict:
    """Flat inverted index for non-Python consumers: token -> [kind:id]."""
    idx = Index(sysmap)
    inv: dict[str, set] = defaultdict(set)
    files: dict[str, set] = defaultdict(set)
    for e in idx.entities:
        for t in e["bag"]:
            inv[t].add(f"{e['kind']}:{e['id']}")
        for f in e["files"]:
            files[f].add(f"{e['kind']}:{e['id']}")
    return {"_meta": {"commit": [r.get("commit") for r in sysmap.get("meta", {}).get("repos", [])], "generated_at": now_iso(),
                      "format": "token -> ['kind:id']; files -> ['kind:id']"},
            "tokens": {k: sorted(v) for k, v in sorted(inv.items())}, "files": {k: sorted(v) for k, v in sorted(files.items())}}


# ------------------------------------------------------------------ context packs
class Context:
    def __init__(self, sysmap: dict, map_path: str | Path | None = None, repo_root: str | Path | None = None):
        self.m = sysmap
        self.path = Path(map_path) if map_path else None
        self.root = Path(repo_root) if repo_root else (self._guess_root())
        self.idx = Index(sysmap)
        self.machines = {mc["id"]: mc for mc in sysmap.get("machines", [])}
        self.findings = {f["id"]: f for f in sysmap.get("findings", [])}
        dom = sysmap.get("domain", {})
        self.caps = {c["id"]: c for c in dom.get("capabilities", [])}
        self.rules = {r["id"]: r for r in dom.get("business_rules", [])}
        self.units = {u["id"]: u for u in sysmap.get("architecture", {}).get("units", [])}
        self.eps = {e["id"]: e for e in sysmap.get("architecture", {}).get("entrypoints", [])}

    def _guess_root(self):
        if self.path:
            for d in [self.path.parent, *self.path.parents]:
                if (d / ".git").exists():
                    return d
            return self.path.parent.parent.parent if self.path.parent.name == "system-map" else self.path.parent
        return Path.cwd()

    @property
    def commit(self) -> str:
        return (self.m.get("meta", {}).get("repos") or [{}])[0].get("commit", "")

    # -------------------------------------------------- shared helpers
    def stale(self, files: list[str]) -> list[str]:
        files = sorted({loc_file(f) for f in files if f and "//" not in f})
        if not self.commit or self.commit == "unknown" or not files:
            return []
        out = git(self.root, "diff", "--name-only", f"{self.commit}..HEAD", "--", *files[:200])
        return [l for l in (out or "").splitlines() if l.strip()]

    def recent_changes(self, files: list[str], days=60, n=12) -> list[str]:
        files = sorted({loc_file(f) for f in files if f and "//" not in f})[:100]
        if not files:
            return []
        out = git(self.root, "log", f"--since={days}.days", f"-n{n}", "--pretty=format:%h %ad %s", "--date=short", "--", *files)
        return [l for l in (out or "").splitlines() if l.strip()]

    def machine_files(self, mc: dict) -> list[str]:
        fs = list(mc.get("files", []))
        for t in mc.get("transitions", []):
            fs += [loc_file(w) for w in t.get("writers", [])]
        fs += [loc_file(r["location"]) for r in mc.get("readers", [])]
        return list(dict.fromkeys(fs))

    def tests_for_files(self, files: list[str]) -> list[str]:
        fs = {loc_file(f) for f in files}
        out = []
        for tm in self.m.get("testing", {}).get("test_map", []):
            if fs & set(tm.get("covers", [])):
                out.append(tm["test"])
        return list(dict.fromkeys(out))

    def dependents(self, unit_ids: set[str]) -> list[dict]:
        return [d for d in self.m.get("architecture", {}).get("dependencies", []) if d.get("to") in unit_ids and d.get("from") not in unit_ids]

    def co_change(self, files: list[str]) -> list[dict]:
        fs = {loc_file(f) for f in files}
        return [c for c in self.m.get("insights", {}).get("co_change", []) if (c.get("a") in fs) != (c.get("b") in fs)][:10]

    def resolve(self, hits: list[dict]) -> dict:
        """Group search hits into machine / capability / rule / entrypoint / unit ids with scores and reasons."""
        g = {"machines": Counter(), "capabilities": Counter(), "rules": Counter(), "entrypoints": Counter(), "units": Counter(),
             "findings": Counter(), "terms": Counter(), "runbooks": Counter(), "decisions": Counter(), "tables": Counter(), "topics": Counter()}
        why = defaultdict(set)
        kmap = {"capability": "capabilities", "rule": "rules", "entrypoint": "entrypoints", "unit": "units", "finding": "findings",
                "term": "terms", "runbook": "runbooks", "decision": "decisions", "table": "tables", "topic": "topics"}
        for h in hits:
            if h["kind"] in kmap:
                g[kmap[h["kind"]]][h["id"]] += h["score"]
            for mid in h["machines"]:
                if mid in self.machines:
                    g["machines"][mid] += h["score"] * (1.0 if h["kind"] == "machine" else 0.6)
                    why[mid].add(f"{h['kind']}:{h['title'][:40]}")
        for cid, s in list(g["capabilities"].items()):
            for mid in self.caps.get(cid, {}).get("machines", []):
                if mid in self.machines:
                    g["machines"][mid] += s * 0.5
                    why[mid].add(f"capability:{cid}")
        return {"groups": g, "why": why}

    def _top(self, counter: Counter, n: int, min_ratio=0.25) -> list[str]:
        items = counter.most_common()
        if not items:
            return []
        top = items[0][1]
        return [k for k, v in items[:n] if v >= top * min_ratio]

    # -------------------------------------------------- packs
    def overview(self) -> dict:
        a = self.m.get("architecture", {})
        return {"title": self.m.get("meta", {}).get("title", ""), "commit": self.commit, "summary": a.get("summary", ""), "style": a.get("style", ""),
                "units": [{"id": u["id"], "kind": u.get("kind"), "responsibility": u.get("responsibility", ""), "stack": u.get("stack", [])} for u in a.get("units", [])],
                "tech_stack": [f"{t['category']}: {t['technology']}" for t in a.get("tech_stack", [])],
                "machines": [{"id": mc["id"], "name": mc.get("name"), "risk": mc.get("risk_score"), "explicitness": mc.get("explicitness")} for mc in self.m.get("machines", [])],
                "capabilities": [{"id": c["id"], "name": c["name"]} for c in self.m.get("domain", {}).get("capabilities", [])],
                "top_findings": [{"id": f["id"], "label": f["label"], "impact": f["impact"], "title": f["title"]} for f in self.m.get("findings", [])[:10]],
                "start_here": self.m.get("insights", {}).get("start_here", [])[:10],
                "commands": [c for c in a.get("commands", []) if c.get("purpose") in ("test", "build", "run", "lint")][:15],
                "coverage": self.m.get("meta", {}).get("coverage", {}), "test_coverage": self.m.get("testing", {}).get("coverage_summary", {})}

    def machine_brief(self, mid: str, detail=False) -> dict:
        mc = self.machines[mid]
        b = {"id": mid, "name": mc.get("name"), "unit": mc.get("unit"), "kind": mc.get("kind"), "explicitness": mc.get("explicitness"),
             "summary": mc.get("summary", ""), "risk_score": mc.get("risk_score"),
             "states": [s["name"] + (" (initial)" if s.get("initial") else "") + (" (terminal)" if s.get("terminal") else "") + ("" if s.get("intended", True) else " [UNINTENDED]") for s in mc.get("states", [])],
             "transitions": [{"id": t.get("id"), "from": t["from"], "to": t["to"], "trigger": f"{t['trigger']['type']}:{t['trigger']['name']}",
                              "guard": t.get("guard", ""), "enforced_by": t.get("guard_enforcement", "unknown"), "writers": t["writers"],
                              "emits": t.get("emits", []), "tests": t.get("tests", [])} for t in mc.get("transitions", [])],
             "readers": mc.get("readers", []), "invariants": mc.get("invariants", []), "contracts": mc.get("contracts", []), "parts": mc.get("parts", []),
             "open_findings": [{"id": f, "label": self.findings[f]["label"], "impact": self.findings[f]["impact"], "title": self.findings[f]["title"]}
                               for f in mc.get("finding_ids", []) if f in self.findings],
             "tables": mc.get("tables", []), "doc": mc.get("doc", "")}
        if detail:
            b.update({k: mc.get(k) for k in ("carriers", "testing", "observability", "debugging", "change_guide", "business_rules", "capabilities", "diagram_mermaid") if mc.get(k)})
        return b

    def ticket(self, text: str = "", files: list[str] | None = None, top=4) -> dict:
        hits = self.idx.search(text, limit=60) if text else []
        if files:
            hits += self.idx.by_files(files)
        r = self.resolve(hits)
        g = r["groups"]
        mids = self._top(g["machines"], top)
        cap_ids = self._top(g["capabilities"], 4)
        for mid in mids:
            for c in self.machines[mid].get("capabilities", []):
                if c not in cap_ids and c in self.caps:
                    cap_ids.append(c)
        rule_ids = list(dict.fromkeys(self._top(g["rules"], 6, 0.3) + [rid for c in cap_ids for rid in self.caps[c].get("business_rules", [])]
                                      + [rid for mid in mids for rid in self.machines[mid].get("business_rules", [])]))
        unit_ids = list(dict.fromkeys([self.machines[m_].get("unit") for m_ in mids] + [u for c in cap_ids for u in self.caps[c].get("units", [])]
                                      + self._top(g["units"], 3, 0.5)))
        ep_ids = list(dict.fromkeys(self._top(g["entrypoints"], 6, 0.4) + [e for c in cap_ids for e in self.caps[c].get("entrypoints", [])]))
        # files likely to change
        change = Counter()
        reasons = defaultdict(set)
        for mid in mids:
            mc = self.machines[mid]
            for t in mc.get("transitions", []):
                for w in t["writers"]:
                    change[loc_file(w)] += 3
                    reasons[loc_file(w)].add(f"writer {mid} {t['from']}->{t['to']}")
            for rd in mc.get("readers", []):
                change[loc_file(rd["location"])] += 1
                reasons[loc_file(rd["location"])].add(f"reader of {mid} ({rd['kind']})")
            for ep in mc.get("change_guide", {}).get("extension_points", []):
                change[loc_file(ep["location"])] += 2
                reasons[loc_file(ep["location"])].add(f"extension point: {ep['description'][:50]}")
        for c in cap_ids:
            for f in self.caps[c].get("files", []):
                change[loc_file(f)] += 2
                reasons[loc_file(f)].add(f"capability {c}")
        for rid in rule_ids:
            for f in self.rules.get(rid, {}).get("enforced_at", []):
                change[loc_file(f)] += 2
                reasons[loc_file(f)].add(f"enforces {rid}")
        for e in ep_ids:
            if self.eps.get(e, {}).get("loc"):
                change[loc_file(self.eps[e]["loc"])] += 1
                reasons[loc_file(self.eps[e]["loc"])].add(f"entrypoint {self.eps[e].get('method', '')} {self.eps[e].get('name', '')}")
        for f in files or []:
            change[f] += 5
            reasons[f].add("named in request")
        change_files = [{"file": f, "why": sorted(reasons[f])[:4]} for f, _ in change.most_common(15)]
        all_files = [c["file"] for c in change_files]
        tests = self.tests(machine_ids=mids, files=all_files, compact=True)
        dependents = self.dependents(set(unit_ids))
        consumers = [c for mid in mids for c in self.machines[mid].get("contracts", []) if c.get("consumers")]
        cg = self.m.get("change_guide", {})
        dod = list(cg.get("definition_of_done", []))
        for mid in mids:
            mc = self.machines[mid]
            dod.append(f"[{mid}] every listed invariant still holds; state writes go through the existing writers/transition point")
            if mc.get("readers"):
                dod.append(f"[{mid}] if a state/transition is added: update all {len(mc['readers'])} readers listed")
            if any(c.get("consumers") for c in mc.get("contracts", [])):
                dod.append(f"[{mid}] cross-boundary consumers checked for new/changed events or enum values")
        dod.append("tests added/updated for every transition touched; PR description has a 'State machines touched' section")
        return {"kind": "ticket_context", "map_commit": self.commit, "query": text[:300], "files": files or [],
                "matched": {"machines": {m_: sorted(r["why"][m_])[:6] for m_ in mids}, "capabilities": cap_ids, "rules": rule_ids,
                            "entrypoints": ep_ids, "units": unit_ids, "terms": self._top(g["terms"], 5), "decisions": self._top(g["decisions"], 3)},
                "capabilities": [self.caps[c] for c in cap_ids],
                "business_rules": [self.rules[x] for x in rule_ids if x in self.rules],
                "glossary": [t for t in self.m.get("domain", {}).get("glossary", []) if "term:" + t["term"] in self._top(g["terms"], 5)],
                "units": [{"id": u, "responsibility": self.units.get(u, {}).get("responsibility", ""), "conventions": self.units.get(u, {}).get("conventions", []),
                           "stack": self.units.get(u, {}).get("stack", [])} for u in unit_ids if u],
                "entrypoints": [self.eps[e] for e in ep_ids if e in self.eps],
                "machines": [self.machine_brief(m_) for m_ in mids],
                "files_likely_to_change": change_files,
                "blast_radius": {"dependent_units": dependents[:15], "event_consumers": consumers[:15], "co_change_partners": self.co_change(all_files)},
                "decisions": [d for d in self.m.get("architecture", {}).get("decisions", []) if d["id"] in self._top(g["decisions"], 3)],
                "patterns": cg.get("patterns", []), "pitfalls": cg.get("pitfalls", []) + [p for m_ in mids for p in self.machines[m_].get("change_guide", {}).get("pitfalls", [])],
                "tests": tests, "definition_of_done": dod, "stale_files_since_map": self.stale(all_files)}

    def files(self, files: list[str]) -> dict:
        return self.ticket("", files)

    def tests(self, target: str = "", machine_ids: list[str] | None = None, files: list[str] | None = None, compact=False) -> dict:
        mids = list(machine_ids or [])
        files = list(files or [])
        if target:
            if target in self.machines:
                mids.append(target)
            elif re.search(r"[/\\]|\.\w{1,5}(:\d+)?$", target):
                files.append(loc_file(target))
                mids += [h["machines"][0] for h in self.idx.by_files([loc_file(target)]) if h["machines"]][:3]
            else:
                r = self.resolve(self.idx.search(target, limit=40))
                mids += self._top(r["groups"]["machines"], 3)
        mids = list(dict.fromkeys(m_ for m_ in mids if m_ in self.machines))
        t = self.m.get("testing", {})
        out = {"kind": "test_context", "map_commit": self.commit, "machines": [], "frameworks": t.get("frameworks", []),
               "commands": t.get("commands", []), "conventions": t.get("conventions", []), "existing_tests_for_files": [],
               "fixtures": [], "suggested_tests": []}
        for mid in mids:
            mc = self.machines[mid]
            mt = mc.get("testing", {})
            cov = mt.get("coverage") or [{"transition": f"{x['from']}->{x['to']}", "status": "covered" if x.get("tests") else "uncovered", "tests": x.get("tests", [])}
                                         for x in mc.get("transitions", [])]
            sugg = list(mt.get("suggested_tests", []))
            for fid in mc.get("finding_ids", []):
                f = self.findings.get(fid)
                if f and f.get("regression_test") and not any(s.get("finding") == fid for s in sugg):
                    sugg.append({"title": f"Regression: {f['title'][:80]}", "type": "integration", "finding": fid, "priority": "p0" if f["label"] == "confirmed" else "p1",
                                 "given": "see finding sequence", "when": " -> ".join(s["step"] for s in f["sequence"])[:300], "then": f["regression_test"]})
            for x in mc.get("transitions", []):
                key = f"{x['from']}->{x['to']}"
                if key in mc.get("untested_transitions", []) and not any(s.get("transition") in (key, x.get("id")) for s in sugg):
                    sugg.append({"title": f"{mc.get('name', mid)}: {key} via {x['trigger']['name']}", "type": "unit", "transition": key, "priority": "p1",
                                 "given": f"a record in state '{x['from']}'" + (f" (setup: {self._setup(mc, x['from'])})" if self._setup(mc, x['from']) else ""),
                                 "when": f"{x['trigger']['type']} '{x['trigger']['name']}' occurs", "then": f"state is '{x['to']}'" + (f", emits {', '.join(x.get('emits', []))}" if x.get("emits") else "")
                                 + (f"; guard '{x.get('guard')}' is enforced (try the event from a wrong state)" if x.get("guard") else "")})
            for c in mc.get("contracts", []):
                if c.get("consumers") and not any(s.get("type") == "contract" and c["name"] in s.get("title", "") for s in sugg):
                    sugg.append({"title": f"Contract: {c['name']} payload/enum values accepted by all consumers", "type": "contract", "priority": "p2",
                                 "given": f"producer schema for {c['name']}", "when": "a new state/enum value is emitted", "then": "every consumer handles it (no DLQ, no silent drop)"})
            out["machines"].append({"id": mid, "name": mc.get("name"), "states": [s["name"] for s in mc.get("states", [])], "coverage": cov,
                                    "state_setup": mt.get("state_setup", []), "fixtures": mt.get("fixtures", []), "frameworks": mt.get("frameworks", []),
                                    "commands": mt.get("commands", []), "tests": mc.get("tests", []), "invariants": mc.get("invariants", [])})
            out["suggested_tests"] += [dict(s, machine=mid) for s in sugg]
            files += self.machine_files(mc)
        out["existing_tests_for_files"] = self.tests_for_files(files)[:40]
        units = {self.machines[m_].get("unit") for m_ in mids}
        out["fixtures"] = [f for f in t.get("fixtures", []) if not units or f.get("unit") in units][:30]
        prio = {"p0": 0, "p1": 1, "p2": 2}
        out["suggested_tests"].sort(key=lambda s: prio.get(s.get("priority", "p2"), 3))
        if compact:
            return {"existing": list(dict.fromkeys([x for mm in out["machines"] for x in mm["tests"]] + out["existing_tests_for_files"]))[:20],
                    "commands": [c.get("command") for c in out["commands"]][:6] + [c for mm in out["machines"] for c in mm["commands"]][:6],
                    "suggested": [{"title": s["title"], "type": s.get("type"), "priority": s.get("priority")} for s in out["suggested_tests"][:12]],
                    "state_setup": [dict(s, machine=mm["id"]) for mm in out["machines"] for s in mm["state_setup"]][:12]}
        return out

    @staticmethod
    def _setup(mc, state):
        for s in mc.get("testing", {}).get("state_setup", []):
            if s["state"] == state:
                return s["recipe"]
        return ""

    def debug(self, symptom: str, files: list[str] | None = None) -> dict:
        hits = self.idx.search(symptom, limit=80)
        log_hits = []
        for mc in self.m.get("machines", []):
            for lg in mc.get("observability", {}).get("logs", []):
                rx = _template_rx(lg.get("message", ""))
                if rx and rx.search(symptom):
                    log_hits.append({"machine": mc["id"], **lg})
                    hits.append({"kind": "log", "id": lg.get("message"), "title": lg.get("message"), "score": 25.0, "machines": [mc["id"]], "files": [], "extra": {}})
            for er in mc.get("observability", {}).get("errors", []):
                if er.get("name") and er["name"] in symptom:
                    hits.append({"kind": "error", "id": er["name"], "title": er["name"], "score": 25.0, "machines": [mc["id"]], "files": [], "extra": {}})
            for s in mc.get("states", []):
                if re.search(r"\b" + re.escape(s["name"]) + r"\b", symptom, re.I):
                    hits.append({"kind": "state", "id": s["name"], "title": s["name"], "score": 3.0, "machines": [mc["id"]], "files": [], "extra": {}})
        if files:
            hits += self.idx.by_files(files)
        r = self.resolve(hits)
        mids = self._top(r["groups"]["machines"], 3, 0.45)
        stuck_words = re.search(r"stuck|hang|never|pending|forever|not (?:progress|complet|updat)|timeout|stale", symptom, re.I)
        dup_words = re.search(r"twice|double|duplicate|again|repeated|two (?:emails|charges)", symptom, re.I)
        out = {"kind": "debug_context", "map_commit": self.commit, "symptom": symptom[:500], "matched_logs": log_hits[:10], "machines": []}
        involved = []
        for mid in mids:
            mc = self.machines[mid]
            dbg = mc.get("debugging", {})
            fs = [self.findings[f] for f in mc.get("finding_ids", []) if f in self.findings]
            if stuck_words:
                fs.sort(key=lambda f: f["class"] not in ("stuck_state", "missing_transition", "orphan_transition", "retry_timer", "error_path"))
            elif dup_words:
                fs.sort(key=lambda f: f["class"] not in ("double_apply", "check_then_act", "stale_result"))
            executors = [{"transition": f"{t['from']}->{t['to']}", "trigger": f"{t['trigger']['type']}:{t['trigger']['name']}", "writers": t["writers"]}
                         for t in mc.get("transitions", []) if t["trigger"]["type"] in ("job", "timer", "event", "webhook", "callback")]
            involved += self.machine_files(mc)
            out["machines"].append({
                "id": mid, "name": mc.get("name"), "why_matched": sorted(r["why"][mid])[:6], "summary": mc.get("summary", ""),
                "states": [{"name": s["name"], "encoding": s.get("encoding"), "max_dwell": s.get("max_dwell", ""), "intended": s.get("intended", True)} for s in mc.get("states", [])],
                "symptoms": dbg.get("symptoms", []), "likely_findings": [{k: f.get(k) for k in ("id", "class", "label", "impact", "title", "consequence", "detect_in_prod", "smallest_fix")} for f in fs[:5]],
                "diagnostic_queries": dbg.get("queries", []), "stuck_detectors": dbg.get("stuck_detectors", []), "repair": dbg.get("repair", []),
                "observability": mc.get("observability", {}), "async_executors_to_check": executors,
                "transitions": [{"from": t["from"], "to": t["to"], "trigger": t["trigger"]["name"], "writers": t["writers"], "guard": t.get("guard", ""), "enforced_by": t.get("guard_enforcement", "")} for t in mc.get("transitions", [])],
                "contracts": mc.get("contracts", []), "invariants": mc.get("invariants", [])})
        out["runbooks"] = [rb for rb in self.m.get("operations", {}).get("runbooks", []) if set(rb.get("machines", [])) & set(mids) or "runbook:" + slug(rb["title"]) in r["groups"]["runbooks"]]
        out["recent_changes"] = self.recent_changes(involved)
        out["stale_files_since_map"] = self.stale(involved)
        out["next_steps"] = ["Confirm which state the affected record is in (diagnostic_queries / stuck_detectors).",
                             "Compare with the transition table: which trigger should have moved it, and did its executor run (logs/metrics/spans)?",
                             "Check likely_findings: does the failing sequence match one of them?",
                             "Check recent_changes on the writer/reader files.",
                             "Use 'repair' steps only after the root cause is confirmed; prefer the transition point over manual SQL."]
        return out

    def feature(self, description: str) -> dict:
        t = self.ticket(description, top=5)
        cg = self.m.get("change_guide", {})
        mids = list(t["matched"]["machines"])
        return {"kind": "feature_context", "map_commit": self.commit, "description": description[:500],
                "related_capabilities": t["capabilities"], "business_rules": t["business_rules"], "units": t["units"],
                "how_to_add_feature": cg.get("how_to_add_feature", []), "patterns": cg.get("patterns", []),
                "layering_rules": self.m.get("architecture", {}).get("layering_rules", []),
                "crosscutting": self.m.get("architecture", {}).get("crosscutting", []),
                "machines": [dict(self.machine_brief(m_), change_guide=self.machines[m_].get("change_guide", {})) for m_ in mids],
                "contracts_to_review": [c for m_ in mids for c in self.machines[m_].get("contracts", [])],
                "feature_flags": self.m.get("operations", {}).get("feature_flags", [])[:20],
                "files_likely_to_change": t["files_likely_to_change"], "blast_radius": t["blast_radius"], "decisions": t["decisions"],
                "tests": t["tests"], "definition_of_done": t["definition_of_done"] + cg.get("review_checklist", []),
                "docs_to_update": ["docs/system-map (run incremental refresh after merge)"] + [self.machines[m_].get("doc", "") for m_ in mids],
                "stale_files_since_map": t["stale_files_since_map"]}

    def findings_list(self, label=None, impact=None, machine=None) -> list[dict]:
        return [f for f in self.m.get("findings", []) if (not label or f["label"] == label) and (not impact or f["impact"] == impact)
                and (not machine or f["machine_id"] == machine)]

    def status(self) -> dict:
        changed = git(self.root, "diff", "--name-only", f"{self.commit}..HEAD") if self.commit and self.commit != "unknown" else None
        changed = [l for l in (changed or "").splitlines() if l]
        affected = {mid for mid, mc in self.machines.items() if set(self.machine_files(mc)) & set(changed)}
        return {"map": str(self.path) if self.path else None, "map_commit": self.commit, "generated_at": self.m.get("meta", {}).get("generated_at"),
                "head": (git(self.root, "rev-parse", "HEAD") or "").strip(), "files_changed_since_map": len(changed),
                "machines_possibly_stale": sorted(affected), "coverage": self.m.get("meta", {}).get("coverage", {}),
                "advice": "run the skill in incremental mode" if affected else "map is current for all mapped machines"}


def _template_rx(msg: str):
    """'Order %s stuck in {state}' -> regex matching concrete log lines."""
    if not msg or len(msg) < 8:
        return None
    parts = re.split(r"\{[^}]*\}|%[-#0 +]*\d*(?:\.\d+)?[sdifrxXoegp]|\$\{[^}]*\}|<[^>]+>|\{\}", msg)
    lit = [re.escape(p.strip()) for p in parts if len(p.strip()) >= 3]
    if not lit or sum(len(p) for p in lit) < 8:
        return None
    try:
        return re.compile(r".{0,200}?".join(lit), re.I)
    except re.error:
        return None


# ------------------------------------------------------------------ markdown rendering
def _tbl(rows: list[list], head: list[str]) -> str:
    if not rows:
        return "_none_\n"
    esc = lambda x: str(x).replace("|", "\\|").replace("\n", " ")
    return "| " + " | ".join(head) + " |\n|" + "---|" * len(head) + "\n" + "\n".join("| " + " | ".join(esc(c) for c in r) + " |" for r in rows) + "\n"


def mermaid_for(mc: dict) -> str:
    if mc.get("diagram_mermaid"):
        return mc["diagram_mermaid"]
    ident = lambda s: re.sub(r"\W", "_", s) or "S"
    lines = ["stateDiagram-v2"]
    for s in mc.get("states", []):
        if s.get("initial"):
            lines.append(f"    [*] --> {ident(s['name'])}")
    for t in mc.get("transitions", []):
        if t["from"] == "*":
            continue
        lines.append(f"    {ident(t['from'])} --> {ident(t['to'])}: {t['trigger']['name'][:40].replace(':', ' ')}")
    for s in mc.get("states", []):
        if s.get("terminal"):
            lines.append(f"    {ident(s['name'])} --> [*]")
    bad = [ident(s["name"]) for s in mc.get("states", []) if s.get("intended") is False]
    if bad:
        lines.append("    classDef bad fill:#fde2e1,stroke:#c0392b,color:#7b241c")
        lines.append(f"    class {','.join(bad)} bad")
    return "\n".join(lines)


def render_pack_md(pack: dict) -> str:
    k = pack.get("kind")
    out = []
    j = lambda x: ", ".join(map(str, x)) if x else "-"
    if k in ("ticket_context", "feature_context"):
        out.append(f"## {'Feature' if k == 'feature_context' else 'Ticket'} context (system map @ {pack['map_commit'][:12]})\n")
        out.append("> Treat **invariants** and **business rules** as hard constraints. Route state writes through the listed writers. "
                   "If you add a state, transition or event, update every reader and consumer listed.\n")
        caps = pack.get("capabilities") or pack.get("related_capabilities") or []
        if caps:
            out.append("### Capabilities\n" + "\n".join(f"- **{c['id']} {c['name']}**: {c.get('description', '')}" + (f"\n  - flow: {' → '.join(c['flow'])}" if c.get("flow") else "") for c in caps) + "\n")
        if pack.get("business_rules"):
            out.append("### Business rules\n" + "\n".join(f"- **{r['id']}** ({r.get('kind', '')}): {r['rule']}. Enforced at {j(r.get('enforced_at'))}; tests {j(r.get('tests'))}" for r in pack["business_rules"]) + "\n")
        if pack.get("units"):
            out.append("### Units & conventions\n" + "\n".join(f"- **{u['id']}**: {u.get('responsibility', '')}" + "".join(f"\n  - {c}" for c in u.get("conventions", [])) for u in pack["units"]) + "\n")
        for mc in pack.get("machines", []):
            out.append(_machine_md(mc))
        if pack.get("entrypoints"):
            out.append("### Entrypoints\n" + _tbl([[e.get("method", ""), e["name"], e.get("loc", ""), e.get("handler", "")] for e in pack["entrypoints"]], ["Method", "Name", "Location", "Handler"]))
        if pack.get("files_likely_to_change"):
            out.append("### Files likely to change\n" + "\n".join(f"- `{f['file']}`: {'; '.join(f['why'])}" for f in pack["files_likely_to_change"]) + "\n")
        br = pack.get("blast_radius", {})
        if any(br.values()):
            out.append("### Blast radius")
            if br.get("dependent_units"):
                out.append("- Dependent units: " + j(sorted({f"{d['from']} ({d['type']})" for d in br["dependent_units"]})))
            if br.get("event_consumers"):
                out.append("- Event consumers: " + j(f"{c['name']} → {len(c.get('consumers', []))} consumer(s)" for c in br["event_consumers"]))
            if br.get("co_change_partners"):
                out.append("- Usually changed together: " + j(f"{c['a']} + {c['b']} ({c['count']}x)" for c in br["co_change_partners"]))
            out.append("")
        if pack.get("how_to_add_feature"):
            out.append("### How to add a feature here\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(pack["how_to_add_feature"], 1)) + "\n")
        if pack.get("patterns"):
            out.append("### Patterns to follow\n" + "\n".join(f"- **{p['name']}**: {p['description']}" + (f" (e.g. `{p['example']}`)" if p.get("example") else "") for p in pack["patterns"]) + "\n")
        if pack.get("pitfalls"):
            out.append("### Pitfalls\n" + "\n".join(f"- {p}" for p in pack["pitfalls"]) + "\n")
        t = pack.get("tests", {})
        if t:
            out.append("### Tests")
            out.append(f"- Existing: {j(t.get('existing'))}\n- Commands: {j(t.get('commands'))}")
            for s in t.get("state_setup", []):
                out.append(f"- Setup `{s['machine']}` in **{s['state']}**: {s['recipe']}")
            for s in t.get("suggested", []):
                out.append(f"- [ ] ({s.get('priority', '')}/{s.get('type', '')}) {s['title']}")
            out.append("")
        if pack.get("definition_of_done"):
            out.append("### Definition of done\n" + "\n".join(f"- [ ] {d}" for d in pack["definition_of_done"]) + "\n")
    elif k == "test_context":
        out.append(f"## Test context (system map @ {pack['map_commit'][:12]})\n")
        out.append("Frameworks: " + j([f["name"] for f in pack.get("frameworks", [])]) + "  \nCommands: " + j([f"`{c['command']}`" for c in pack.get("commands", [])]) + "\n")
        if pack.get("conventions"):
            out.append("Conventions:\n" + "\n".join(f"- {c}" for c in pack["conventions"]) + "\n")
        for mc in pack.get("machines", []):
            out.append(f"### {mc['name']} `{mc['id']}`")
            out.append(_tbl([[c["transition"], c["status"], j(c.get("tests"))] for c in mc["coverage"]], ["Transition", "Coverage", "Tests"]))
            if mc.get("state_setup"):
                out.append("State setup recipes:\n" + "\n".join(f"- **{s['state']}**: {s['recipe']}" + (f" (`{s['location']}`)" if s.get("location") else "") for s in mc["state_setup"]) + "\n")
            if mc.get("fixtures"):
                out.append("Fixtures: " + j(f"`{f['name']}`" + (f" → {f['creates_state']}" if f.get("creates_state") else "") for f in mc["fixtures"]) + "\n")
            if mc.get("invariants"):
                out.append("Invariants to assert:\n" + "\n".join(f"- {i}" for i in mc["invariants"]) + "\n")
        if pack.get("suggested_tests"):
            out.append("### Suggested tests")
            for s in pack["suggested_tests"]:
                out.append(f"- [ ] **{s['title']}** ({s.get('priority', '')}, {s.get('type', '')}{', ' + s['file_hint'] if s.get('file_hint') else ''})\n"
                           f"  - Given {s['given']}\n  - When {s['when']}\n  - Then {s['then']}")
            out.append("")
        if pack.get("existing_tests_for_files"):
            out.append("Existing tests touching these files: " + j(f"`{x}`" for x in pack["existing_tests_for_files"]) + "\n")
    elif k == "debug_context":
        out.append(f"## Debug context (system map @ {pack['map_commit'][:12]})\n\nSymptom: _{pack['symptom']}_\n")
        if pack.get("matched_logs"):
            out.append("Log templates matched: " + j(f"`{l['message']}` ({l.get('location', '')})" for l in pack["matched_logs"]) + "\n")
        for mc in pack.get("machines", []):
            out.append(f"### {mc['name']} `{mc['id']}`\n_matched: {j(mc['why_matched'])}_\n\n{mc.get('summary', '')}\n")
            out.append(_tbl([[s["name"], s.get("encoding", ""), s.get("max_dwell", ""), "" if s.get("intended", True) else "UNINTENDED"] for s in mc["states"]], ["State", "Encoding", "Max dwell", ""]))
            if mc.get("likely_findings"):
                out.append("Likely causes (known findings):\n" + "\n".join(f"- **{f['id']}** [{f['label']}/{f['impact']}/{f['class']}] {f['title']}" + (f"\n  - detect: {f['detect_in_prod']}" if f.get("detect_in_prod") else "") for f in mc["likely_findings"]) + "\n")
            for s in mc.get("symptoms", []):
                out.append(f"- Symptom **{s['symptom']}**: causes {j(s.get('likely_causes'))}; checks {j(s.get('checks'))}")
            if mc.get("diagnostic_queries") or mc.get("stuck_detectors"):
                out.append("\nDiagnostic queries:")
                for q in mc.get("diagnostic_queries", []) + [{"purpose": f"stuck in {d['state']} ({d['condition']})", "query": d.get("query", ""), "language": "sql"} for d in mc.get("stuck_detectors", [])]:
                    out.append(f"- {q['purpose']}:\n```{q.get('language', '')}\n{q.get('query', '')}\n```")
            if mc.get("async_executors_to_check"):
                out.append("Async executors that should have fired:\n" + "\n".join(f"- {e['transition']} by {e['trigger']} at {j(e['writers'])}" for e in mc["async_executors_to_check"]) + "\n")
            obs = mc.get("observability", {})
            if obs:
                out.append("Signals: logs " + j([f"`{l['message']}`" for l in obs.get("logs", [])]) + "; metrics " + j([m_["name"] for m_ in obs.get("metrics", [])])
                           + "; spans " + j([s["name"] for s in obs.get("spans", [])]) + "; gaps " + j(obs.get("gaps", [])) + "\n")
            for rp in mc.get("repair", []):
                out.append(f"- Repair ({rp['situation']}; risk: {rp.get('risk', '?')}): " + " → ".join(rp["steps"]))
            out.append("")
        if pack.get("runbooks"):
            out.append("### Runbooks\n" + "\n".join(f"- **{r['title']}**: " + " → ".join(r["steps"]) for r in pack["runbooks"]) + "\n")
        if pack.get("recent_changes"):
            out.append("### Recent changes to involved files\n" + "\n".join(f"- {c}" for c in pack["recent_changes"]) + "\n")
        out.append("### Next steps\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(pack["next_steps"], 1)) + "\n")
    else:
        return "```json\n" + json.dumps(pack, indent=2)[:20000] + "\n```"
    if pack.get("stale_files_since_map"):
        out.append(f"> ⚠ Map is stale for: {', '.join(pack['stale_files_since_map'][:15])}. Re-verify writers/readers, or refresh the map.")
    return "\n".join(out)


def _machine_md(b: dict) -> str:
    j = lambda x: ", ".join(map(str, x)) if x else "-"
    s = [f"### {b['name']} `{b['id']}` ({b.get('unit')}, {b.get('explicitness')}, risk {b.get('risk_score')})"]
    if b.get("summary"):
        s.append(b["summary"] + "\n")
    s.append("**States:** " + j(b["states"]) + "\n")
    s.append(_tbl([[f"{t['from']} → {t['to']}", t["trigger"], f"{t.get('guard') or '-'} ({t.get('enforced_by')})", "<br>".join(t["writers"]), j(t.get("emits")), j(t.get("tests"))]
                   for t in b["transitions"]], ["Transition", "Trigger", "Guard (enforced by)", "Writers", "Emits", "Tests"]))
    if b.get("readers"):
        s.append("**Readers (update when adding states):** " + j(f"`{r['location']}` ({r['kind']})" for r in b["readers"]) + "\n")
    if b.get("invariants"):
        s.append("**Invariants:**\n" + "\n".join(f"- {i}" for i in b["invariants"]) + "\n")
    if b.get("contracts"):
        s.append("**Contracts:** " + j(f"{c['type']} `{c['name']}` ({len(c.get('consumers', []))} consumers{', external' if c.get('external') else ''})" for c in b["contracts"]) + "\n")
    if b.get("open_findings"):
        s.append("**Open findings:**\n" + "\n".join(f"- {f['id']} [{f['label']}/{f['impact']}] {f['title']}" for f in b["open_findings"]) + "\n")
    return "\n".join(s)


def render_docs_md(sysmap: dict, outdir: Path) -> list[str]:
    """Deterministic Markdown pages from the map (index, machines/*, findings)."""
    outdir = Path(outdir)
    (outdir / "machines").mkdir(parents=True, exist_ok=True)
    ctx = Context(sysmap)
    written = []
    meta = sysmap["meta"]
    a = sysmap.get("architecture", {})
    idx = [f"<!-- generated by system-context-map {SKILL_VERSION}; do not edit by hand -->",
           f"# {meta.get('title', 'System')}: system context map", "",
           f"Commit {', '.join(r['name'] + '@' + r['commit'][:12] for r in meta['repos'])} · generated {meta['generated_at']} · mode {meta['mode']}",
           "", "Open **system-map.html** for the full interactive report. Data: `system-map.json`.", "",
           a.get("summary", ""), "", "## Units", _tbl([[u["id"], u.get("kind", ""), u.get("responsibility", ""), ", ".join(u.get("stack", [])[:6]), u.get("loc", "")] for u in a.get("units", [])],
                                                       ["Unit", "Kind", "Responsibility", "Stack", "LOC"]),
           "## State machines", _tbl([[f"[{mc['id']}](machines/{mc['id']}.md)", mc.get("name", ""), mc.get("explicitness", ""), len(mc.get("states", [])), len(mc.get("transitions", [])),
                                        len(mc.get("finding_ids", [])), mc.get("risk_score", "")] for mc in sysmap.get("machines", [])],
                                      ["Id", "Name", "Explicitness", "States", "Transitions", "Findings", "Risk"]),
           "## Top findings", _tbl([[f["id"], f["machine_id"], f["title"], f["label"], f["impact"], f["sequence"][0]["location"]] for f in sysmap.get("findings", [])[:20]],
                                   ["Id", "Machine", "Problem", "Label", "Impact", "Where"])]
    (outdir / "index.md").write_text("\n".join(idx) + "\n", encoding="utf-8")
    written.append(str(outdir / "index.md"))
    for mc in sysmap.get("machines", []):
        b = ctx.machine_brief(mc["id"], detail=True)
        page = [f"<!-- generated by system-context-map; commit {ctx.commit[:12]} -->", f"# {mc.get('name')} (`{mc['id']}`)", "",
                _machine_md(b).split("\n", 1)[1], "## Diagram", "```mermaid", mermaid_for(mc), "```"]
        t = mc.get("testing", {})
        if t:
            page += ["## Testing", _tbl([[c["transition"], c["status"], ", ".join(c.get("tests", []))] for c in t.get("coverage", [])], ["Transition", "Coverage", "Tests"])]
            page += [f"- setup **{s['state']}**: {s['recipe']}" for s in t.get("state_setup", [])]
            page += [f"- [ ] {s['title']}: given {s['given']}; when {s['when']}; then {s['then']}" for s in t.get("suggested_tests", [])]
        d = mc.get("debugging", {})
        if d:
            page += ["", "## Debugging"] + [f"- **{s['symptom']}**: {', '.join(s.get('likely_causes', []))}" for s in d.get("symptoms", [])]
            page += [f"\n{q['purpose']}:\n```{q.get('language', '')}\n{q['query']}\n```" for q in d.get("queries", [])]
        cg = mc.get("change_guide", {})
        if cg:
            page += ["", "## Change guide"] + [f"- extension point `{e['location']}`: {e['description']}" for e in cg.get("extension_points", [])]
            if cg.get("add_state_checklist"):
                page += ["", "Adding a state:"] + [f"- [ ] {x}" for x in cg["add_state_checklist"]]
        (outdir / "machines" / f"{mc['id']}.md").write_text("\n".join(page) + "\n", encoding="utf-8")
        written.append(str(outdir / "machines" / f"{mc['id']}.md"))
    fl = ["# Findings", ""]
    for f in sysmap.get("findings", []):
        fl += [f"## {f['id']}: {f['title']}", f"**{f['label']}** · {f['impact']} · {f['class']} · machine `{f['machine_id']}`", ""]
        fl += [f"{i}. {s['step']} (`{s['location']}`)" for i, s in enumerate(f["sequence"], 1)]
        fl += ["", f"- Consequence: {f.get('consequence', '')}", f"- Expected: {f.get('expected', '')}", f"- Smallest fix: {f.get('smallest_fix', '')}",
               f"- Regression test: {f.get('regression_test', '')}", ""]
    (outdir / "findings.md").write_text("\n".join(fl) + "\n", encoding="utf-8")
    written.append(str(outdir / "findings.md"))
    return written
