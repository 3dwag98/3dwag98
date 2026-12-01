#!/usr/bin/env python3
"""Install the system-context-map skill locally: no GitHub, no network, no pip.

Usage (run from the unpacked skill folder):
  python3 install.py --user                      # -> ~/.claude/skills/system-context-map (all projects)
  python3 install.py --project /path/to/repo     # -> /path/to/repo/.claude/skills/system-context-map
  python3 install.py --project . --mcp           # ... and register the MCP server in /path/to/repo/.mcp.json
  python3 install.py --dest /any/dir             # copy anywhere (e.g. another agent's skills dir)
  python3 install.py --print-mcp --project .     # only print MCP config snippets
  python3 install.py --check                     # self-test (scripts compile, sample map validates, MCP handshake)

Re-running upgrades in place (the scripts/references are replaced; nothing else is touched).
"""
from __future__ import annotations

import argparse
import json
import os
import py_compile
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "system-context-map"
PAYLOAD = ["SKILL.md", "README.md", "PROMPTS.md", "RESEARCH.md", "install.py", "scripts", "references", "schemas", "templates", "examples"]


def copy_skill(dest: Path) -> Path:
    target = dest / NAME if dest.name != NAME else dest
    if target.resolve() == HERE:
        print(f"already installed at {target}")
        return target
    target.mkdir(parents=True, exist_ok=True)
    for item in PAYLOAD:
        src = HERE / item
        if not src.exists():
            continue
        dst = target / item
        if src.is_dir():
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            shutil.copy2(src, dst)
    print(f"installed skill -> {target}")
    return target


def mcp_entry(skill_dir: Path, repo: Path | None) -> dict:
    py = "python3" if os.name != "nt" else "py"
    args = [str(skill_dir / "scripts" / "mcp_server.py")]
    if repo:
        args += ["--map", str((repo / "docs" / "system-map" / "system-map.json").resolve()), "--repo-root", str(repo.resolve())]
    return {"command": py, "args": args}


def write_project_mcp(repo: Path, skill_dir: Path) -> None:
    f = repo / ".mcp.json"
    data = {}
    if f.exists():
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            sys.exit(f"{f} is not valid JSON; fix it or add the entry printed by --print-mcp by hand")
    entry = mcp_entry(skill_dir, None)
    # project-relative paths keep .mcp.json portable across machines when the skill lives in the repo
    try:
        rel = skill_dir.resolve().relative_to(repo.resolve())
        entry["args"] = [str(rel / "scripts" / "mcp_server.py")]
    except ValueError:
        pass
    entry["args"] += ["--map", "docs/system-map/system-map.json"]
    data.setdefault("mcpServers", {})["system-map"] = entry
    f.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"registered MCP server 'system-map' in {f}")


def print_mcp(skill_dir: Path, repo: Path | None) -> None:
    e = mcp_entry(skill_dir, repo)
    print("\nClaude Code:")
    print("  claude mcp add --scope project system-map -- " + " ".join([e["command"], *e["args"]]))
    print("\nClaude Desktop / Cursor / Windsurf (mcpServers) or VS Code (.vscode/mcp.json -> \"servers\"):")
    print(json.dumps({"mcpServers": {"system-map": e}}, indent=2))


def check(skill_dir: Path) -> int:
    ok = True
    for p in sorted((skill_dir / "scripts").glob("*.py")):
        try:
            py_compile.compile(str(p), doraise=True)
        except py_compile.PyCompileError as e:
            ok = False
            print("compile error:", e)
    sample = skill_dir / "examples" / "sample-map.json"
    tmp = Path(os.environ.get("TMPDIR", "/tmp")) / "scm-selftest"
    tmp.mkdir(parents=True, exist_ok=True)
    shutil.copy2(sample, tmp / "system-map.json")
    r = subprocess.run([sys.executable, "-I", str(skill_dir / "scripts" / "sysmap.py"), "--map", str(tmp / "system-map.json"), "finalize"], capture_output=True, text=True)
    print(r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr)
    ok &= r.returncode == 0
    msgs = '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}\n{"jsonrpc":"2.0","id":2,"method":"tools/list"}\n'
    r = subprocess.run([sys.executable, "-I", str(skill_dir / "scripts" / "mcp_server.py"), "--map", str(tmp / "system-map.json")], input=msgs, capture_output=True, text=True, timeout=30)
    tools = [t["name"] for line in r.stdout.splitlines() for t in json.loads(line).get("result", {}).get("tools", [])]
    print(f"MCP tools: {len(tools)}")
    ok &= len(tools) >= 8
    r = subprocess.run([sys.executable, "-I", str(skill_dir / "scripts" / "render_html.py"), "--map", str(tmp / "system-map.json")], capture_output=True, text=True)
    print(r.stdout.strip() or r.stderr.strip())
    ok &= r.returncode == 0
    print("self-test:", "OK" if ok else "FAILED")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--user", action="store_true", help="install to ~/.claude/skills")
    g.add_argument("--project", help="install to <repo>/.claude/skills")
    g.add_argument("--dest", help="install to an arbitrary skills directory")
    ap.add_argument("--mcp", action="store_true", help="with --project: register the MCP server in <repo>/.mcp.json")
    ap.add_argument("--print-mcp", action="store_true", help="print MCP registration snippets")
    ap.add_argument("--check", action="store_true", help="run the self-test")
    a = ap.parse_args()
    if sys.version_info < (3, 9):
        sys.exit("Python 3.9+ required")
    skill_dir = HERE
    repo = Path(a.project).resolve() if a.project else None
    if a.user:
        skill_dir = copy_skill(Path.home() / ".claude" / "skills")
    elif repo and not a.print_mcp:
        skill_dir = copy_skill(repo / ".claude" / "skills")
    elif a.dest:
        skill_dir = copy_skill(Path(a.dest).expanduser().resolve())
    if a.mcp:
        if not repo:
            sys.exit("--mcp needs --project <repo>")
        write_project_mcp(repo, skill_dir)
    if a.print_mcp or a.user or a.dest:
        print_mcp(skill_dir, repo)
    if a.check:
        return check(skill_dir)
    if not (a.user or a.project or a.dest or a.print_mcp):
        ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
