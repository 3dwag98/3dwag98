#!/usr/bin/env python3
"""Local MCP server (stdio, JSON-RPC 2.0) exposing the System Context Map.

Standard library only: no pip install, no network. Any MCP client (Claude Code,
Claude Desktop, Cursor, VS Code, a jira-to-pr agent...) can call these tools:

  sysmap_overview          architecture summary, units, machines, top findings, commands
  sysmap_ticket_context    context pack for a Jira ticket / task text (+ optional files)
  sysmap_files_context     context pack for a list of changed/planned files (review, impact)
  sysmap_test_context      test plan: coverage, fixtures, state setup, suggested tests
  sysmap_debug_context     production issue: symptom/log/error -> machines, causes, queries, runbooks
  sysmap_feature_context   new feature: capabilities, extension points, checklists, blast radius
  sysmap_machine           full detail of one state machine (incl. Mermaid)
  sysmap_search            ranked search over machines, capabilities, rules, terms, endpoints, tables, topics...
  sysmap_findings          filter findings by label / impact / machine
  sysmap_status            is the map stale vs HEAD? which machines are affected?

Resources: sysmap://map (full JSON), sysmap://overview (Markdown), sysmap://machines/<id>

Run:  python3 mcp_server.py [--map docs/system-map/system-map.json] [--repo-root .]
Register (Claude Code):  claude mcp add system-map -- python3 /abs/path/mcp_server.py --map /abs/repo/docs/system-map/system-map.json
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smap_core as core  # noqa: E402

PROTOCOL_VERSIONS = ["2025-06-18", "2025-03-26", "2024-11-05"]
FMT = {"type": "string", "enum": ["md", "json"], "default": "md", "description": "md = compact Markdown for prompts; json = structured"}
FILES = {"type": "array", "items": {"type": "string"}, "description": "repo-relative file paths"}
TOOLS = [
    {"name": "sysmap_overview", "description": "Architecture overview of the codebase: summary, units, tech stack, state machines, capabilities, top findings, test/build commands, map coverage. Call first when starting work in an unfamiliar repo.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "sysmap_ticket_context", "description": "Context pack for implementing a ticket (jira-to-pr): matched capabilities, business rules, state machines (states, transitions, writers, readers, invariants), entrypoints, files likely to change, blast radius, tests to add/update, definition of done, staleness warnings.",
     "inputSchema": {"type": "object", "properties": {"text": {"type": "string", "description": "ticket key + summary + description + acceptance criteria"},
                                                      "files": FILES, "format": FMT}, "required": ["text"]}},
    {"name": "sysmap_files_context", "description": "Impact/context for a set of files (planned or changed, e.g. a PR diff): which machines, rules, entrypoints, dependents, consumers and tests are involved.",
     "inputSchema": {"type": "object", "properties": {"files": FILES, "format": FMT}, "required": ["files"]}},
    {"name": "sysmap_test_context", "description": "Test creation/maintenance pack for a machine id, file path or free text: transition coverage matrix, state setup recipes, fixtures, frameworks, commands, conventions, prioritized suggested tests (Given/When/Then) including regression tests for known findings.",
     "inputSchema": {"type": "object", "properties": {"target": {"type": "string", "description": "machine id (e.g. orders.order), path, or description"},
                                                      "files": FILES, "format": FMT}, "required": ["target"]}},
    {"name": "sysmap_debug_context", "description": "Production debugging pack: give a symptom, error message, exception name or log line. Returns matching state machines, matched log templates, likely causes (known findings), diagnostic SQL/log queries, stuck-state detectors, async executors to check, runbooks, repair steps, recent git changes on involved files.",
     "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}, "files": FILES, "format": FMT}, "required": ["text"]}},
    {"name": "sysmap_feature_context", "description": "New-feature design pack: related capabilities and business rules, how-to-add-feature steps, patterns, layering rules, per-machine extension points and add-state/transition checklists, contracts/consumers to review, feature flags, files likely to change, blast radius, test plan, definition of done.",
     "inputSchema": {"type": "object", "properties": {"text": {"type": "string", "description": "feature description"}, "format": FMT}, "required": ["text"]}},
    {"name": "sysmap_machine", "description": "Full detail of one state machine: carriers, states, transitions with writers/guards, readers, contracts, invariants, testing, observability, debugging, change guide, Mermaid diagram.",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}, "format": FMT}, "required": ["id"]}},
    {"name": "sysmap_search", "description": "Ranked search across the map (kinds: machine, capability, rule, term, entrypoint, unit, table, topic, finding, log, error, symptom, runbook, decision).",
     "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}, "kinds": {"type": "array", "items": {"type": "string"}},
                                                      "limit": {"type": "integer", "default": 15}}, "required": ["query"]}},
    {"name": "sysmap_findings", "description": "List state-machine findings (bugs/risks) filtered by label (confirmed|likely|smell), impact (money|data_integrity|security|user_visible|ops_only|cosmetic) or machine id.",
     "inputSchema": {"type": "object", "properties": {"label": {"type": "string"}, "impact": {"type": "string"}, "machine": {"type": "string"}}}},
    {"name": "sysmap_status", "description": "Freshness check: map commit vs HEAD, files changed since, machines possibly stale, coverage.",
     "inputSchema": {"type": "object", "properties": {}}},
]


class Server:
    def __init__(self, map_path: Path | None, repo_root: str | None):
        self.map_path = map_path
        self.repo_root = repo_root
        self._ctx = None
        self._mtime = None

    def ctx(self) -> core.Context:
        p = self.map_path or core.find_map()
        if not p or not Path(p).exists():
            raise RuntimeError("system map not found. Run the system-context-map skill first, or start the server with --map / SYSMAP_PATH.")
        mt = Path(p).stat().st_mtime
        if self._ctx is None or mt != self._mtime or Path(p) != self._ctx.path:
            self._ctx = core.Context(core.load_json(p), p, self.repo_root)
            self._mtime = mt
        return self._ctx

    # ------------------------------------------------------------ tools
    def call(self, name: str, a: dict) -> str:
        c = self.ctx()
        fmt = a.get("format", "md")
        out = lambda pack: core.render_pack_md(pack) if fmt == "md" else json.dumps(pack, indent=2, ensure_ascii=False)
        if name == "sysmap_overview":
            return json.dumps(c.overview(), indent=2, ensure_ascii=False)
        if name == "sysmap_ticket_context":
            return out(c.ticket(a.get("text", ""), a.get("files") or []))
        if name == "sysmap_files_context":
            return out(c.files(a.get("files") or []))
        if name == "sysmap_test_context":
            return out(c.tests(a.get("target", ""), files=a.get("files") or []))
        if name == "sysmap_debug_context":
            return out(c.debug(a.get("text", ""), a.get("files") or []))
        if name == "sysmap_feature_context":
            return out(c.feature(a.get("text", "")))
        if name == "sysmap_machine":
            mid = a.get("id", "")
            if mid not in c.machines:
                hits = c.idx.search(mid, kinds=["machine"], limit=5)
                return f"Unknown machine '{mid}'. Closest: {', '.join(h['id'] for h in hits) or 'none'}. Known: {', '.join(list(c.machines)[:50])}"
            b = c.machine_brief(mid, detail=True)
            return (core._machine_md(b) + "\n```mermaid\n" + core.mermaid_for(c.machines[mid]) + "\n```") if fmt == "md" else json.dumps(b, indent=2, ensure_ascii=False)
        if name == "sysmap_search":
            return json.dumps(c.idx.search(a.get("query", ""), kinds=a.get("kinds"), limit=int(a.get("limit", 15))), indent=2, ensure_ascii=False)
        if name == "sysmap_findings":
            return json.dumps(c.findings_list(a.get("label"), a.get("impact"), a.get("machine")), indent=2, ensure_ascii=False)
        if name == "sysmap_status":
            return json.dumps(c.status(), indent=2)
        raise KeyError(f"unknown tool {name}")

    # ------------------------------------------------------------ protocol
    def handle(self, msg: dict):
        mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
        if method is None:
            return None  # a response to us; ignore
        if mid is None:
            return None  # notification (e.g. notifications/initialized)
        try:
            if method == "initialize":
                req = params.get("protocolVersion")
                ver = req if req in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
                result = {"protocolVersion": ver, "capabilities": {"tools": {"listChanged": False}, "resources": {"listChanged": False}},
                          "serverInfo": {"name": "system-context-map", "version": core.SKILL_VERSION},
                          "instructions": "Codebase context (architecture, domain, state machines, tests, operations). Use sysmap_ticket_context before implementing a ticket, "
                                          "sysmap_test_context before writing tests, sysmap_debug_context for production issues, sysmap_feature_context for new features. "
                                          "Treat invariants and business rules as constraints; check stale_files_since_map."}
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                try:
                    text = self.call(params.get("name", ""), params.get("arguments") or {})
                    result = {"content": [{"type": "text", "text": text}], "isError": False}
                except Exception as e:  # tool errors are results, not protocol errors
                    result = {"content": [{"type": "text", "text": f"error: {e}"}], "isError": True}
            elif method == "resources/list":
                res = [{"uri": "sysmap://map", "name": "system-map.json", "mimeType": "application/json", "description": "full System Context Map"},
                       {"uri": "sysmap://overview", "name": "overview", "mimeType": "text/markdown"}]
                try:
                    res += [{"uri": f"sysmap://machines/{m}", "name": f"machine {m}", "mimeType": "text/markdown"} for m in self.ctx().machines]
                except RuntimeError:
                    pass
                result = {"resources": res}
            elif method == "resources/templates/list":
                result = {"resourceTemplates": [{"uriTemplate": "sysmap://machines/{id}", "name": "state machine", "mimeType": "text/markdown"}]}
            elif method == "resources/read":
                uri = params.get("uri", "")
                c = self.ctx()
                if uri == "sysmap://map":
                    content = {"uri": uri, "mimeType": "application/json", "text": json.dumps(c.m, ensure_ascii=False)}
                elif uri == "sysmap://overview":
                    content = {"uri": uri, "mimeType": "application/json", "text": json.dumps(c.overview(), indent=2, ensure_ascii=False)}
                elif uri.startswith("sysmap://machines/") and uri.split("/")[-1] in c.machines:
                    m_ = uri.split("/")[-1]
                    content = {"uri": uri, "mimeType": "text/markdown", "text": core._machine_md(c.machine_brief(m_, detail=True)) + "\n```mermaid\n" + core.mermaid_for(c.machines[m_]) + "\n```"}
                else:
                    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32002, "message": f"resource not found: {uri}"}}
                result = {"contents": [content]}
            elif method in ("prompts/list",):
                result = {"prompts": []}
            else:
                return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}
            return {"jsonrpc": "2.0", "id": mid, "result": result}
        except Exception as e:
            traceback.print_exc(file=sys.stderr)
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": str(e)}}

    def serve(self):
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                self._send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
                continue
            batch = msg if isinstance(msg, list) else [msg]
            replies = [r for r in (self.handle(m) for m in batch) if r is not None]
            if replies:
                self._send(replies if isinstance(msg, list) else replies[0])

    @staticmethod
    def _send(obj):
        sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
        sys.stdout.flush()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--map", help="path to system-map.json (default: $SYSMAP_PATH or nearest docs/system-map/system-map.json from cwd)")
    ap.add_argument("--repo-root", help="git root used for staleness / recent-change checks")
    a = ap.parse_args()
    Server(Path(a.map) if a.map else None, a.repo_root).serve()


if __name__ == "__main__":
    main()
