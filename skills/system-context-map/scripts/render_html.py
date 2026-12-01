#!/usr/bin/env python3
"""Render the System Context Map as ONE self-contained, offline HTML document.

No CDN, no network: CSS, JS and the diagram renderer are inline. Works from file://.
Structure follows arc42 + C4 plus a functional view (capabilities, business rules),
state machines, quality/testing, operations/debugging, change guide and insights.

Usage:
  python3 -I render_html.py --map docs/system-map/system-map.json [--scout docs/system-map/.work/scout.json]
         [--out docs/system-map/system-map.html] [--link "vscode://file/{root}/{path}:{line}"] [--root /abs/repo]
Link templates may use {path} {line} {root} {commit}; e.g. GitLab/GitHub/Bitbucket:
  "https://git.example.com/org/repo/-/blob/{commit}/{path}#L{line}"
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smap_core as core  # noqa: E402

TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<meta name="generator" content="system-context-map __VERSION__">
<style>
:root{
  --bg:#f7f7f5; --surface:#ffffff; --surface-2:#f0efec; --border:#e2e0db; --text:#1d1d1b; --muted:#66645e; --faint:#8f8c85;
  --accent:#2f5fd0; --accent-soft:#e7edfb; --ok:#1f7a4d; --ok-soft:#e3f3ea; --warn:#9a5b00; --warn-soft:#fbf0dc; --bad:#b42318; --bad-soft:#fde8e6;
  --info:#5b4bb7; --info-soft:#eeebfa; --code:#f3f2ef; --shadow:0 1px 2px rgba(0,0,0,.05),0 2px 8px rgba(0,0,0,.04);
  --node:#ffffff; --node-stroke:#9c9890; --edge:#8a867e;
  --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace;
  --sans: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
}
@media (prefers-color-scheme: dark){ :root:not([data-theme="light"]){
  --bg:#141413; --surface:#1d1d1b; --surface-2:#262624; --border:#34332f; --text:#ecebe7; --muted:#a8a59d; --faint:#7c7a73;
  --accent:#7ea2ff; --accent-soft:#1f2a45; --ok:#5cc98d; --ok-soft:#173326; --warn:#f0b35a; --warn-soft:#3a2b12; --bad:#ff8a7f; --bad-soft:#3d1c19;
  --info:#b3a6ff; --info-soft:#2a2545; --code:#262624; --shadow:none; --node:#232321; --node-stroke:#6f6c65; --edge:#8f8c85; } }
:root[data-theme="dark"]{
  --bg:#141413; --surface:#1d1d1b; --surface-2:#262624; --border:#34332f; --text:#ecebe7; --muted:#a8a59d; --faint:#7c7a73;
  --accent:#7ea2ff; --accent-soft:#1f2a45; --ok:#5cc98d; --ok-soft:#173326; --warn:#f0b35a; --warn-soft:#3a2b12; --bad:#ff8a7f; --bad-soft:#3d1c19;
  --info:#b3a6ff; --info-soft:#2a2545; --code:#262624; --shadow:none; --node:#232321; --node-stroke:#6f6c65; --edge:#8f8c85; }
*{box-sizing:border-box}
html,body{margin:0;background:var(--bg);color:var(--text);font:14px/1.55 var(--sans)}
a{color:var(--accent);text-decoration:none} a:hover{text-decoration:underline}
code,.mono{font-family:var(--mono);font-size:12.5px}
.layout{display:grid;grid-template-columns:248px minmax(0,1fr);min-height:100vh}
nav.side{position:sticky;top:0;height:100vh;overflow:auto;border-right:1px solid var(--border);background:var(--surface);padding:18px 14px}
nav.side .brand{font-weight:650;font-size:15px;margin:0 6px 4px}
nav.side .sub{color:var(--muted);font-size:12px;margin:0 6px 14px}
nav.side a{display:flex;justify-content:space-between;gap:8px;padding:6px 8px;border-radius:7px;color:var(--text);font-size:13.5px}
nav.side a:hover{background:var(--surface-2);text-decoration:none}
nav.side a.active{background:var(--accent-soft);color:var(--accent)}
nav.side a .n{color:var(--faint);font-size:12px}
main{padding:0 32px 80px;min-width:0}
.topbar{position:sticky;top:0;z-index:5;background:var(--bg);display:flex;gap:10px;align-items:center;padding:14px 0;border-bottom:1px solid var(--border)}
.topbar input{flex:1;min-width:0;padding:9px 12px;border:1px solid var(--border);border-radius:9px;background:var(--surface);color:var(--text);font:inherit}
.btn{border:1px solid var(--border);background:var(--surface);color:var(--text);border-radius:9px;padding:8px 11px;font:inherit;font-size:13px;cursor:pointer;white-space:nowrap}
.btn:hover{background:var(--surface-2)}
#menu{display:none}
section{padding-top:26px;scroll-margin-top:64px}
h1{font-size:26px;line-height:1.25;margin:22px 0 4px;letter-spacing:-.01em}
h2{font-size:20px;margin:0 0 4px;letter-spacing:-.005em}
h3{font-size:15.5px;margin:22px 0 8px}
h4{font-size:13.5px;margin:16px 0 6px;color:var(--muted);text-transform:uppercase;letter-spacing:.04em}
p{margin:6px 0 10px} .lead{color:var(--muted);max-width:80ch}
.meta{color:var(--muted);font-size:12.5px;display:flex;flex-wrap:wrap;gap:6px 16px}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:12px;margin:16px 0}
.tile{background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:12px 14px;box-shadow:var(--shadow)}
.tile .v{font-size:24px;font-weight:650;font-variant-numeric:tabular-nums;line-height:1.2}
.tile .l{color:var(--muted);font-size:12.5px}
.card{background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:14px 16px;box-shadow:var(--shadow);margin:12px 0;min-width:0}
.grid2{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:12px}
.tw{overflow-x:auto;border:1px solid var(--border);border-radius:10px;background:var(--surface);margin:8px 0 14px}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{text-align:left;padding:7px 10px;border-bottom:1px solid var(--border);vertical-align:top}
th{background:var(--surface-2);font-weight:600;color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.03em;white-space:nowrap;position:sticky;top:0}
tr:last-child td{border-bottom:0}
td code,.loc{background:var(--code);border-radius:5px;padding:1px 5px;word-break:break-all}
.loc{cursor:pointer} .loc:hover{outline:1px solid var(--border)}
.pill{display:inline-block;border-radius:999px;padding:1px 8px;font-size:11.5px;font-weight:600;white-space:nowrap;border:1px solid transparent}
.p-bad{background:var(--bad-soft);color:var(--bad)} .p-warn{background:var(--warn-soft);color:var(--warn)} .p-ok{background:var(--ok-soft);color:var(--ok)}
.p-info{background:var(--info-soft);color:var(--info)} .p-acc{background:var(--accent-soft);color:var(--accent)} .p-mut{background:var(--surface-2);color:var(--muted)}
.chips{display:flex;flex-wrap:wrap;gap:5px}
.chip{background:var(--surface-2);border-radius:6px;padding:1px 7px;font-size:12px;color:var(--muted)}
details.mc{background:var(--surface);border:1px solid var(--border);border-radius:12px;margin:10px 0;box-shadow:var(--shadow)}
details.mc>summary{cursor:pointer;list-style:none;padding:12px 16px;display:flex;flex-wrap:wrap;gap:8px 12px;align-items:center}
details.mc>summary::-webkit-details-marker{display:none}
details.mc>summary::before{content:"▸";color:var(--faint);transition:transform .15s}
details.mc[open]>summary::before{transform:rotate(90deg)}
details.mc .body{padding:0 16px 16px;border-top:1px solid var(--border)}
.risk{width:72px;height:6px;border-radius:3px;background:var(--surface-2);overflow:hidden;display:inline-block;vertical-align:middle}
.risk i{display:block;height:100%;background:var(--bad)}
.bar{height:10px;border-radius:5px;background:var(--surface-2);overflow:hidden;display:flex}
.bar i{display:block;height:100%}
.legend{display:flex;gap:14px;flex-wrap:wrap;color:var(--muted);font-size:12px;margin:6px 0}
.legend span::before{content:"";display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px;vertical-align:-1px;background:var(--c)}
.gwrap{overflow:auto;border:1px solid var(--border);border-radius:10px;background:var(--surface);padding:8px;margin:8px 0 12px;max-height:620px}
svg.g text{font-family:var(--sans);font-size:12px;fill:var(--text)}
svg.g .n rect{fill:var(--node);stroke:var(--node-stroke);stroke-width:1.2}
svg.g .n.initial rect{stroke:var(--accent);stroke-width:2}
svg.g .n.terminal rect{stroke-width:2.6}
svg.g .n.bad rect{fill:var(--bad-soft);stroke:var(--bad)}
svg.g .n.ext rect{fill:var(--surface-2);stroke-dasharray:4 3}
svg.g .n.db rect{fill:var(--info-soft);stroke:var(--info)}
svg.g .n.frontend rect{fill:var(--accent-soft);stroke:var(--accent)}
svg.g .n.job rect{fill:var(--warn-soft);stroke:var(--warn)}
svg.g .n .sub{fill:var(--muted);font-size:10.5px}
svg.g path.e{fill:none;stroke:var(--edge);stroke-width:1.4}
svg.g path.e.unguarded{stroke:var(--warn);stroke-dasharray:5 3}
svg.g path.e.badedge{stroke:var(--bad)}
svg.g path.e.event{stroke:var(--info);stroke-dasharray:6 3}
svg.g .el{font-size:10.5px;fill:var(--muted);paint-order:stroke;stroke:var(--surface);stroke-width:4px;stroke-linejoin:round}
.kv{display:grid;grid-template-columns:max-content 1fr;gap:4px 14px;font-size:13px} .kv b{color:var(--muted);font-weight:500}
ul.clean{padding-left:18px;margin:6px 0} ul.clean li{margin:3px 0}
ol.seq{padding-left:20px;margin:6px 0} ol.seq li{margin:4px 0}
pre{background:var(--code);border-radius:8px;padding:10px 12px;overflow:auto;font-size:12.5px;margin:6px 0}
.empty{color:var(--faint);font-style:italic;font-size:13px;padding:6px 0}
.tabs{display:flex;gap:4px;flex-wrap:wrap;margin:10px 0}
.tabs button{border:1px solid var(--border);background:var(--surface);color:var(--muted);border-radius:8px;padding:5px 10px;font:inherit;font-size:12.5px;cursor:pointer}
.tabs button.on{background:var(--accent-soft);color:var(--accent);border-color:transparent}
.hide{display:none!important}
mark{background:var(--warn-soft);color:inherit;border-radius:3px}
.toast{position:fixed;bottom:18px;left:50%;transform:translateX(-50%);background:var(--text);color:var(--bg);padding:7px 14px;border-radius:8px;font-size:13px;opacity:0;transition:opacity .2s;pointer-events:none}
.toast.on{opacity:1}
@media (max-width: 900px){
  .layout{grid-template-columns:minmax(0,1fr)}
  nav.side{position:fixed;inset:0 30% 0 0;z-index:20;transform:translateX(-102%);transition:transform .2s;height:100vh;box-shadow:0 0 40px rgba(0,0,0,.25)}
  nav.side.open{transform:none}
  #menu{display:inline-block}
  main{padding:0 16px 60px}
  h1{font-size:22px}
}
@media print{ nav.side,.topbar,.tabs{display:none!important} .layout{display:block} details.mc{break-inside:avoid} details.mc .body{display:block!important} .gwrap{max-height:none;overflow:visible} }
</style>
</head>
<body>
<div class="layout">
<nav class="side" id="side"></nav>
<main>
  <div class="topbar">
    <button class="btn" id="menu" aria-label="menu">☰</button>
    <input id="q" type="search" placeholder="Filter everything: machine, state, file, topic, rule, symptom…" aria-label="filter">
    <button class="btn" id="expand" title="expand/collapse all state machines">Expand all</button>
    <button class="btn" id="theme" title="switch theme (auto / dark / light)">Theme</button>
  </div>
  <div id="app"></div>
</main>
</div>
<div class="toast" id="toast"></div>
<script id="data" type="application/json">__DATA__</script>
<script>
(function(){
"use strict";
const D = JSON.parse(document.getElementById('data').textContent);
const M = D.map, S = D.scout || {}, OPT = D.options || {};
const A = M.architecture || {}, DOM = M.domain || {}, T = M.testing || {}, OPS = M.operations || {}, CG = M.change_guide || {}, INS = M.insights || {};
const machines = M.machines || [], findings = M.findings || [];
const byId = Object.fromEntries(machines.map(m => [m.id, m]));
const fById = Object.fromEntries(findings.map(f => [f.id, f]));
const commit = ((M.meta || {}).repos || [{}])[0].commit || '';
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const arr = x => Array.isArray(x) ? x : (x ? [x] : []);
const loc = l => { if(!l) return ''; const m = String(l).match(/^(.*?):(\d+)(?:-\d+)?$/); const path = m ? m[1] : String(l), line = m ? m[2] : '1';
  if (OPT.link) { const u = OPT.link.replace('{path}', encodeURI(path)).replace('{line}', line).replace('{root}', OPT.root || '').replace('{commit}', commit);
    return `<a class="loc mono" href="${esc(u)}" title="open">${esc(l)}</a>`; }
  return `<code class="loc" data-copy="${esc(l)}" title="click to copy">${esc(l)}</code>`; };
const locs = xs => arr(xs).map(loc).join(' ');
const pill = (t, cls) => `<span class="pill ${cls}">${esc(t)}</span>`;
const labelPill = l => pill(l, {confirmed:'p-bad', likely:'p-warn', smell:'p-mut'}[l] || 'p-mut');
const impactPill = i => pill(String(i).replace('_',' '), {money:'p-bad', security:'p-bad', data_integrity:'p-bad', user_visible:'p-warn', ops_only:'p-info', cosmetic:'p-mut'}[i] || 'p-mut');
const chips = xs => arr(xs).length ? `<div class="chips">${arr(xs).map(x => `<span class="chip">${esc(x)}</span>`).join('')}</div>` : '';
const empty = (what) => `<div class="empty">${esc(what)}</div>`;
const tbl = (head, rows, cls='') => rows.length ? `<div class="tw"><table class="${cls}"><thead><tr>${head.map(h => `<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${rows.map(r => `<tr class="srch">${r.map(c => `<td>${c == null ? '' : c}</td>`).join('')}</tr>`).join('')}</tbody></table></div>` : empty('Nothing captured yet.');
const list = xs => arr(xs).length ? `<ul class="clean">${arr(xs).map(x => `<li class="srch">${esc(x)}</li>`).join('')}</ul>` : '';
const num = n => (n == null ? '–' : Number(n).toLocaleString());

/* ---------------- graph layout (layered, offline) ---------------- */
function graph(nodes, edges, opt){
  opt = opt || {};
  if (!nodes.length) return empty('No elements to draw.');
  const W = n => Math.max(70, Math.min(260, 7.1 * Math.max(String(n.label).length, String(n.sub||'').length * 0.9) + 26));
  const H = n => n.sub ? 44 : 32;
  const ids = new Set(nodes.map(n => n.id)); edges = edges.filter(e => ids.has(e.from) && ids.has(e.to));
  const out = {}, inn = {}; nodes.forEach(n => { out[n.id] = []; inn[n.id] = []; });
  // break cycles with DFS from sources/initial nodes
  const state = {}, back = new Set();
  const order0 = nodes.slice().sort((a,b) => (b.initial?1:0) - (a.initial?1:0));
  edges.forEach((e,i) => { e._i = i; out[e.from].push(e); });
  function dfs(v){ state[v] = 1; for (const e of out[v]) { if (e.from === e.to) continue; if (state[e.to] === 1) back.add(e._i); else if (!state[e.to]) dfs(e.to); } state[v] = 2; }
  order0.forEach(n => { if (!state[n.id] && !edges.some(e => e.to === n.id && e.from !== n.id)) dfs(n.id); });
  order0.forEach(n => { if (!state[n.id]) dfs(n.id); });
  const fwd = edges.filter(e => !back.has(e._i) && e.from !== e.to);
  fwd.forEach(e => inn[e.to].push(e));
  const layer = {}; const memo = id => { if (layer[id] != null) return layer[id]; layer[id] = 0; let l = 0; for (const e of inn[id]) l = Math.max(l, memo(e.from) + 1); return layer[id] = l; };
  nodes.forEach(n => memo(n.id));
  const L = []; nodes.forEach(n => { (L[layer[n.id]] = L[layer[n.id]] || []).push(n); });
  for (let it = 0; it < 6; it++) {
    const pos = {}; L.forEach(col => col.forEach((n,i) => pos[n.id] = i));
    const dir = it % 2 === 0;
    const seq = dir ? L.slice(1) : L.slice(0, -1).reverse();
    seq.forEach(col => { col.forEach(n => { const nb = fwd.filter(e => dir ? e.to === n.id : e.from === n.id).map(e => pos[dir ? e.from : e.to]);
      n._b = nb.length ? nb.reduce((a,b)=>a+b,0)/nb.length : pos[n.id]; }); col.sort((a,b) => a._b - b._b); col.forEach((n,i) => pos[n.id] = i); });
  }
  const maxLab = Math.min(30, Math.max(0, ...edges.map(e => String(e.label || '').length)));
  const LR = opt.dir !== 'TB', gapL = LR ? Math.max(80, Math.min(230, 36 + 6.4 * maxLab)) : 64, gapN = LR ? 26 : 34, P = {};
  let x = 14, maxSpan = 0;
  const spans = L.map(col => col.reduce((s,n) => s + (LR ? H(n) : W(n)) + gapN, -gapN));
  maxSpan = Math.max(...spans);
  L.forEach((col, li) => { const th = Math.max(...col.map(n => LR ? W(n) : H(n))); let y = 14 + (maxSpan - spans[li]) / 2;
    col.forEach(n => { const w = W(n), h = H(n); P[n.id] = LR ? {x: x + (th - w)/2, y, w, h} : {x: y, y: x, w, h}; y += (LR ? h : w) + gapN; }); x += th + gapL; });
  const vw = (LR ? x : maxSpan + 28) + 40, vh = (LR ? maxSpan + 28 : x) + 40;
  let s = `<svg class="g" xmlns="http://www.w3.org/2000/svg" width="${vw}" height="${vh}" viewBox="0 0 ${vw} ${vh}" role="img" aria-label="${esc(opt.title||'diagram')}">`;
  s += `<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0L10,5L0,10z" fill="var(--edge)"/></marker></defs>`;
  const lab = [];
  edges.forEach((e, i) => { const a = P[e.from], b = P[e.to]; let d, lx, ly;
    if (e.from === e.to) { const cx = a.x + a.w/2, ty = a.y; d = `M${cx-12},${ty} C${cx-30},${ty-34} ${cx+30},${ty-34} ${cx+12},${ty}`; lx = cx; ly = ty - 30; }
    else if (LR) { const isBack = back.has(e._i) || layer[e.to] <= layer[e.from];
      if (!isBack) { const x1 = a.x + a.w, y1 = a.y + a.h/2, x2 = b.x, y2 = b.y + b.h/2, c = Math.max(30, (x2 - x1)/2); d = `M${x1},${y1} C${x1+c},${y1} ${x2-c},${y2} ${x2},${y2}`; lx = (x1+x2)/2; ly = (y1+y2)/2 - 4; }
      else { const x1 = a.x + a.w/2, y1 = a.y + a.h, x2 = b.x + b.w/2, y2 = b.y + b.h, dy = 40 + Math.abs(x1-x2)*0.08; d = `M${x1},${y1} C${x1},${y1+dy} ${x2},${y2+dy} ${x2},${y2}`; lx = (x1+x2)/2; ly = Math.max(y1,y2) + dy*0.75; } }
    else { const x1 = a.x + a.w/2, y1 = a.y + a.h, x2 = b.x + b.w/2, y2 = b.y, c = Math.max(24,(y2-y1)/2); d = `M${x1},${y1} C${x1},${y1+c} ${x2},${y2-c} ${x2},${y2}`; lx = (x1+x2)/2; ly = (y1+y2)/2; }
    s += `<path class="e ${esc(e.cls||'')}" d="${d}" marker-end="url(#ah)"><title>${esc(e.title || e.label || '')}</title></path>`;
    if (e.label) lab.push(`<text class="el" x="${lx}" y="${ly}" text-anchor="middle">${esc(String(e.label).slice(0, 30))}</text>`); });
  s += lab.join('');
  nodes.forEach(n => { const p = P[n.id]; s += `<g class="n ${esc(n.cls||'')}"><title>${esc(n.title || n.label)}</title><rect x="${p.x}" y="${p.y}" width="${p.w}" height="${p.h}" rx="9"/>`
    + `<text x="${p.x + p.w/2}" y="${p.y + (n.sub ? 18 : 20)}" text-anchor="middle">${esc(String(n.label).slice(0, 36))}</text>`
    + (n.sub ? `<text class="sub" x="${p.x + p.w/2}" y="${p.y + 33}" text-anchor="middle">${esc(String(n.sub).slice(0, 40))}</text>` : '') + `</g>`; });
  return `<div class="gwrap">${s}</svg></div>`;
}

/* ---------------- sections ---------------- */
const sections = [];
const add = (id, title, count, html) => sections.push({id, title, count, html});
const meta = M.meta || {}, cov = meta.coverage || {}, counts = meta.counts || S.counts || {};
const tc = T.coverage_summary || {};
const fCount = l => findings.filter(f => f.label === l).length;

// 1. overview
{
  const enriched = arr(cov.enriched);
  let h = `<h1>${esc(meta.title || 'System')}</h1><div class="meta"><span>${arr(meta.repos).map(r => esc(r.name) + '@' + esc(String(r.commit).slice(0,12))).join(', ')}</span>
  <span>generated ${esc(meta.generated_at||'')}</span><span>mode ${esc(meta.mode||'')}</span><span>schema ${esc(M.schema_version||'')}</span></div>`;
  h += A.summary ? `<p class="lead">${esc(A.summary)}</p>` : `<p class="lead">Structural map only: the architecture summary, domain and state machines appear after the skill's enrichment passes.</p>`;
  if (A.style) h += `<p><b>Architecture style:</b> ${esc(A.style)}</p>`;
  h += `<div class="tiles">
   <div class="tile"><div class="v">${num((A.units||[]).length)}</div><div class="l">units / services</div></div>
   <div class="tile"><div class="v">${num(counts.loc || arr(A.units).reduce((a,u) => a + (u.loc||0), 0) || null)}</div><div class="l">lines of code</div></div>
   <div class="tile"><div class="v">${num((A.entrypoints||[]).length)}</div><div class="l">entrypoints</div></div>
   <div class="tile"><div class="v">${num(machines.length)}</div><div class="l">state machines</div></div>
   <div class="tile"><div class="v" style="color:var(--bad)">${num(fCount('confirmed'))}</div><div class="l">confirmed findings</div></div>
   <div class="tile"><div class="v">${num(fCount('likely'))} / ${num(fCount('smell'))}</div><div class="l">likely / smell</div></div>
   <div class="tile"><div class="v">${tc.percent_covered == null ? '–' : tc.percent_covered + '%'}</div><div class="l">transitions tested</div></div>
   <div class="tile"><div class="v">${num((DOM.capabilities||[]).length)}</div><div class="l">capabilities</div></div></div>`;
  const top = findings.slice(0, 6);
  h += `<div class="grid2"><div class="card"><h3 style="margin-top:0">Top risks</h3>${top.length ? `<ol class="seq">${top.map(f => `<li class="srch">${labelPill(f.label)} ${impactPill(f.impact)} <a href="#f-${esc(f.id)}">${esc(f.id)}</a> ${esc(f.title)}</li>`).join('')}</ol>` : empty('No findings recorded.')}
    ${arr(INS.risks).length ? `<h4>Architecture risks</h4>${arr(INS.risks).map(r => `<div class="srch">${pill(r.severity||'?', r.severity==='high'?'p-bad':r.severity==='medium'?'p-warn':'p-mut')} ${esc(r.title)}</div>`).join('')}` : ''}</div>
   <div class="card"><h3 style="margin-top:0">Start here</h3>${arr(INS.start_here).length ? `<ol class="seq">${arr(INS.start_here).slice(0,10).map(s => `<li class="srch">${loc(s.path)}<br><span class="meta">${esc(s.why||'')}</span></li>`).join('')}</ol>` : empty('n/a')}</div></div>`;
  if (arr(A.quality_goals).length || arr(A.constraints).length) h += `<div class="grid2"><div class="card"><h3 style="margin-top:0">Quality goals</h3>${list(A.quality_goals) || empty('n/a')}</div><div class="card"><h3 style="margin-top:0">Constraints</h3>${list(A.constraints) || empty('n/a')}</div></div>`;
  h += `<div class="card"><h3 style="margin-top:0">Map coverage</h3><div class="kv"><b>Slices analysed</b><span>${num(cov.slices_done)} / ${num(cov.slices_total)}</span>
   <b>Candidates traced</b><span>${num(cov.candidates_traced)} / ${num(cov.candidates_total)}</span><b>Dropped in verification</b><span>${num(cov.findings_dropped_in_verification)}</span>
   <b>Enriched sections</b><span>${enriched.length ? chips(enriched) : 'structure only (bootstrap)'}</span></div>${arr(cov.not_covered).length ? `<h4>Not covered</h4>${list(cov.not_covered)}` : ''}</div>`;
  add('overview', 'Overview', null, h);
}

// 2. architecture
{
  const units = arr(A.units);
  const nodes = [], edges = [], seen = new Set();
  units.forEach(u => { nodes.push({id: 'u:'+u.id, label: u.name || u.id, sub: arr(u.stack).slice(0,2).join(' · ') || u.kind, cls: u.kind, title: u.responsibility || u.id}); seen.add('u:'+u.id); });
  arr(A.external_systems).slice(0, 25).forEach(x => { nodes.push({id: 'x:'+x.id, label: x.name, sub: x.type || 'external', cls: 'ext', title: x.purpose}); arr(x.used_by).forEach(u => edges.push({from: 'u:'+u, to: 'x:'+x.id, label: ''})); });
  arr(A.datastores).forEach(d => { nodes.push({id: 'd:'+d.id, label: d.id, sub: d.technology || d.type, cls: 'db'}); arr(d.used_by).forEach(u => edges.push({from: 'u:'+u, to: 'd:'+d.id})); });
  const agg = {}; arr(A.dependencies).forEach(d => { const k = d.from + '>' + d.to + '>' + d.type; (agg[k] = agg[k] || {from: 'u:'+d.from, to: 'u:'+d.to, type: d.type, labels: []}).labels.push(d.detail || d.type); });
  Object.values(agg).forEach(e => edges.push({from: e.from, to: e.to, label: e.type === 'import' ? 'imports' : e.labels.slice(0,2).join(', '), cls: e.type === 'event' ? 'event' : '', title: e.labels.join('\n')}));
  let h = `<h2>Architecture</h2><p class="lead">C4 level 1–2 view: deployable units, external systems and datastores, with the dependencies the scout and the analysis found.</p>`;
  h += `<div class="legend"><span style="--c:var(--node)">service</span><span style="--c:var(--accent-soft)">frontend</span><span style="--c:var(--warn-soft)">job / worker</span><span style="--c:var(--info-soft)">datastore</span><span style="--c:var(--surface-2)">external</span><span style="--c:var(--info)">event (dashed)</span></div>`;
  h += graph(nodes.filter(n => n.id.startsWith('u:') || edges.some(e => e.from === n.id || e.to === n.id)), edges, {title: 'context'});
  h += `<h3>Building blocks</h3><div class="grid2">${units.map(u => `<div class="card srch"><div style="display:flex;justify-content:space-between;gap:8px"><b>${esc(u.name || u.id)}</b>${pill(u.kind||'unit','p-mut')}</div>
    <div class="meta mono">${esc(u.path)}</div><p>${esc(u.responsibility || '')}</p>${chips(u.stack)}
    <div class="kv" style="margin-top:8px"><b>Size</b><span>${num(u.files)} files · ${num(u.loc)} LOC · ${num(u.test_files)} test files</span>
    ${u.churn != null ? `<b>Churn</b><span>${num(u.churn)} commits (window)</span>` : ''}${arr(u.owns_tables).length ? `<b>Owns tables</b><span>${esc(arr(u.owns_tables).join(', '))}</span>` : ''}
    ${u.owner_team ? `<b>Owner</b><span>${esc(u.owner_team)}</span>` : ''}</div>
    ${arr(u.conventions).length ? `<h4>Conventions</h4>${list(u.conventions)}` : ''}${arr(u.key_files).length ? `<h4>Key files</h4><ul class="clean">${arr(u.key_files).map(k => `<li>${loc(k.path)} ${esc(k.why||'')}</li>`).join('')}</ul>` : ''}</div>`).join('')}</div>`;
  const mods = arr(A.modules);
  if (mods.length) h += `<h3>Modules</h3>` + tbl(['Module', 'Unit', 'Responsibility', 'Files', 'LOC', 'Tests'], mods.slice(0, 200).map(m => [esc(m.name || m.id), esc(m.unit), esc(m.responsibility||''), num(m.files), num(m.loc), num(m.test_files)]));
  h += `<h3>Tech stack</h3>` + tbl(['Category', 'Technology', 'Units', 'Evidence'], arr(A.tech_stack).map(t => [esc(t.category), `<b>${esc(t.technology)}</b>${t.version ? ' ' + esc(t.version) : ''}`, esc(arr(t.units).join(', ')), locs(arr(t.evidence).slice(0,3))]));
  h += `<h3>Crosscutting concepts</h3>` + tbl(['Concern', 'Approach', 'Evidence'], arr(A.crosscutting).map(c => [`<b>${esc(c.concern)}</b>`, esc(c.approach), locs(arr(c.evidence).slice(0,3))]));
  h += `<h3>Architecture decisions</h3>` + (arr(A.decisions).length ? arr(A.decisions).map(d => `<div class="card srch"><b>${esc(d.id)}: ${esc(d.title)}</b> ${d.inferred ? pill('inferred','p-info') : ''} ${d.status ? pill(d.status,'p-mut') : ''}
    <div class="kv" style="margin-top:6px">${d.context ? `<b>Context</b><span>${esc(d.context)}</span>` : ''}${d.decision ? `<b>Decision</b><span>${esc(d.decision)}</span>` : ''}${d.consequences ? `<b>Consequences</b><span>${esc(d.consequences)}</span>` : ''}<b>Evidence</b><span>${locs(d.evidence)}</span></div></div>`).join('') : empty('No decisions recorded.'));
  h += `<h3>Layering rules</h3>` + tbl(['Rule', 'Enforced by', 'Violations'], arr(A.layering_rules).map(r => [esc(r.rule), esc(r.enforced_by||''), locs(r.violations)]));
  h += `<h3>Deployment</h3>` + tbl(['Unit', 'Runtime', 'Infra', 'Evidence'], arr(A.deployment).map(d => [esc(d.unit), esc(d.runtime||''), esc(d.infra||''), locs(d.evidence)]));
  h += `<h3>Commands</h3>` + tbl(['Purpose', 'Command', 'Unit', 'Evidence'], arr(A.commands).slice(0, 120).map(c => [pill(c.purpose, c.purpose==='test'?'p-ok':'p-mut'), `<code>${esc(c.command)}</code>${c.verified ? ' ' + pill('verified','p-ok') : ''}`, esc(c.unit||''), esc(c.evidence||'')]));
  add('architecture', 'Architecture', units.length, h);
}

// 3. domain
{
  let h = `<h2>Domain &amp; functional view</h2>${DOM.summary ? `<p class="lead">${esc(DOM.summary)}</p>` : ''}`;
  if (arr(DOM.actors).length) h += `<p><b>Actors:</b> ${arr(DOM.actors).map(a => esc(a.name)).join(', ')}</p>`;
  h += `<h3>Capabilities</h3>` + (arr(DOM.capabilities).length ? arr(DOM.capabilities).map(c => `<div class="card srch" id="cap-${esc(c.id)}"><b>${esc(c.id)}: ${esc(c.name)}</b><p>${esc(c.description||'')}</p>
     ${arr(c.flow).length ? `<h4>Flow</h4><ol class="seq">${arr(c.flow).map(s => `<li>${esc(s)}</li>`).join('')}</ol>` : ''}
     <div class="kv"><b>Actors</b><span>${esc(arr(c.actors).join(', ')||'–')}</span><b>Units</b><span>${esc(arr(c.units).join(', ')||'–')}</span>
     <b>Entrypoints</b><span>${arr(c.entrypoints).map(e => { const ep = arr(A.entrypoints).find(x => x.id === e); return ep ? `<code>${esc(ep.method+' '+ep.name)}</code>` : esc(e); }).join(' ') || '–'}</span>
     <b>State machines</b><span>${arr(c.machines).map(m => `<a href="#m-${esc(m)}">${esc(m)}</a>`).join(', ') || '–'}</span><b>Business rules</b><span>${arr(c.business_rules).map(r => `<a href="#br-${esc(r)}">${esc(r)}</a>`).join(', ') || '–'}</span></div></div>`).join('') : empty('Capabilities are added by the domain enrichment pass.'));
  h += `<h3>Business rules</h3>` + tbl(['Id', 'Rule', 'Kind', 'Applies to', 'Enforced at', 'Tests', 'Config', 'Confidence'], arr(DOM.business_rules).map(r => [`<span id="br-${esc(r.id)}">${esc(r.id)}</span>`, esc(r.rule), esc(r.kind||''), esc(arr(r.applies_to).join(', ')), locs(r.enforced_at), esc(arr(r.tests).join(', ')) || pill('untested','p-warn'), esc(r.configurable_by||''), esc(r.confidence||'')]));
  h += `<h3>Glossary</h3>` + tbl(['Term', 'Definition', 'Synonyms', 'In code', 'Machines'], arr(DOM.glossary).map(g => [`<b>${esc(g.term)}</b>`, esc(g.definition), esc(arr(g.synonyms).join(', ')), arr(g.code_names).map(c => `<code>${esc(c)}</code>`).join(' '), arr(g.machines).map(m => `<a href="#m-${esc(m)}">${esc(m)}</a>`).join(', ')]));
  add('domain', 'Domain', arr(DOM.capabilities).length, h);
}

// 4. data & integration
{
  let h = `<h2>Data &amp; integration</h2>`;
  h += `<h3>Datastores &amp; table ownership</h3>`;
  const rows = []; arr(A.datastores).forEach(d => arr(d.tables).forEach(t => rows.push([`<b>${esc(t.name)}</b>`, esc(d.id + (d.technology ? ' (' + d.technology + ')' : '')), esc(t.owner_unit||''), esc(arr(t.written_by).join(', ')), esc(arr(t.read_by).join(', ')), arr(t.machines).map(m => `<a href="#m-${esc(m)}">${esc(m)}</a>`).join(', '), esc(t.description||''), locs(arr(t.evidence).slice(0,2))])));
  h += tbl(['Table', 'Store', 'Owner', 'Written by', 'Read by', 'Machines', 'Notes', 'Evidence'], rows);
  h += `<h3>Messaging topology</h3>` + tbl(['Topic / queue', 'Broker', 'Producers', 'Consumers', 'Delivery', 'Machines', ''], arr(A.messaging).map(q => [`<b>${esc(q.name)}</b>`, esc(q.broker||q.type||''), locs(arr(q.producers).slice(0,4)), locs(arr(q.consumers).slice(0,4)), esc(q.delivery||''), arr(q.machines).map(m => `<a href="#m-${esc(m)}">${esc(m)}</a>`).join(', '), q.orphan ? pill(q.orphan.replace(/_/g,' '),'p-warn') : '']));
  const eps = arr(A.entrypoints), types = [...new Set(eps.map(e => e.type))];
  h += `<h3>Entrypoints / API catalogue</h3><div class="tabs" data-tabs="ep"><button class="on" data-t="*">all ${eps.length}</button>${types.map(t => `<button data-t="${esc(t)}">${esc(t)} ${eps.filter(e => e.type===t).length}</button>`).join('')}</div>`;
  h += tbl(['Type', 'Method', 'Name', 'Handler', 'Unit', 'Auth', 'Machines', 'Location'], eps.slice(0, 1500).map(e => [`<span data-ep="${esc(e.type)}">${pill(e.type,'p-acc')}</span>`, esc(e.method||''), `<b>${esc(e.name)}</b>`, esc(e.handler||''), esc(e.unit), esc(e.auth||''), arr(e.machines).map(m => `<a href="#m-${esc(m)}">${esc(m)}</a>`).join(', '), loc(e.loc)]), 'eptable');
  h += `<h3>External systems</h3>` + tbl(['System', 'Type', 'Used by', 'Purpose', 'Evidence'], arr(A.external_systems).map(x => [`<b>${esc(x.name)}</b>`, esc(x.type||''), esc(arr(x.used_by).join(', ')), esc(x.purpose||''), locs(arr(x.evidence).slice(0,2))]));
  add('data', 'Data & integration', eps.length, h);
}

// 5. state machines
{
  let h = `<h2>State machines</h2><p class="lead">Every lifecycle found (implicit, partial and explicit). Dashed amber edges are transitions with no enforced guard; red states are reachable but unintended.</p>`;
  h += `<div class="legend"><span style="--c:var(--accent)">initial</span><span style="--c:var(--bad-soft)">unintended / bad</span><span style="--c:var(--warn)">unguarded transition</span></div>`;
  if (!machines.length) h += empty('No machines yet: run the extraction passes (see SKILL.md §3). Hotspot candidates are listed under Insights.');
  const sorted = machines.slice().sort((a,b) => (b.risk_score||0) - (a.risk_score||0));
  sorted.forEach(m => {
    const fs = arr(m.finding_ids).map(i => fById[i]).filter(Boolean);
    const nodes = arr(m.states).map(s => ({id: s.name, label: s.name, sub: s.max_dwell ? 'max ' + s.max_dwell : '', cls: [s.initial?'initial':'', s.terminal?'terminal':'', s.intended===false?'bad':''].join(' '), title: s.encoding}));
    const names = new Set(nodes.map(n => n.id));
    const edges = arr(m.transitions).filter(t => t.from !== '*').map(t => ({from: t.from, to: t.to, label: (t.trigger||{}).name, title: `${(t.trigger||{}).type}: ${(t.trigger||{}).name}\nguard: ${t.guard||'-'} (${t.guard_enforcement||'?'})`,
      cls: (names.has(t.to) && arr(m.states).find(s => s.name === t.to && s.intended === false)) ? 'badedge' : (t.guard_enforcement === 'none' ? 'unguarded' : '')}));
    const tst = m.testing || {}, obs = m.observability || {}, dbg = m.debugging || {}, cg = m.change_guide || {};
    const covMap = Object.fromEntries(arr(tst.coverage).map(c => [c.transition, c]));
    const tabs = [['States & transitions', 'st'], ['Readers & contracts', 'rc'], ['Testing', 'te'], ['Observability & debugging', 'ob'], ['Change guide', 'cg']];
    h += `<details class="mc" id="m-${esc(m.id)}"><summary class="srch"><b>${esc(m.name)}</b> <code>${esc(m.id)}</code> ${pill(m.kind,'p-mut')} ${pill(m.explicitness, m.explicitness==='implicit'?'p-warn':m.explicitness==='explicit'?'p-ok':'p-info')}
      <span class="meta">${esc(m.unit)} · ${arr(m.states).length} states · ${arr(m.transitions).length} transitions</span> ${fs.map(f => labelPill(f.label)).join(' ')}
      <span title="risk ${m.risk_score}" style="margin-left:auto"><span class="risk"><i style="width:${Math.min(100, m.risk_score||0)}%"></i></span> <span class="meta">${m.risk_score ?? ''}</span></span>
      <span class="hide">${esc([m.summary, arr(m.domain_terms).join(' '), arr(m.files).join(' '), arr(m.states).map(s=>s.name).join(' '), arr(m.transitions).map(t => (t.trigger||{}).name).join(' ')].join(' '))}</span></summary>
      <div class="body"><p>${esc(m.summary||'')}</p>${chips(m.domain_terms)}
      ${arr(m.invariants).length ? `<div class="card" style="border-left:3px solid var(--accent)"><b>Invariants</b>${list(m.invariants)}</div>` : ''}
      ${graph(nodes, edges, {title: m.id})}
      <div class="tabs" data-tabs="${esc(m.id)}">${tabs.map((t,i) => `<button class="${i?'':'on'}" data-t="${t[1]}">${t[0]}</button>`).join('')}</div>
      <div data-pane="st">
        <h4>Carriers</h4>${tbl(['Carrier', 'Storage', 'Type', 'Location'], arr(m.carriers).map(c => [`<code>${esc(c.name)}</code>`, esc(c.storage), esc(c.type||''), loc(c.location)]))}
        <h4>States</h4>${tbl(['State', 'Encoding', 'Flags', 'Max dwell', 'Description'], arr(m.states).map(s => [`<b>${esc(s.name)}</b>`, `<code>${esc(s.encoding)}</code>`, [s.initial?pill('initial','p-acc'):'', s.terminal?pill('terminal','p-mut'):'', s.intended===false?pill('unintended','p-bad'):'', s.named_in_code===false?pill('unnamed','p-warn'):''].join(' '), esc(s.max_dwell||''), esc(s.description||'')]))}
        <h4>Transitions</h4>${tbl(['From → to', 'Trigger', 'Guard', 'Enforced by', 'Writers', 'Emits', 'Tested'], arr(m.transitions).map(t => { const k = t.from+'->'+t.to, c = covMap[k] || covMap[t.id];
          const st = c ? c.status : (arr(t.tests).length ? 'covered' : 'uncovered'); return [`<b>${esc(t.from)}</b> → <b>${esc(t.to)}</b>`, `${pill((t.trigger||{}).type,'p-mut')} ${esc((t.trigger||{}).name)}`, esc(t.guard||''),
          t.guard_enforcement === 'none' ? pill('none','p-warn') : esc(t.guard_enforcement||''), locs(t.writers), esc(arr(t.emits).join(', ')), pill(st, st==='covered'?'p-ok':st==='partial'?'p-warn':'p-bad')]; }))}
        ${arr(m.parts).length ? `<h4>Distributed parts</h4>${tbl(['Machine', 'Role', 'Unit'], arr(m.parts).map(p => [`<a href="#m-${esc(p.machine_id)}">${esc(p.machine_id)}</a>`, pill(p.role, 'p-info'), esc(p.unit||(byId[p.machine_id]||{}).unit||'')]))}` : ''}
        ${fs.length ? `<h4>Findings</h4>${fs.map(f => `<div class="srch">${labelPill(f.label)} ${impactPill(f.impact)} <a href="#f-${esc(f.id)}">${esc(f.id)}</a> ${esc(f.title)}</div>`).join('')}` : ''}
      </div>
      <div data-pane="rc" class="hide">
        <h4>Readers (update these when adding a state)</h4>${tbl(['Location', 'Kind', 'States', 'Note'], arr(m.readers).map(r => [loc(r.location), esc(r.kind), esc(arr(r.states).join(', ')), esc(r.note||'')]))}
        <h4>Contracts</h4>${tbl(['Type', 'Name', 'Producers', 'Consumers', ''], arr(m.contracts).map(c => [esc(c.type), `<b>${esc(c.name)}</b>`, locs(c.producers), locs(c.consumers), c.external ? pill('external','p-info') : (!arr(c.consumers).length ? pill('no consumer in scope','p-warn') : '')]))}
        <h4>Files &amp; tables</h4>${locs(m.files)} ${chips(m.tables)}
      </div>
      <div data-pane="te" class="hide">
        <div class="kv"><b>Frameworks</b><span>${esc(arr(tst.frameworks).join(', ')||'–')}</span><b>Run</b><span>${arr(tst.commands).map(c => `<code>${esc(c)}</code>`).join('<br>')||'–'}</span><b>Existing tests</b><span>${esc(arr(m.tests).join(', ')||'–')}</span>
        <b>Untested transitions</b><span>${arr(m.untested_transitions).map(x => pill(x,'p-bad')).join(' ')||'none'}</span></div>
        <h4>State setup recipes</h4>${tbl(['State', 'Recipe', 'Location'], arr(tst.state_setup).map(s => [`<b>${esc(s.state)}</b>`, esc(s.recipe), loc(s.location)]))}
        <h4>Fixtures</h4>${tbl(['Fixture', 'Creates state', 'Location'], arr(tst.fixtures).map(f => [`<code>${esc(f.name)}</code>`, esc(f.creates_state||''), loc(f.location)]))}
        <h4>Suggested tests</h4>${arr(tst.suggested_tests).length ? arr(tst.suggested_tests).map(s => `<div class="card srch">${pill(s.priority||'p?', s.priority==='p0'?'p-bad':s.priority==='p1'?'p-warn':'p-mut')} ${pill(s.type||'test','p-acc')} <b>${esc(s.title)}</b>
           <div class="kv" style="margin-top:6px"><b>Given</b><span>${esc(s.given)}</span><b>When</b><span>${esc(s.when)}</span><b>Then</b><span>${esc(s.then)}</span>${s.file_hint ? `<b>File</b><span>${loc(s.file_hint)}</span>` : ''}${s.finding ? `<b>Finding</b><span><a href="#f-${esc(s.finding)}">${esc(s.finding)}</a></span>` : ''}</div></div>`).join('') : empty('none recorded (sysmap.py tests generates suggestions from untested transitions and findings)')}
      </div>
      <div data-pane="ob" class="hide">
        <h4>Logs</h4>${tbl(['Message template', 'Level', 'Transition', 'Location'], arr(obs.logs).map(l => [`<code>${esc(l.message)}</code>`, esc(l.level||''), esc(l.transition||''), loc(l.location)]))}
        <h4>Metrics, spans &amp; errors</h4>${tbl(['Kind', 'Name', 'Meaning', 'Location'], [...arr(obs.metrics).map(x => ['metric', `<code>${esc(x.name)}</code>`, esc((x.type?x.type+' · ':'') + (x.meaning||'')), loc(x.location)]), ...arr(obs.spans).map(x => ['span', `<code>${esc(x.name)}</code>`, '', loc(x.location)]), ...arr(obs.errors).map(x => ['error', `<code>${esc(x.name)}</code>`, esc((x.http_status?x.http_status+' · ':'') + (x.meaning||'')), loc(x.location)])])}
        ${arr(obs.gaps).length ? `<h4>Observability gaps</h4>${list(obs.gaps)}` : ''}
        <h4>Symptoms</h4>${arr(dbg.symptoms).length ? arr(dbg.symptoms).map(s => `<div class="card srch"><b>${esc(s.symptom)}</b><div class="kv" style="margin-top:6px"><b>Likely causes</b><span>${esc(arr(s.likely_causes).join('; '))}</span><b>Checks</b><span>${esc(arr(s.checks).join('; '))}</span>${arr(s.findings).length ? `<b>Findings</b><span>${arr(s.findings).map(f => `<a href="#f-${esc(f)}">${esc(f)}</a>`).join(', ')}</span>` : ''}</div></div>`).join('') : empty('none recorded')}
        <h4>Diagnostic queries</h4>${[...arr(dbg.queries).map(q => ({p: q.purpose, l: q.language, s: q.store, q: q.query})), ...arr(dbg.stuck_detectors).map(d => ({p: `stuck detector: ${d.state} (${d.condition})`, l: 'sql', s: '', q: d.query || ''}))].map(q => `<div class="srch"><b>${esc(q.p)}</b> <span class="meta">${esc(q.l||'')} ${esc(q.s||'')}</span><pre>${esc(q.q)}</pre></div>`).join('') || empty('none recorded')}
        ${arr(dbg.repair).length ? `<h4>Repair procedures</h4>${arr(dbg.repair).map(r => `<div class="card srch"><b>${esc(r.situation)}</b> ${r.risk ? pill('risk: ' + r.risk,'p-warn') : ''}<ol class="seq">${arr(r.steps).map(s => `<li>${esc(s)}</li>`).join('')}</ol></div>`).join('')}` : ''}
      </div>
      <div data-pane="cg" class="hide">
        <h4>Extension points</h4>${tbl(['Location', 'Description'], arr(cg.extension_points).map(e => [loc(e.location), esc(e.description)]))}
        <div class="grid2"><div><h4>Adding a state</h4>${list(cg.add_state_checklist) || empty('n/a')}</div><div><h4>Adding a transition</h4>${list(cg.add_transition_checklist) || empty('n/a')}</div></div>
        <h4>Flags &amp; config</h4>${tbl(['Kind', 'Name', 'Effect', 'Location'], [...arr(cg.feature_flags).map(f => [pill('flag','p-info'), `<code>${esc(f.name)}</code>`, esc(f.effect||''), loc(f.location)]), ...arr(cg.config).map(c => [pill('config','p-mut'), `<code>${esc(c.key)}</code>`, esc(c.effect||''), loc(c.location)])])}
        ${arr(cg.pitfalls).length ? `<h4>Pitfalls</h4>${list(cg.pitfalls)}` : ''}
      </div></div></details>`;
  });
  add('machines', 'State machines', machines.length, h);
}

// 6. findings
{
  let h = `<h2>Findings</h2><p class="lead">Ranked state-machine defects. <b>Confirmed</b>: every step traced in code. <b>Likely</b>: one named step unverified. <b>Smell</b>: works by convention only.</p>`;
  h += findings.length ? findings.map(f => `<details class="mc" id="f-${esc(f.id)}"><summary class="srch"><b>${esc(f.id)}</b> ${labelPill(f.label)} ${impactPill(f.impact)} ${pill(f.class.replace(/_/g,' '),'p-mut')} <span>${esc(f.title)}</span>
      <span class="meta" style="margin-left:auto"><a href="#m-${esc(f.machine_id)}">${esc(f.machine_id)}</a> · ${esc(f.reachability||'')}</span></summary>
      <div class="body"><h4>Failing sequence</h4><ol class="seq">${arr(f.sequence).map(s => `<li>${esc(s.step)} ${loc(s.location)}</li>`).join('')}</ol>
      <div class="kv">${f.unverified_step ? `<b>Unverified step</b><span>${esc(f.unverified_step)}</span>` : ''}<b>Consequence</b><span>${esc(f.consequence||'')}</span><b>Expected</b><span>${esc(f.expected||'')}</span>
      <b>Smallest fix</b><span>${esc(f.smallest_fix||'')}</span><b>Regression test</b><span>${esc(f.regression_test||'')}</span>${f.detect_in_prod ? `<b>Detect in prod</b><span><code>${esc(f.detect_in_prod)}</code></span>` : ''}
      <b>Evidence</b><span>${esc(arr(f.evidence_method).join(', '))}</span></div></div></details>`).join('') : empty('No findings recorded.');
  if (arr(M.fix_candidates).length) h += `<h3>Fix candidates (ticket-ready)</h3>` + arr(M.fix_candidates).map(c => `<div class="card srch"><b>${esc(c.id||'')} ${esc(c.title)}</b> ${c.risk ? pill('risk ' + c.risk,'p-warn') : ''}<p class="meta">${esc(c.machine_id||'')} · ${esc(arr(c.finding_ids).join(', '))}</p><h4>Acceptance criteria</h4>${list(c.acceptance_criteria)}</div>`).join('');
  add('findings', 'Findings', findings.length, h);
}

// 7. testing
{
  const total = tc.transitions_total || 0;
  let h = `<h2>Quality &amp; testing</h2>${T.strategy ? `<p class="lead">${esc(T.strategy)}</p>` : ''}`;
  if (total) h += `<div class="card"><b>Transition coverage</b> <span class="meta">${tc.covered} covered · ${tc.partial} partial · ${tc.uncovered} uncovered of ${total}</span>
     <div class="bar" style="margin-top:8px"><i style="width:${100*tc.covered/total}%;background:var(--ok)"></i><i style="width:${100*tc.partial/total}%;background:var(--warn)"></i><i style="width:${100*tc.uncovered/total}%;background:var(--bad)"></i></div></div>`;
  const rows = []; machines.forEach(m => { const cm = Object.fromEntries(arr((m.testing||{}).coverage).map(c => [c.transition, c]));
    arr(m.transitions).forEach(t => { const k = t.from + '->' + t.to, c = cm[k] || cm[t.id]; const st = c ? c.status : (arr(t.tests).length ? 'covered' : 'uncovered');
      rows.push([`<a href="#m-${esc(m.id)}">${esc(m.id)}</a>`, `${esc(t.from)} → ${esc(t.to)}`, esc((t.trigger||{}).name), pill(st, st==='covered'?'p-ok':st==='partial'?'p-warn':'p-bad'), esc(arr(c ? c.tests : t.tests).join(', ')), esc(c && c.note || '')]); }); });
  h += `<h3>Coverage matrix</h3>` + tbl(['Machine', 'Transition', 'Trigger', 'Status', 'Tests', 'Note'], rows);
  const sugg = []; machines.forEach(m => arr((m.testing||{}).suggested_tests).forEach(s => sugg.push([pill(s.priority||'', s.priority==='p0'?'p-bad':s.priority==='p1'?'p-warn':'p-mut'), esc(m.id), `<b>${esc(s.title)}</b><br><span class="meta">Given ${esc(s.given)} · When ${esc(s.when)} · Then ${esc(s.then)}</span>`, esc(s.type||''), loc(s.file_hint)])));
  h += `<h3>Suggested tests</h3>` + tbl(['Prio', 'Machine', 'Test', 'Type', 'File'], sugg);
  h += `<h3>Frameworks &amp; commands</h3>` + tbl(['Framework', 'Units', 'Kind'], arr(T.frameworks).map(f => [`<b>${esc(f.name)}</b>`, esc(arr(f.units).join(', ')), esc(f.kind||'')])) + tbl(['Command', 'Scope', 'Purpose'], arr(T.commands).map(c => [`<code>${esc(c.command)}</code>`, esc(c.scope||''), esc(c.purpose||'')]));
  if (arr(T.conventions).length) h += `<h3>Conventions</h3>${list(T.conventions)}`;
  if (arr(T.gaps).length) h += `<h3>Gaps</h3>${list(T.gaps)}`;
  h += `<h3>Fixtures &amp; factories</h3>` + tbl(['Name', 'Unit', 'Purpose', 'Location'], arr(T.fixtures).slice(0, 200).map(f => [`<code>${esc(f.name)}</code>`, esc(f.unit||''), esc(f.purpose||''), loc(f.location)]));
  h += `<h3>Test map</h3><p class="meta">Which test files exercise which source files (from imports).</p>` + tbl(['Test', 'Covers'], arr(T.test_map).slice(0, 300).map(t => [loc(t.test + ':1'), arr(t.covers).slice(0, 8).map(c => `<code>${esc(c)}</code>`).join(' ')]));
  add('testing', 'Testing', total || null, h);
}

// 8. operations
{
  const o = OPS.observability || {};
  let h = `<h2>Operations &amp; debugging</h2><div class="card"><div class="kv"><b>Logging</b><span>${esc(o.logging||'–')}</span><b>Metrics</b><span>${esc(o.metrics||'–')}</span><b>Tracing</b><span>${esc(o.tracing||'–')}</span><b>Dashboards</b><span>${esc(arr(o.dashboards).join(', ')||'–')}</span></div></div>`;
  h += `<h3>Runbooks</h3>` + (arr(OPS.runbooks).length ? arr(OPS.runbooks).map(r => `<div class="card srch"><b>${esc(r.title)}</b>${r.symptom ? `<p class="meta">symptom: ${esc(r.symptom)}</p>` : ''}<ol class="seq">${arr(r.steps).map(s => `<li>${esc(s)}</li>`).join('')}</ol>${arr(r.machines).length ? `<p class="meta">machines: ${arr(r.machines).map(m => `<a href="#m-${esc(m)}">${esc(m)}</a>`).join(', ')}</p>` : ''}</div>`).join('') : empty('none recorded'));
  const symRows = []; machines.forEach(m => arr((m.debugging||{}).symptoms).forEach(s => symRows.push([`<b>${esc(s.symptom)}</b>`, `<a href="#m-${esc(m.id)}">${esc(m.id)}</a>`, esc(arr(s.likely_causes).join('; ')), esc(arr(s.checks).join('; '))])));
  h += `<h3>Symptom index</h3>` + tbl(['Symptom', 'Machine', 'Likely causes', 'Checks'], symRows);
  const det = []; machines.forEach(m => arr((m.debugging||{}).stuck_detectors).forEach(d => det.push([`<a href="#m-${esc(m.id)}">${esc(m.id)}</a>`, `<b>${esc(d.state)}</b>`, esc(d.condition), `<code>${esc(d.query||'')}</code>`])));
  h += `<h3>Stuck-state detectors</h3>` + tbl(['Machine', 'State', 'Condition', 'Query'], det);
  h += `<h3>Scheduled jobs</h3>` + tbl(['Name', 'Schedule', 'Location'], arr(OPS.scheduled_jobs).map(j => [esc(j.name||j.handler||''), esc(j.schedule||j.method||''), loc(j.loc)]));
  h += `<h3>Feature flags</h3>` + tbl(['Flag', 'Effect', 'Locations'], arr(OPS.feature_flags).map(f => [`<code>${esc(f.name)}</code>`, esc(f.effect||''), locs(arr(f.locs).slice(0,3))]));
  h += `<h3>Configuration</h3>` + tbl(['Name', 'Effect', 'Secret', 'Locations'], arr(OPS.config).slice(0, 400).map(c => [`<code>${esc(c.name)}</code>`, esc(c.effect||''), c.secret ? pill('secret','p-warn') : '', locs(arr(c.locs).slice(0,2))]));
  h += `<h3>Telemetry names</h3>` + tbl(['Kind', 'Name', 'Location'], [...arr(o.metric_names).slice(0,150).map(x => ['metric', `<code>${esc(x.name)}</code>`, locs(arr(x.locs).slice(0,1))]), ...arr(o.span_names).slice(0,100).map(x => ['span', `<code>${esc(x.name)}</code>`, locs(arr(x.locs).slice(0,1))])]);
  h += `<h3>Error catalogue</h3>` + tbl(['Error', 'Location'], arr(o.error_catalog).slice(0, 300).map(e => [`<code>${esc(e.name)}</code>`, loc(e.loc)]));
  add('operations', 'Operations & debugging', arr(OPS.runbooks).length || null, h);
}

// 9. change guide
{
  let h = `<h2>Change guide</h2><div class="grid2"><div class="card"><h3 style="margin-top:0">How to add a feature</h3>${arr(CG.how_to_add_feature).length ? `<ol class="seq">${arr(CG.how_to_add_feature).map(s => `<li class="srch">${esc(s)}</li>`).join('')}</ol>` : empty('n/a')}</div>
   <div class="card"><h3 style="margin-top:0">Definition of done</h3>${list(CG.definition_of_done) || empty('n/a')}</div>
   <div class="card"><h3 style="margin-top:0">Review checklist</h3>${list(CG.review_checklist) || empty('n/a')}</div>
   <div class="card"><h3 style="margin-top:0">Pitfalls</h3>${list(CG.pitfalls) || empty('n/a')}</div></div>`;
  h += `<h3>Patterns</h3>` + tbl(['Pattern', 'Description', 'Example'], arr(CG.patterns).map(p => [`<b>${esc(p.name)}</b>`, esc(p.description), p.example ? loc(p.example) : '']));
  const ext = []; machines.forEach(m => arr((m.change_guide||{}).extension_points).forEach(e => ext.push([`<a href="#m-${esc(m.id)}">${esc(m.id)}</a>`, loc(e.location), esc(e.description)])));
  h += `<h3>Extension points</h3>` + tbl(['Machine', 'Location', 'Description'], ext);
  add('change', 'Change guide', null, h);
}

// 10. insights
{
  let h = `<h2>Insights</h2>`;
  const hs = arr(INS.hotspots).slice(0, 40), maxc = Math.max(1, ...hs.map(x => x.churn||0)), maxs = Math.max(1, ...hs.map(x => x.signals||0));
  h += `<h3>Hotspots</h3><p class="meta">Change frequency (churn) × state-machine signal density × importance. Start refactoring and test hardening here.</p>`;
  h += tbl(['File', 'Churn', 'Signals', 'Importance', 'Why'], hs.map(x => [loc(x.file + ':1'), `<div class="bar" style="width:110px" title="${x.churn}"><i style="width:${100*(x.churn||0)/maxc}%;background:var(--warn)"></i></div> <span class="meta">${num(x.churn)}</span>`,
    `<div class="bar" style="width:110px" title="${x.signals}"><i style="width:${100*(x.signals||0)/maxs}%;background:var(--accent)"></i></div> <span class="meta">${num(x.signals)}</span>`, esc(x.importance ?? ''), esc(x.why||'')]));
  h += `<h3>Risks</h3>` + tbl(['Severity', 'Risk', 'Recommendation', 'Evidence'], arr(INS.risks).map(r => [pill(r.severity||'?', r.severity==='high'?'p-bad':r.severity==='medium'?'p-warn':'p-mut'), esc(r.title), esc(r.recommendation||''), locs(arr(r.evidence).slice(0,3))]));
  h += `<h3>Technical debt</h3>` + tbl(['Item', 'Area', 'Effort', 'Impact', 'Evidence'], arr(INS.tech_debt).map(t => [esc(t.title), esc(t.area||''), esc(t.effort||''), esc(t.impact||''), locs(arr(t.evidence).slice(0,3))]));
  h += `<h3>Recommendations</h3>` + tbl(['Priority', 'Recommendation', 'Rationale', 'Refs'], arr(INS.recommendations).map(r => [pill(r.priority||'', r.priority==='high'?'p-bad':'p-mut'), `<b>${esc(r.title)}</b>`, esc(r.rationale||''), esc(arr(r.refs).join(', '))]));
  h += `<h3>Open questions</h3>` + tbl(['Question', 'Context', 'Ask'], arr(INS.open_questions).map(q => [esc(q.question), esc(q.context||''), esc(q.ask||'')]));
  h += `<h3>Change coupling</h3><p class="meta">Files that change together across module or unit boundaries: hidden coupling.</p>` + tbl(['File A', 'File B', 'Commits together', ''], arr(INS.co_change).slice(0, 40).map(c => [loc(c.a + ':1'), loc(c.b + ':1'), num(c.count), c.crosses_units ? pill('crosses units','p-warn') : c.crosses_modules ? pill('crosses modules','p-info') : '']));
  const me = arr(S.module_edges).slice(0, 160);
  if (me.length) { const mods = {}; me.forEach(e => { mods[e.from] = (mods[e.from]||0) + e.count; mods[e.to] = (mods[e.to]||0) + e.count; });
    const top = Object.entries(mods).sort((a,b) => b[1]-a[1]).slice(0, 36).map(x => x[0]); const ts = new Set(top);
    h += `<h3>Module dependency graph</h3><p class="meta">Top ${top.length} modules by import traffic (edge label = number of imports).</p>` + graph(top.map(id => ({id, label: id.split('::').pop(), sub: id.split('::')[0]})), me.filter(e => ts.has(e.from) && ts.has(e.to)).map(e => ({from: e.from, to: e.to, label: String(e.count)})), {title: 'modules'}); }
  if (arr(INS.module_cycles).length) h += `<h3>Dependency cycles</h3>${list(arr(INS.module_cycles).map(c => c.join(' ⇄ ')))}`;
  const tiers = arr((INS.decomposition||{}).tiers);
  if (tiers.length) h += `<h3>Decomposition order</h3><p class="meta">Dependency tiers (tier 1 depends on nothing in scope): a safe order for extraction, refactoring or migration.</p>` + tbl(['Tier', 'Modules'], tiers.slice(0, 30).map((t,i) => [String(i+1), arr(t).slice(0, 40).map(x => `<span class="chip">${esc(x)}</span>`).join(' ')]));
  const cbs = arr((INS.decomposition||{}).candidate_boundaries);
  if (cbs.length) h += `<h3>Candidate service boundaries</h3>` + tbl(['Boundary', 'Members', 'Rationale'], cbs.map(c => [`<b>${esc(c.name||'')}</b>`, esc(arr(c.members||c.modules||c.units).join(', ')), esc(c.rationale||'')]));
  add('insights', 'Insights', arr(INS.hotspots).length || null, h);
}

// 11. provenance
{
  let h = `<h2>Coverage &amp; provenance</h2><div class="card"><div class="kv"><b>Generator</b><span>${esc(JSON.stringify(meta.generator||{}))}</span><b>Scope</b><span>${esc(arr(meta.scope).join(', ')||'whole repository')}</span>
    ${arr(meta.notes).length ? `<b>Steering notes</b><span>${esc(arr(meta.notes).join(' · '))}</span>` : ''}<b>Counts</b><span>${esc(Object.entries(counts).map(([k,v]) => k + ' ' + v).join(' · '))}</span></div></div>`;
  h += `<h3>Unreviewed candidates</h3><p class="meta">Signal hotspots not yet traced into a machine. The next run should start here.</p>` + tbl(['Location', 'Signals', 'Reason'], arr(M.unreviewed_candidates).slice(0, 300).map(c => [loc(c.location), chips(c.signals), esc(c.reason)]));
  h += `<h3>Dismissed</h3>` + tbl(['Location', 'Reason'], arr(M.dismissed).map(c => [loc(c.location), esc(c.reason)]));
  h += `<h3>History</h3>` + tbl(['At', 'Commit', 'Mode', 'Changed machines'], arr(meta.history).map(x => [esc(x.at||''), `<code>${esc(String(x.commit||'').slice(0,12))}</code>`, esc(x.mode||''), esc(arr(x.changed_machines).join(', '))]));
  add('provenance', 'Coverage & provenance', null, h);
}

/* ---------------- render + interactions ---------------- */
const app = document.getElementById('app');
app.innerHTML = sections.map(s => `<section id="${s.id}">${s.html}</section>`).join('');
document.getElementById('side').innerHTML = `<div class="brand">${esc(meta.title || 'System map')}</div><div class="sub">System context map · ${esc(String(commit).slice(0,8))}</div>`
  + sections.map(s => `<a href="#${s.id}" data-nav="${s.id}"><span>${esc(s.title)}</span>${s.count != null ? `<span class="n">${num(s.count)}</span>` : ''}</a>`).join('');
const toast = (t) => { const el = document.getElementById('toast'); el.textContent = t; el.classList.add('on'); setTimeout(() => el.classList.remove('on'), 1200); };
document.addEventListener('click', e => {
  const c = e.target.closest('[data-copy]'); if (c) { try { navigator.clipboard.writeText(c.dataset.copy); toast('copied ' + c.dataset.copy); } catch (_) {} }
  const tb = e.target.closest('.tabs button'); if (tb) { const box = tb.closest('.tabs'); box.querySelectorAll('button').forEach(b => b.classList.toggle('on', b === tb));
    const key = box.dataset.tabs, t = tb.dataset.t;
    if (key === 'ep') { box.parentElement.querySelectorAll('table.eptable tbody tr').forEach(tr => { const ep = tr.querySelector('[data-ep]'); tr.classList.toggle('hide', t !== '*' && ep && ep.dataset.ep !== t); }); }
    else { const body = box.parentElement; body.querySelectorAll(':scope > [data-pane]').forEach(p => p.classList.toggle('hide', p.dataset.pane !== t)); } }
  const a = e.target.closest('a[href^="#"]'); if (a) { const id = a.getAttribute('href').slice(1), el = document.getElementById(id); if (el && el.tagName === 'DETAILS') el.open = true;
    document.getElementById('side').classList.remove('open'); }
});
document.getElementById('menu').onclick = () => document.getElementById('side').classList.toggle('open');
let allOpen = false;
document.getElementById('expand').onclick = (ev) => { allOpen = !allOpen; document.querySelectorAll('details.mc').forEach(d => d.open = allOpen); ev.target.textContent = allOpen ? 'Collapse all' : 'Expand all'; };
const root = document.documentElement;
const setTheme = t => { if (t) root.setAttribute('data-theme', t); else root.removeAttribute('data-theme'); try { localStorage.setItem('scm-theme', t || ''); } catch (_) {} };
try { const t = localStorage.getItem('scm-theme'); if (t) root.setAttribute('data-theme', t); } catch (_) {}
document.getElementById('theme').onclick = () => { const cur = root.getAttribute('data-theme'); setTheme(cur === 'dark' ? 'light' : cur === 'light' ? '' : 'dark'); toast('theme: ' + (root.getAttribute('data-theme') || 'auto')); };
const q = document.getElementById('q');
let timer;
q.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(() => {
  const v = q.value.trim().toLowerCase();
  document.querySelectorAll('.srch').forEach(el => { const hit = !v || el.textContent.toLowerCase().includes(v) || (el.tagName === 'SUMMARY' && el.parentElement.textContent.toLowerCase().includes(v));
    const target = el.tagName === 'SUMMARY' ? el.parentElement : el; target.classList.toggle('hide', !hit); if (hit && v && target.tagName === 'DETAILS' && el.tagName !== 'SUMMARY') target.open = true; });
  document.querySelectorAll('details.mc').forEach(d => { if (v && !d.classList.contains('hide') && d.querySelector('.body').textContent.toLowerCase().includes(v)) d.open = true; });
}, 120); });
const navLinks = [...document.querySelectorAll('[data-nav]')];
const obs = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) navLinks.forEach(a => a.classList.toggle('active', a.dataset.nav === e.target.id)); }), {rootMargin: '-40% 0px -55% 0px'});
document.querySelectorAll('main section').forEach(s => obs.observe(s));
if (location.hash) { const el = document.getElementById(location.hash.slice(1)); if (el && el.tagName === 'DETAILS') { el.open = true; el.scrollIntoView(); } }
})();
</script>
</body>
</html>
"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--map", help="system-map.json (default: nearest docs/system-map/system-map.json)")
    ap.add_argument("--scout", help="scout.json for extra structural views (module graph); default: <map dir>/.work/scout.json if present")
    ap.add_argument("--out", help="output html (default: <map dir>/system-map.html)")
    ap.add_argument("--link", help="source link template, e.g. vscode://file/{root}/{path}:{line}")
    ap.add_argument("--root", help="absolute repo root for {root} in --link")
    a = ap.parse_args()
    mp = Path(a.map) if a.map else core.find_map()
    if not mp or not mp.exists():
        sys.exit("map not found (--map)")
    m = core.load_json(mp)
    scout_path = Path(a.scout) if a.scout else mp.parent / ".work" / "scout.json"
    scout = {}
    if scout_path.exists():
        s = core.load_json(scout_path)
        scout = {"counts": s.get("counts", {}), "module_edges": s.get("graph", {}).get("module_edges", [])[:400]}
    data = {"map": m, "scout": scout, "options": {"link": a.link or "", "root": a.root or ""}}
    raw = json.dumps(data, ensure_ascii=False).replace("</", "<\\/").replace("<!--", "<\\u0021--")
    title = (m.get("meta", {}).get("title") or "System") + " · System Map"
    out = Path(a.out) if a.out else mp.parent / "system-map.html"
    out.write_text(TEMPLATE.replace("__DATA__", raw).replace("__TITLE__", html.escape(title)).replace("__VERSION__", core.SKILL_VERSION), encoding="utf-8")
    print(f"wrote {out} ({out.stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
