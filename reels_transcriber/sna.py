"""Stdlib Social Network Analysis (SNA) exporter built on top of the SQLite history."""

from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from datetime import datetime
from itertools import combinations
from pathlib import Path
from typing import Any

from .analytics import tokenize
from .models import utc_now_iso
from .stats import compute_pagerank, compute_tfidf_terms, robust_outlier_scores
from .store import connect_db


def _parse_iso(stamp: str | None) -> datetime | None:
    if not stamp:
        return None
    text = str(stamp).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def compute_sna_report(db_path: str | Path, *, top_n: int = 15) -> dict[str, Any]:
    with connect_db(db_path) as conn:
        reels_rows = list(
            conn.execute("SELECT shortcode, author, url, caption, transcript, hashtags_json FROM reels")
        )
        snapshots_rows = list(
            conn.execute(
                "SELECT shortcode, captured_at, views, likes, comment_count, sentiment_score "
                "FROM snapshots ORDER BY shortcode, captured_at ASC, id ASC"
            )
        )
        comments_count = conn.execute("SELECT COUNT(*) FROM comments").fetchone()[0]
        edges_rows = list(
            conn.execute(
                "SELECT shortcode, captured_at, source, target, kind, weight FROM edges ORDER BY id ASC"
            )
        )

    reel_author_map = {row["shortcode"]: row["author"] for row in reels_rows}
    nodes: set[str] = {str(row["author"]) for row in reels_rows if row["author"]}
    edge_kind_counts: Counter[str] = Counter()
    mention_in_degree: Counter[str] = Counter()
    mention_pairs: Counter[tuple[str, str, str]] = Counter()
    reply_pairs: Counter[tuple[str, str]] = Counter()
    commenter_counts: Counter[str] = Counter()
    commenter_creators: dict[str, set[str]] = defaultdict(set)

    for row in edges_rows:
        src = str(row["source"])
        dst = str(row["target"])
        kind = str(row["kind"])
        weight = int(row["weight"] or 1)
        nodes.add(src)
        nodes.add(dst)
        edge_kind_counts[kind] += weight

        if kind in {"mention_in_caption", "mention_in_comment"}:
            mention_in_degree[dst] += weight
            mention_pairs[(src, dst, kind)] += weight
        elif kind == "reply_to":
            reply_pairs[(src, dst)] += weight
        elif kind == "comment_on":
            commenter_counts[src] += weight
            creator = reel_author_map.get(row["shortcode"]) or dst
            commenter_creators[src].add(creator)

    # Hashtag co-occurrence across distinct Reels
    hashtag_pairs: Counter[tuple[str, str]] = Counter()
    for row in reels_rows:
        try:
            tags = sorted({str(tag).lower() for tag in json.loads(row["hashtags_json"] or "[]") if tag})
        except (TypeError, json.JSONDecodeError):
            tags = []
        for left, right in combinations(tags, 2):
            hashtag_pairs[(left, right)] += 1

    # Engagement velocity across temporal snapshots
    snaps_by_reel: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in snapshots_rows:
        snaps_by_reel[str(row["shortcode"])].append(dict(row))

    velocity: list[dict[str, Any]] = []
    for shortcode, snaps in snaps_by_reel.items():
        if len(snaps) < 2:
            continue
        first, last = snaps[0], snaps[-1]
        dt_start = _parse_iso(first["captured_at"])
        dt_end = _parse_iso(last["captured_at"])
        hours = round((dt_end - dt_start).total_seconds() / 3600, 3) if dt_start and dt_end else None
        delta_likes = (
            (last["likes"] - first["likes"])
            if last["likes"] is not None and first["likes"] is not None
            else None
        )
        delta_comments = (
            (last["comment_count"] - first["comment_count"])
            if last["comment_count"] is not None and first["comment_count"] is not None
            else None
        )
        velocity.append(
            {
                "shortcode": shortcode,
                "author": reel_author_map.get(shortcode),
                "snapshots": len(snaps),
                "elapsed_hours": hours,
                "delta_likes": delta_likes,
                "delta_comments": delta_comments,
                "likes_per_hour": (
                    round(delta_likes / hours, 2)
                    if delta_likes is not None and hours and hours > 0
                    else None
                ),
                "comments_per_hour": (
                    round(delta_comments / hours, 2)
                    if delta_comments is not None and hours and hours > 0
                    else None
                ),
            }
        )
    velocity.sort(key=lambda item: item.get("likes_per_hour") or item.get("delta_likes") or 0, reverse=True)

    cross_creator = [
        {
            "handle": handle,
            "comments": commenter_counts[handle],
            "distinct_creators": len(creators),
            "creators": sorted(creators),
        }
        for handle, creators in commenter_creators.items()
        if len(creators) >= 2
    ]
    cross_creator.sort(key=lambda item: (item["distinct_creators"], item["comments"]), reverse=True)

    # PageRank ponderado sobre todas as arestas sociais
    pr_edges = [
        (str(row["source"]), str(row["target"]), float(row["weight"] or 1))
        for row in edges_rows
    ]
    pagerank_top = [
        {"handle": handle, "score": score}
        for handle, score in compute_pagerank(pr_edges)[:top_n]
    ]

    # TF-IDF de termos distintivos entre Reels do banco
    docs = {
        str(row["shortcode"]): tokenize(f"{row['caption'] or ''}\n{row['transcript'] or ''}")
        for row in reels_rows
    }
    tfidf_terms = compute_tfidf_terms(docs, top_n=8)

    # Robust Outlier Score (MAD sobre log1p(likes)) usando o último snapshot de cada Reel
    latest_rows = [
        {
            "shortcode": shortcode,
            "author": reel_author_map.get(shortcode),
            "likes": snaps[-1]["likes"],
        }
        for shortcode, snaps in snaps_by_reel.items()
    ]
    outlier_reels = robust_outlier_scores(latest_rows)[:top_n]

    return {
        "generated_at": utc_now_iso(),
        "db_path": str(db_path),
        "summary": {
            "reels_count": len(reels_rows),
            "snapshots_count": len(snapshots_rows),
            "comments_count": comments_count,
            "nodes_count": len(nodes),
            "edges_count": len(edges_rows),
            "edge_counts_by_kind": dict(edge_kind_counts),
        },
        "pagerank_top": pagerank_top,
        "top_mentioned_accounts": [
            {"handle": handle, "mentions": count}
            for handle, count in mention_in_degree.most_common(top_n)
        ],
        "mention_pairs": [
            {"source": src, "target": dst, "kind": kind, "weight": weight}
            for (src, dst, kind), weight in mention_pairs.most_common(top_n)
        ],
        "reply_pairs": [
            {"source": src, "target": dst, "weight": weight}
            for (src, dst), weight in reply_pairs.most_common(top_n)
        ],
        "top_commenters": [
            {
                "handle": handle,
                "comments": count,
                "distinct_creators": len(commenter_creators[handle]),
                "creators": sorted(commenter_creators[handle]),
            }
            for handle, count in commenter_counts.most_common(top_n)
        ],
        "cross_creator_audience": cross_creator[:top_n],
        "hashtag_cooccurrence": [
            {"pair": [left, right], "count": count}
            for (left, right), count in hashtag_pairs.most_common(top_n)
        ],
        "distinctive_terms_tfidf": tfidf_terms,
        "outlier_reels": outlier_reels,
        "engagement_velocity": velocity[:top_n],
    }


def render_sna_markdown(report: dict[str, Any]) -> str:
    summary = report["summary"]
    lines = [
        f"# Relatório SNA — {report['generated_at'][:10]}",
        "",
        f"- Reels no histórico: {summary['reels_count']}",
        f"- Snapshots temporais: {summary['snapshots_count']}",
        f"- Comentários/respostas armazenados: {summary['comments_count']}",
        f"- Nós (contas): {summary['nodes_count']}",
        f"- Arestas (interações): {summary['edges_count']}",
    ]
    if summary["edge_counts_by_kind"]:
        kinds = ", ".join(f"{k}={v}" for k, v in sorted(summary["edge_counts_by_kind"].items()))
        lines.append(f"- Por tipo: {kinds}")
    lines.append("")

    def _section(title: str, rows: list[str]) -> None:
        lines.append(f"## {title}")
        lines.append("")
        if rows:
            lines.extend(rows)
        else:
            lines.append("_Sem dados suficientes ainda._")
        lines.append("")

    _section(
        "PageRank (nós mais centrais)",
        [f"- @{item['handle']} (score {item['score']:.4f})" for item in report.get("pagerank_top", [])],
    )
    _section(
        "Contas mais mencionadas",
        [f"- @{item['handle']} ({item['mentions']} menções)" for item in report["top_mentioned_accounts"]],
    )
    _section(
        "Menções e collabs (pares)",
        [
            f"- @{item['source']} → @{item['target']} ({item['kind']}, peso {item['weight']})"
            for item in report["mention_pairs"]
        ],
    )
    _section(
        "Threads de resposta (reply_to)",
        [f"- @{item['source']} → @{item['target']} (peso {item['weight']})" for item in report["reply_pairs"]],
    )
    _section(
        "Audiência em comum entre criadores",
        [
            f"- @{item['handle']}: {item['distinct_creators']} criadores ({', '.join('@' + c for c in item['creators'])}, {item['comments']} comentários)"
            for item in report["cross_creator_audience"]
        ],
    )
    _section(
        "Co-ocorrência de hashtags",
        [f"- {item['pair'][0]} + {item['pair'][1]} ({item['count']} Reels)" for item in report["hashtag_cooccurrence"]],
    )
    _section(
        "Termos distintivos por Reel (TF-IDF)",
        [
            f"- `{sc}`: " + ", ".join(item["term"] for item in terms[:6])
            for sc, terms in (report.get("distinctive_terms_tfidf") or {}).items()
            if terms
        ],
    )
    _section(
        "Outliers por criador (MAD robusto em log1p(likes))",
        [
            f"- `{item['shortcode']}` (@{item['author']}): {item['likes']} likes, "
            f"mediana {item['author_median_likes']}, lift {item['lift_vs_median']}x, "
            f"z={item['robust_z']} ({'OUTLIER' if item['is_outlier'] else item['status']})"
            for item in report.get("outlier_reels", [])
        ],
    )
    _section(
        "Velocidade de engajamento (snapshots)",
        [
            f"- `{item['shortcode']}` (@{item['author'] or 'n/d'}): "
            f"Δlikes={item['delta_likes']}, Δcomments={item['delta_comments']}, "
            f"{item['elapsed_hours']}h ({item['likes_per_hour']} likes/h)"
            for item in report["engagement_velocity"]
        ],
    )
    return "\n".join(lines)


def export_sna(db_path: str | Path, output_dir: str | Path, *, top_n: int = 15) -> dict[str, str]:
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    report = compute_sna_report(db_path, top_n=top_n)

    json_path = out / "sna_graph.json"
    md_path = out / "sna_report.md"
    csv_path = out / "sna_edges.csv"

    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_sna_markdown(report), encoding="utf-8")

    with connect_db(db_path) as conn:
        rows = conn.execute(
            "SELECT source, target, kind, weight, shortcode, captured_at FROM edges ORDER BY id ASC"
        )
        with csv_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["source", "target", "kind", "weight", "shortcode", "captured_at"])
            for row in rows:
                writer.writerow(
                    [row["source"], row["target"], row["kind"], row["weight"], row["shortcode"], row["captured_at"]]
                )

    return {
        "json": str(json_path),
        "markdown": str(md_path),
        "csv": str(csv_path),
    }
