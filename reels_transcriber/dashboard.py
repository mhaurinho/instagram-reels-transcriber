"""Self-contained interactive HTML dashboard generator over the SQLite Feature Store (stdlib only)."""

from __future__ import annotations

import html
import json
from collections import Counter
from pathlib import Path
from typing import Any

from .models import utc_now_iso
from .sna import compute_sna_report
from .stats import robust_outlier_scores
from .store import LATEST_COMMENTS_SQL, LATEST_EDGES_SQL, connect_db

DEFAULT_DASHBOARD_NAME = "dashboard.html"
MAX_GRAPH_NODES = 80


def build_dashboard_data(db_path: str | Path) -> dict[str, Any]:
    sna = compute_sna_report(db_path, top_n=25)
    with connect_db(db_path) as conn:
        reel_rows = [dict(row) for row in conn.execute("SELECT * FROM reels ORDER BY latest_likes DESC, shortcode ASC")]
        comment_rows = sorted(
            (dict(row) for row in conn.execute(LATEST_COMMENTS_SQL)),
            key=lambda c: (-(c.get("likes") or 0), c.get("id") or 0),
        )
        edge_rows = [dict(row) for row in conn.execute(LATEST_EDGES_SQL)]
        snapshot_rows = [
            dict(row)
            for row in conn.execute(
                "SELECT shortcode, captured_at, likes, comment_count FROM snapshots ORDER BY shortcode, captured_at ASC, id ASC"
            )
        ]

    outlier_map = {
        row["shortcode"]: row
        for row in robust_outlier_scores(
            [{"shortcode": r["shortcode"], "author": r["author"], "likes": r.get("latest_likes")} for r in reel_rows]
        )
    }

    comments_by_reel: dict[str, list[dict[str, Any]]] = {}
    intent_totals: Counter[str] = Counter()
    sentiment_totals: Counter[str] = Counter()
    irony_total = 0
    for c in comment_rows:
        comments_by_reel.setdefault(str(c["shortcode"]), []).append(c)
        if c.get("intent"):
            intent_totals[str(c["intent"])] += 1
        if c.get("sentiment_label"):
            sentiment_totals[str(c["sentiment_label"])] += 1
        if c.get("is_ironic") == 1:
            irony_total += 1

    reels_payload: list[dict[str, Any]] = []
    creators: set[str] = set()
    controversy_vals: list[float] = []
    for r in reel_rows:
        sc = str(r["shortcode"])
        author = str(r.get("author") or "unknown")
        creators.add(author)
        out_info = outlier_map.get(sc) or {}
        cs = r.get("controversy_score")
        if cs is not None:
            controversy_vals.append(float(cs))
        try:
            intent_counts = json.loads(r.get("intent_counts_json") or "{}")
        except (TypeError, json.JSONDecodeError):
            intent_counts = {}
        top_comments = [
            {
                "author": c.get("author") or "anon",
                "likes": c.get("likes") or 0,
                "sentiment": c.get("sentiment_label") or "neutral",
                "intent": c.get("intent"),
                "is_ironic": bool(c.get("is_ironic")),
                "text": str(c.get("text") or "")[:240],
            }
            for c in comments_by_reel.get(sc, [])[:6]
        ]
        reels_payload.append(
            {
                "shortcode": sc,
                "url": r.get("url") or f"https://www.instagram.com/reel/{sc}/",
                "author": author,
                "published_at": r.get("published_at") or "",
                "language": r.get("language") or "n/d",
                "duration": r.get("duration"),
                "likes": r.get("latest_likes") or 0,
                "comment_count": (
                    r.get("latest_comments")
                    if r.get("latest_comments") is not None
                    else len(comments_by_reel.get(sc, []))
                ),
                "views": r.get("latest_views"),
                "scene_cuts": r.get("scene_cuts"),
                "cuts_per_min": r.get("cuts_per_min"),
                "first_cut_sec": r.get("first_cut_sec"),
                "leading_silence_sec": r.get("leading_silence_sec"),
                "wpm": r.get("wpm"),
                "has_question_hook": bool(r.get("has_question_hook")),
                "has_cta": bool(r.get("has_cta")),
                "comment_to_like_ratio": r.get("comment_to_like_ratio"),
                "controversy_score": cs,
                "sentiment_label": r.get("sentiment_label") or "neutral",
                "sentiment_score": r.get("sentiment_score") or 0.0,
                "sentiment_entropy": r.get("sentiment_entropy"),
                "unique_commenter_ratio": r.get("unique_commenter_ratio"),
                "lift_vs_median": out_info.get("lift_vs_median"),
                "is_outlier": bool(out_info.get("is_outlier")),
                "intent_counts": intent_counts,
                "caption": str(r.get("caption") or "")[:360],
                "transcript": str(r.get("transcript") or "")[:480],
                "top_comments": top_comments,
            }
        )

    # Compact graph capped at MAX_GRAPH_NODES highest-degree/PageRank nodes for crisp 60fps canvas.
    pr_map = {item["handle"]: item["score"] for item in sna.get("pagerank_top", [])}
    degree: Counter[str] = Counter()
    agg_edges: Counter[tuple[str, str, str]] = Counter()
    for e in edge_rows:
        src = str(e["source"])
        dst = str(e["target"])
        kind = str(e["kind"])
        w = int(e["weight"] or 1)
        degree[src] += w
        degree[dst] += w
        agg_edges[(src, dst, kind)] += w

    ranked_nodes = sorted(
        degree.keys(),
        key=lambda n: (1 if n in creators else 0, pr_map.get(n, 0.0), degree[n]),
        reverse=True,
    )[:MAX_GRAPH_NODES]
    allowed = set(ranked_nodes)
    mentioned_set = {dst for (_src, dst, kind) in agg_edges if kind == "mention_in_caption"}
    nodes_payload = [
        {
            "id": node,
            "role": "creator" if node in creators else ("hub" if node in mentioned_set else "commenter"),
            "degree": degree[node],
            "pagerank": pr_map.get(node, 0.0),
        }
        for node in ranked_nodes
    ]
    edges_payload = [
        {"source": src, "target": dst, "kind": kind, "weight": weight}
        for (src, dst, kind), weight in agg_edges.items()
        if src in allowed and dst in allowed
    ]
    unique_graph_nodes = set(degree.keys()) | creators

    author_by_sc = {str(r["shortcode"]): str(r.get("author") or "unknown") for r in reel_rows}
    snaps_by_sc: dict[str, list[dict[str, Any]]] = {}
    for row in snapshot_rows:
        if row.get("likes") is None:
            continue
        snaps_by_sc.setdefault(str(row["shortcode"]), []).append(
            {
                "captured_at": str(row.get("captured_at") or ""),
                "likes": int(row["likes"]),
                "comment_count": int(row["comment_count"]) if row.get("comment_count") is not None else None,
            }
        )
    snapshots_series = [
        {"shortcode": sc, "author": author_by_sc.get(sc, "unknown"), "points": pts}
        for sc, pts in snaps_by_sc.items()
        if len(pts) >= 2
    ][:8]

    return {
        "generated_at": utc_now_iso(),
        "summary": {
            "reels_count": len(reels_payload),
            "creators_count": len(creators),
            "comments_count": len(comment_rows),
            "nodes_count": len(unique_graph_nodes),
            "edges_count": len(edge_rows),
            "avg_controversy": round(sum(controversy_vals) / len(controversy_vals), 1) if controversy_vals else None,
            "irony_count": irony_total,
        },
        "creators": sorted(creators),
        "intent_totals": dict(intent_totals.most_common()),
        "sentiment_totals": dict(sentiment_totals.most_common()),
        "reels": reels_payload,
        "graph": {
            "nodes": nodes_payload,
            "edges": edges_payload,
        },
        "pagerank_top": sna.get("pagerank_top", [])[:12],
        "cross_creator_audience": sna.get("cross_creator_audience", [])[:12],
        "snapshots_series": snapshots_series,
    }


def _safe_json_for_script(payload: dict[str, Any]) -> str:
    return (
        json.dumps(payload, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )


def render_dashboard_html(data: dict[str, Any]) -> str:
    safe_json = _safe_json_for_script(data)
    gen = html.escape(str(data.get("generated_at", ""))[:19].replace("T", " ") + " UTC")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Instagram Reels Transcriber — Analytics &amp; SNA Dashboard</title>
<style>
  :root {{
    --bg: #0b0e14;
    --panel: #131823;
    --panel-2: #19202e;
    --border: #253047;
    --text: #e6ecf5;
    --muted: #8b9ab5;
    --accent: #7c5cff;
    --cyan: #22d3ee;
    --green: #34d399;
    --amber: #fbbf24;
    --red: #f87171;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
    background: radial-gradient(circle at top right, #181f33 0%, var(--bg) 45%);
    color: var(--text); line-height: 1.45;
  }}
  .wrap {{ max-width: 1280px; margin: 0 auto; padding: 24px 20px 48px; }}
  header {{ display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 16px; margin-bottom: 20px; }}
  h1 {{ margin: 0; font-size: 1.45rem; letter-spacing: -0.02em; }}
  .sub {{ color: var(--muted); font-size: 0.85rem; margin-top: 2px; }}
  .controls {{ display: flex; gap: 10px; flex-wrap: wrap; }}
  input, select {{
    background: var(--panel); color: var(--text); border: 1px solid var(--border);
    border-radius: 10px; padding: 8px 12px; font-size: 0.88rem; outline: none;
  }}
  input:focus, select:focus {{ border-color: var(--accent); }}
  .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(165px, 1fr)); gap: 12px; margin-bottom: 20px; }}
  .kpi {{
    background: var(--panel); border: 1px solid var(--border); border-radius: 14px;
    padding: 14px 16px;
  }}
  .kpi .label {{ color: var(--muted); font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.04em; }}
  .kpi .val {{ font-size: 1.55rem; font-weight: 700; margin-top: 4px; }}
  .grid-2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-bottom: 20px; }}
  @media (max-width: 900px) {{ .grid-2 {{ grid-template-columns: 1fr; }} }}
  .card {{
    background: var(--panel); border: 1px solid var(--border); border-radius: 14px;
    padding: 16px 18px; margin-bottom: 20px;
  }}
  .card h2 {{ margin: 0 0 12px; font-size: 1rem; display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }}
  .bar-row {{ display: grid; grid-template-columns: 150px 1fr 56px; align-items: center; gap: 10px; margin: 8px 0; font-size: 0.86rem; }}
  .bar-track {{ height: 10px; background: var(--panel-2); border-radius: 999px; overflow: hidden; }}
  .bar-fill {{ height: 100%; border-radius: 999px; }}
  .pills {{ display: flex; flex-wrap: wrap; gap: 6px; }}
  .pill {{
    border: 1px solid var(--border); background: var(--panel-2); color: var(--muted);
    padding: 4px 10px; border-radius: 999px; font-size: 0.78rem; cursor: pointer;
  }}
  .pill.active {{ background: var(--accent); border-color: var(--accent); color: #fff; }}
  #sna-wrap {{ position: relative; }}
  canvas {{ width: 100%; height: 400px; background: #0d121c; border-radius: 12px; border: 1px solid var(--border); display: block; }}
  .tooltip {{
    position: absolute; z-index: 10; pointer-events: none; background: rgba(11,14,20,0.95); border: 1px solid var(--border);
    padding: 8px 10px; border-radius: 8px; font-size: 0.78rem; color: var(--text); display: none; max-width: 260px;
  }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.86rem; }}
  th, td {{ padding: 10px 8px; border-bottom: 1px solid var(--border); text-align: left; }}
  th {{ color: var(--muted); font-weight: 600; cursor: pointer; user-select: none; white-space: nowrap; }}
  th:hover {{ color: var(--text); }}
  tr.reel-row {{ cursor: pointer; }}
  tr.reel-row:hover {{ background: rgba(124,92,255,0.08); }}
  .badge {{
    display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 0.74rem; font-weight: 600;
  }}
  .b-high {{ background: rgba(248,113,113,0.18); color: var(--red); }}
  .b-mod {{ background: rgba(251,191,36,0.18); color: var(--amber); }}
  .b-low {{ background: rgba(52,211,153,0.18); color: var(--green); }}
  .b-neu {{ background: rgba(139,154,181,0.18); color: var(--muted); }}
  .detail-cell {{ background: var(--panel-2); padding: 14px 16px; }}
  .detail-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }}
  @media (max-width: 800px) {{ .detail-grid {{ grid-template-columns: 1fr; }} }}
  .comment-item {{ padding: 6px 0; border-bottom: 1px solid rgba(255,255,255,0.06); font-size: 0.82rem; }}
  a {{ color: var(--cyan); text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
  footer {{ color: var(--muted); font-size: 0.8rem; text-align: center; margin-top: 24px; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>Instagram Reels Transcriber — Dashboard</h1>
      <div class="sub">Generated {gen} · Self-contained local report over SQLite Feature Store &amp; SNA graph</div>
    </div>
    <div class="controls">
      <input id="search" type="search" placeholder="Search caption, transcript, @author..." />
      <select id="creator-filter"><option value="">All creators</option></select>
    </div>
  </header>

  <section class="kpis" id="kpis"></section>

  <div class="grid-2">
    <section class="card">
      <h2>Controversy vs. Likes <span class="sub">hover dots to inspect</span></h2>
      <div id="scatter-wrap" style="position:relative;">
        <svg id="scatter" viewBox="0 0 520 260" style="width:100%;height:auto;"></svg>
        <div id="scatter-tip" class="tooltip"></div>
      </div>
    </section>
    <section class="card">
      <h2 id="mix-title">Audience Signals</h2>
      <div id="mix-bars"></div>
    </section>
  </div>

  <section class="card">
    <h2>
      <span>Social Network Graph (SNA)</span>
      <span class="pills" id="edge-filters"></span>
    </h2>
    <div id="sna-wrap">
      <canvas id="sna-canvas" width="1200" height="400"></canvas>
      <div id="sna-tip" class="tooltip"></div>
    </div>
    <div class="sub" style="margin-top:8px;">
      Colors: <span style="color:#a78bfa">● Creator</span> · <span style="color:#22d3ee">● Mentioned hub</span> · <span style="color:#8b9ab5">● Commenter</span> · Drag nodes to inspect threads.
    </div>
  </section>

  <div class="grid-2">
    <section class="card">
      <h2>Top PageRank Nodes <span class="sub">network centrality</span></h2>
      <div id="pagerank-bars"></div>
    </section>
    <section class="card">
      <h2>Cross-Creator Audience <span class="sub">shared commenters</span></h2>
      <div id="cross-list"></div>
    </section>
  </div>

  <section class="card">
    <h2>Snapshot Growth Curve <span class="sub">likes across repeated runs</span></h2>
    <div id="snapshots-wrap"></div>
  </section>

  <section class="card">
    <h2>Reels Feature Store <span class="sub">click a row for transcript &amp; top comments</span></h2>
    <div style="overflow-x:auto;">
      <table>
        <thead>
          <tr>
            <th data-k="author">Creator</th>
            <th data-k="shortcode">Reel</th>
            <th data-k="likes">Likes</th>
            <th data-k="comment_count">Comments</th>
            <th data-k="cuts_per_min">Cuts/min</th>
            <th data-k="first_cut_sec">1st cut</th>
            <th data-k="wpm">WPM</th>
            <th data-k="controversy_score">Controversy</th>
            <th data-k="sentiment_entropy">Entropy</th>
            <th data-k="sentiment_label">Sentiment</th>
          </tr>
        </thead>
        <tbody id="reels-tbody"></tbody>
      </table>
    </div>
  </section>

  <footer>Generated offline by <strong>instagram-reels-transcriber</strong> (zero external CDNs).</footer>
</div>

<script id="dashboard-data" type="application/json">{safe_json}</script>
<script>
const DATA = JSON.parse(document.getElementById("dashboard-data").textContent);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}}[c]));

// KPIs
const s = DATA.summary;
const kpis = [
  ["Reels", s.reels_count],
  ["Creators", s.creators_count],
  ["Comments/Replies", s.comments_count],
  ["SNA Nodes", s.nodes_count],
  ["SNA Edges", s.edges_count],
  ["Avg Controversy", s.avg_controversy != null ? s.avg_controversy + "/100" : "n/d"],
  ["Ironic (LLM)", s.irony_count],
];
document.getElementById("kpis").innerHTML = kpis.map(([l,v]) =>
  `<div class="kpi"><div class="label">${{esc(l)}}</div><div class="val">${{esc(v)}}</div></div>`
).join("");

// Creator filter
const cf = document.getElementById("creator-filter");
DATA.creators.forEach(c => {{ const o = document.createElement("option"); o.value = c; o.textContent = "@" + c; cf.appendChild(o); }});

// Audience mix bars (prefer LLM intents when present)
const hasIntents = Object.keys(DATA.intent_totals || {{}}).length > 0;
const mixObj = hasIntents ? DATA.intent_totals : DATA.sentiment_totals;
document.getElementById("mix-title").textContent = hasIntents ? "Comment Intents (LLM Batch)" : "Sentiment Mix (Lexicon)";
const mixColors = {{
  praise:"#34d399", positive:"#34d399", tag_friend:"#22d3ee", question:"#60a5fa",
  neutral:"#8b9ab5", objection:"#fbbf24", support_complaint:"#f87171", negative:"#f87171",
  cta_request:"#a78bfa", spam:"#64748b",
}};
const mixTotal = Object.values(mixObj).reduce((a,b) => a+b, 0) || 1;
document.getElementById("mix-bars").innerHTML = Object.entries(mixObj).length
  ? Object.entries(mixObj).map(([k,v]) => {{
      const pct = ((v / mixTotal) * 100).toFixed(1);
      return `<div class="bar-row"><span>${{esc(k)}}</span><div class="bar-track"><div class="bar-fill" style="width:${{pct}}%;background:${{mixColors[k]||'#7c5cff'}}"></div></div><span style="text-align:right;color:var(--muted)">${{pct}}%</span></div>`;
    }}).join("")
  : `<div class="sub">No comments classified yet. Run with --fetch-comments --classify-comments.</div>`;

// Controversy vs Likes scatter SVG
function renderScatter(reels) {{
  const svg = document.getElementById("scatter");
  const tip = document.getElementById("scatter-tip");
  const W = 520, H = 260, pad = 42;
  const maxLogLikes = Math.max(1, ...reels.map(r => Math.log10((r.likes || 0) + 1)));
  let out = `
    <rect x="${{pad}}" y="12" width="${{W-pad-16}}" height="${{(H-pad-12)*0.4}}" fill="rgba(248,113,113,0.06)"/>
    <rect x="${{pad}}" y="${{12+(H-pad-12)*0.4}}" width="${{W-pad-16}}" height="${{(H-pad-12)*0.3}}" fill="rgba(251,191,36,0.05)"/>
    <line x1="${{pad}}" y1="${{H-pad}}" x2="${{W-16}}" y2="${{H-pad}}" stroke="#253047"/>
    <line x1="${{pad}}" y1="12" x2="${{pad}}" y2="${{H-pad}}" stroke="#253047"/>
    <text x="${{W/2}}" y="${{H-8}}" fill="#8b9ab5" font-size="11" text-anchor="middle">log10(likes)</text>
    <text x="12" y="${{H/2}}" fill="#8b9ab5" font-size="11" transform="rotate(-90 12 ${{H/2}})" text-anchor="middle">Controversy</text>
    <text x="${{pad-6}}" y="18" fill="#8b9ab5" font-size="10" text-anchor="end">100</text>
    <text x="${{pad-6}}" y="${{H-pad}}" fill="#8b9ab5" font-size="10" text-anchor="end">0</text>
  `;
  reels.forEach((r, idx) => {{
    const x = pad + ((Math.log10((r.likes||0)+1)) / maxLogLikes) * (W - pad - 28) + 6;
    const cs = r.controversy_score ?? 0;
    const y = (H - pad) - (cs / 100) * (H - pad - 18);
    const col = cs >= 60 ? "#f87171" : cs >= 30 ? "#fbbf24" : "#34d399";
    out += `<circle class="pt" data-i="${{idx}}" cx="${{x.toFixed(1)}}" cy="${{y.toFixed(1)}}" r="7" fill="${{col}}" fill-opacity="0.88" stroke="#0b0e14" stroke-width="1.5" style="cursor:pointer"/>`;
    out += `<text x="${{x.toFixed(1)}}" y="${{(y-10).toFixed(1)}}" fill="#cdd6e8" font-size="10" text-anchor="middle">@${{esc(r.author)}}</text>`;
  }});
  svg.innerHTML = out;
  svg.querySelectorAll(".pt").forEach(el => {{
    el.addEventListener("mouseenter", () => {{
      const r = reels[Number(el.dataset.i)];
      tip.style.display = "block";
      tip.innerHTML = `<strong>@${{esc(r.author)}}</strong> (${{esc(r.shortcode)}})<br>Likes: ${{Number(r.likes).toLocaleString()}} · Comments: ${{r.comment_count}}<br>Controversy: ${{r.controversy_score ?? "n/d"}}/100`;
    }});
    el.addEventListener("mousemove", (ev) => {{
      const box = svg.getBoundingClientRect();
      tip.style.left = (ev.clientX - box.left + 12) + "px";
      tip.style.top = (ev.clientY - box.top - 10) + "px";
    }});
    el.addEventListener("mouseleave", () => tip.style.display = "none");
  }});
}}

// Table sorting & filtering
let sortKey = "likes", sortDir = -1, expanded = new Set();
function badgeCont(v) {{
  if (v == null) return '<span class="badge b-neu">n/d</span>';
  const cls = v >= 60 ? "b-high" : v >= 30 ? "b-mod" : "b-low";
  return `<span class="badge ${{cls}}">${{v.toFixed(1)}}</span>`;
}}
function filteredReels() {{
  const q = document.getElementById("search").value.trim().toLowerCase();
  const cr = cf.value;
  return DATA.reels
    .filter(r => (!cr || r.author === cr) && (!q || (r.author+" "+r.shortcode+" "+r.caption+" "+r.transcript).toLowerCase().includes(q)))
    .sort((a,b) => {{
      const av = a[sortKey] ?? -Infinity, bv = b[sortKey] ?? -Infinity;
      if (typeof av === "string") return av.localeCompare(String(bv)) * sortDir;
      return (Number(av) - Number(bv)) * sortDir;
    }});
}}
function renderTable() {{
  const rows = filteredReels();
  renderScatter(rows);
  const tbody = document.getElementById("reels-tbody");
  tbody.innerHTML = rows.map(r => {{
    const open = expanded.has(r.shortcode);
    let html = `<tr class="reel-row" data-sc="${{esc(r.shortcode)}}">
      <td>@${{esc(r.author)}}${{r.is_outlier ? ' <span class="badge b-mod">outlier</span>' : ''}}</td>
      <td><a href="${{esc(r.url)}}" target="_blank" rel="noopener" onclick="event.stopPropagation()">${{esc(r.shortcode)}}</a></td>
      <td>${{Number(r.likes).toLocaleString()}}</td>
      <td>${{r.comment_count}}</td>
      <td>${{r.cuts_per_min ?? "n/d"}}</td>
      <td>${{r.first_cut_sec != null ? r.first_cut_sec + "s" : "n/d"}}</td>
      <td>${{r.wpm ?? "n/d"}}</td>
      <td>${{badgeCont(r.controversy_score)}}</td>
      <td>${{r.sentiment_entropy != null ? r.sentiment_entropy.toFixed(2) : "n/d"}}</td>
      <td>${{esc(r.sentiment_label)}}</td>
    </tr>`;
    if (open) {{
      const commentsHtml = (r.top_comments || []).map(c =>
        `<div class="comment-item"><strong>@${{esc(c.author)}}</strong> (${{c.likes}} likes${{c.intent ? ' · '+esc(c.intent) : ''}}${{c.is_ironic ? ' · ironic' : ''}}): ${{esc(c.text)}}</div>`
      ).join("") || '<div class="sub">No comments stored.</div>';
      html += `<tr><td colspan="10" class="detail-cell"><div class="detail-grid">
        <div><strong>Caption</strong><p style="margin:4px 0 10px;color:var(--muted);font-size:0.83rem">${{esc(r.caption || "—")}}</p>
        <strong>Transcript</strong><p style="margin:4px 0 0;color:var(--muted);font-size:0.83rem">${{esc(r.transcript || "(empty)")}}</p></div>
        <div><strong>Top Comments</strong>${{commentsHtml}}</div>
      </div></td></tr>`;
    }}
    return html;
  }}).join("");
  tbody.querySelectorAll(".reel-row").forEach(tr => tr.addEventListener("click", () => {{
    const sc = tr.dataset.sc;
    if (expanded.has(sc)) expanded.delete(sc); else expanded.add(sc);
    renderTable();
  }}));
}}
document.querySelectorAll("th[data-k]").forEach(th => th.addEventListener("click", () => {{
  const k = th.dataset.k;
  if (sortKey === k) sortDir *= -1; else {{ sortKey = k; sortDir = -1; }}
  renderTable();
}}));
document.getElementById("search").addEventListener("input", renderTable);
cf.addEventListener("change", renderTable);
renderTable();

// Interactive Force-Directed SNA Canvas
const canvas = document.getElementById("sna-canvas");
const ctx = canvas.getContext("2d");
const snaTip = document.getElementById("sna-tip");
const kinds = ["all", ...Array.from(new Set(DATA.graph.edges.map(e => e.kind))).sort()];
let activeKind = "all";
const ef = document.getElementById("edge-filters");
ef.innerHTML = kinds.map(k => `<button class="pill ${{k==='all'?'active':''}}" data-kind="${{esc(k)}}">${{esc(k)}}</button>`).join("");
ef.querySelectorAll(".pill").forEach(btn => btn.addEventListener("click", () => {{
  activeKind = btn.dataset.kind;
  ef.querySelectorAll(".pill").forEach(b => b.classList.toggle("active", b === btn));
  drawGraph();
}}));

const W = canvas.width, H = canvas.height;
const nodes = DATA.graph.nodes.map((n, i) => {{
  const angle = (i / Math.max(1, DATA.graph.nodes.length)) * Math.PI * 2;
  const rad = n.role === "creator" ? 90 : 160 + (i % 5) * 18;
  return {{ ...n, x: W/2 + Math.cos(angle)*rad, y: H/2 + Math.sin(angle)*rad, vx: 0, vy: 0 }};
}});
const nodeById = Object.fromEntries(nodes.map(n => [n.id, n]));
const edges = DATA.graph.edges.filter(e => nodeById[e.source] && nodeById[e.target]);
const edgeColors = {{ reply_to:"#34d399", mention_in_caption:"#22d3ee", mention_in_comment:"#fbbf24", comment_on:"#475569" }};

function stepSim(ticks) {{
  for (let t = 0; t < ticks; t++) {{
    for (let i = 0; i < nodes.length; i++) {{
      for (let j = i + 1; j < nodes.length; j++) {{
        const a = nodes[i], b = nodes[j];
        let dx = b.x - a.x, dy = b.y - a.y;
        const dist2 = dx*dx + dy*dy + 25;
        const rep = 900 / dist2;
        dx *= rep; dy *= rep;
        a.vx -= dx; a.vy -= dy; b.vx += dx; b.vy += dy;
      }}
    }}
    edges.forEach(e => {{
      const a = nodeById[e.source], b = nodeById[e.target];
      const dx = b.x - a.x, dy = b.y - a.y;
      const dist = Math.sqrt(dx*dx + dy*dy) || 1;
      const force = (dist - 85) * 0.015;
      a.vx += (dx/dist)*force; a.vy += (dy/dist)*force;
      b.vx -= (dx/dist)*force; b.vy -= (dy/dist)*force;
    }});
    nodes.forEach(n => {{
      n.vx += (W/2 - n.x) * 0.004; n.vy += (H/2 - n.y) * 0.004;
      n.x = Math.max(24, Math.min(W-24, n.x + n.vx * 0.5));
      n.y = Math.max(24, Math.min(H-24, n.y + n.vy * 0.5));
      n.vx *= 0.72; n.vy *= 0.72;
    }});
  }}
}}
let dragging = null, hovered = null;
function drawGraph() {{
  ctx.clearRect(0, 0, W, H);
  if (!nodes.length) {{
    ctx.fillStyle = "#8b9ab5";
    ctx.font = "14px ui-sans-serif, system-ui";
    ctx.textAlign = "center";
    ctx.fillText("No social edges yet — run with --fetch-comments or captions containing @mentions.", W/2, H/2);
    ctx.textAlign = "start";
    return;
  }}
  edges.forEach(e => {{
    if (activeKind !== "all" && e.kind !== activeKind) return;
    const a = nodeById[e.source], b = nodeById[e.target];
    ctx.strokeStyle = edgeColors[e.kind] || "#475569";
    ctx.globalAlpha = hovered && (hovered.id === a.id || hovered.id === b.id) ? 0.95 : 0.35;
    ctx.lineWidth = Math.min(3.5, 0.8 + e.weight * 0.4);
    ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
  }});
  ctx.globalAlpha = 1;
  nodes.forEach(n => {{
    const r = n.role === "creator" ? 11 : (n.role === "hub" ? 8 : Math.min(9, 4 + Math.sqrt(n.degree)));
    ctx.fillStyle = n.role === "creator" ? "#a78bfa" : (n.role === "hub" ? "#22d3ee" : "#8b9ab5");
    ctx.beginPath(); ctx.arc(n.x, n.y, r, 0, Math.PI*2); ctx.fill();
    if (hovered && hovered.id === n.id) {{ ctx.strokeStyle = "#fff"; ctx.lineWidth = 2; ctx.stroke(); }}
    if (n.role === "creator" || n.role === "hub" || (hovered && hovered.id === n.id)) {{
      ctx.fillStyle = "#e6ecf5"; ctx.font = "12px ui-sans-serif, system-ui"; ctx.fillText("@" + n.id, n.x + r + 4, n.y + 4);
    }}
  }});
}}
function canvasPos(ev) {{
  const rect = canvas.getBoundingClientRect();
  return {{ x: (ev.clientX - rect.left) * (W / rect.width), y: (ev.clientY - rect.top) * (H / rect.height) }};
}}
function pickNode(pos) {{
  return nodes.find(n => Math.hypot(n.x - pos.x, n.y - pos.y) <= (n.role === "creator" ? 14 : 10)) || null;
}}
canvas.addEventListener("mousedown", (ev) => {{ dragging = pickNode(canvasPos(ev)); }});
window.addEventListener("mouseup", () => {{ dragging = null; }});
canvas.addEventListener("mousemove", (ev) => {{
  const pos = canvasPos(ev);
  if (dragging) {{ dragging.x = pos.x; dragging.y = pos.y; drawGraph(); return; }}
  hovered = pickNode(pos);
  drawGraph();
  if (hovered) {{
    const rect = canvas.getBoundingClientRect();
    snaTip.style.display = "block";
    snaTip.style.left = (ev.clientX - rect.left + 12) + "px";
    snaTip.style.top = (ev.clientY - rect.top - 10) + "px";
    snaTip.innerHTML = `<strong>@${{esc(hovered.id)}}</strong><br>Role: ${{esc(hovered.role)}}<br>Degree: ${{hovered.degree}} · PageRank: ${{hovered.pagerank.toFixed(4)}}`;
  }} else {{ snaTip.style.display = "none"; }}
}});
stepSim(140);
drawGraph();

// Top PageRank & Cross-Creator Audience
const prList = DATA.pagerank_top || [];
const prMax = Math.max(0.0001, ...prList.map(x => Number(x.score) || 0));
document.getElementById("pagerank-bars").innerHTML = prList.length
  ? prList.slice(0, 8).map(item => {{
      const pct = ((Number(item.score) || 0) / prMax * 100).toFixed(1);
      return `<div class="bar-row"><span>@${{esc(item.handle)}}</span><div class="bar-track"><div class="bar-fill" style="width:${{pct}}%;background:#7c5cff"></div></div><span style="text-align:right;color:var(--muted)">${{Number(item.score).toFixed(3)}}</span></div>`;
    }}).join("")
  : `<div class="sub">No PageRank centrality data yet.</div>`;

const crossList = DATA.cross_creator_audience || [];
document.getElementById("cross-list").innerHTML = crossList.length
  ? crossList.slice(0, 8).map(item =>
      `<div class="comment-item"><strong>@${{esc(item.handle)}}</strong> · <span style="color:var(--cyan)">${{item.distinct_creators}} creators</span> (${{(item.creators || []).map(c => "@" + esc(c)).join(", ")}}) · ${{item.comments}} comments</div>`
    ).join("")
  : `<div class="sub">No commenters shared across 2+ creators yet.</div>`;

// Temporal Snapshot Growth Curve SVG
const snapSeries = DATA.snapshots_series || [];
const snapWrap = document.getElementById("snapshots-wrap");
if (!snapSeries.length) {{
  snapWrap.innerHTML = `<div class="sub">No multi-snapshot Reels yet. Re-run a Reel later with <code>--force</code> to plot likes growth over time.</div>`;
}} else {{
  const W2 = 960, H2 = 220, pL = 56, pR = 160, pT = 18, pB = 34;
  const palette = ["#7c5cff", "#22d3ee", "#34d399", "#fbbf24", "#f87171", "#a78bfa", "#60a5fa", "#fb7185"];
  const allPts = snapSeries.flatMap(sr => sr.points);
  const allTimes = allPts.map(pt => Date.parse(pt.captured_at) || 0);
  const minT = Math.min(...allTimes), maxT = Math.max(...allTimes);
  const spanT = Math.max(1, maxT - minT);
  const maxLikes = Math.max(1, ...allPts.map(pt => pt.likes));
  let sSvg = `<svg viewBox="0 0 ${{W2}} ${{H2}}" style="width:100%;height:auto;">
    <line x1="${{pL}}" y1="${{H2-pB}}" x2="${{W2-pR}}" y2="${{H2-pB}}" stroke="#253047"/>
    <line x1="${{pL}}" y1="${{pT}}" x2="${{pL}}" y2="${{H2-pB}}" stroke="#253047"/>
    <text x="${{pL-8}}" y="${{pT+6}}" fill="#8b9ab5" font-size="10" text-anchor="end">${{maxLikes.toLocaleString()}}</text>
    <text x="${{pL-8}}" y="${{H2-pB}}" fill="#8b9ab5" font-size="10" text-anchor="end">0</text>`;
  snapSeries.forEach((sr, idx) => {{
    const col = palette[idx % palette.length];
    const coords = sr.points.map(pt => {{
      const t = Date.parse(pt.captured_at) || minT;
      const x = pL + ((t - minT) / spanT) * (W2 - pL - pR - 12);
      const y = (H2 - pB) - (pt.likes / maxLikes) * (H2 - pT - pB);
      return [x, y, pt.likes];
    }});
    sSvg += `<polyline fill="none" stroke="${{col}}" stroke-width="2.2" points="${{coords.map(c => c[0].toFixed(1)+','+c[1].toFixed(1)).join(' ')}}"/>`;
    coords.forEach(c => {{ sSvg += `<circle cx="${{c[0].toFixed(1)}}" cy="${{c[1].toFixed(1)}}" r="3.5" fill="${{col}}"/>`; }});
    const ly = pT + 14 + idx * 18;
    sSvg += `<circle cx="${{W2-pR+16}}" cy="${{ly-4}}" r="4" fill="${{col}}"/><text x="${{W2-pR+26}}" y="${{ly}}" fill="#cdd6e8" font-size="11">@${{esc(sr.author)}} · ${{esc(sr.shortcode)}}</text>`;
  }});
  sSvg += `</svg>`;
  snapWrap.innerHTML = sSvg;
}}
</script>
</body>
</html>
"""


def export_dashboard(db_path: str | Path, output_dir: str | Path) -> str:
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    data = build_dashboard_data(db_path)
    target = out / DEFAULT_DASHBOARD_NAME
    target.write_text(render_dashboard_html(data), encoding="utf-8")
    return str(target)
