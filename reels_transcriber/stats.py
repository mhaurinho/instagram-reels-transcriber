"""Lightweight probability, statistics, deduplication, TF-IDF, and PageRank helpers (stdlib only)."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Iterable

WORD_RE = re.compile(r"[^\W\d_]{2,}", re.UNICODE)


def wilson_interval(successes: int, total: int, *, z: float = 1.96) -> dict[str, Any]:
    """Intervalo de confiança de Wilson para proporções (evita viés com amostra pequena)."""
    n = max(0, int(total))
    k = max(0, min(int(successes), n))
    if n == 0:
        return {"proportion": 0.0, "lower": 0.0, "upper": 0.0, "n": 0}
    p = k / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = (p + z2 / (2.0 * n)) / denom
    margin = (z / denom) * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n)) / n)
    return {
        "proportion": round(p, 4),
        "lower": round(max(0.0, center - margin), 4),
        "upper": round(min(1.0, center + margin), 4),
        "n": n,
    }


def comment_to_like_ratio(comment_count: int | None, likes: int | None) -> float | None:
    if comment_count is None or likes is None or likes <= 0:
        return None
    return round(comment_count / likes, 4)


def controversy_index(
    *,
    comment_count: int | None,
    likes: int | None,
    negative_percent: float = 0.0,
    reply_ratio: float = 0.0,
) -> dict[str, Any]:
    """Combina comments/likes, % negativo e taxa de respostas em um score 0–100."""
    ctl = comment_to_like_ratio(comment_count, likes)
    ctl_component = min(1.0, (ctl or 0.0) / 0.15)
    neg_component = min(1.0, max(0.0, float(negative_percent)) / 40.0)
    reply_component = min(1.0, max(0.0, float(reply_ratio)) / 0.5)
    score = round(100.0 * (0.45 * ctl_component + 0.40 * neg_component + 0.15 * reply_component), 1)
    if score >= 60.0:
        level = "high"
    elif score >= 30.0:
        level = "moderate"
    else:
        level = "low"
    return {
        "score": score,
        "level": level,
        "comment_to_like_ratio": ctl,
        "negative_percent": round(float(negative_percent), 1),
        "reply_ratio": round(float(reply_ratio), 3),
    }


def speech_wpm(transcript: str | None, duration: float | None) -> float | None:
    if not transcript or duration is None or duration <= 0:
        return None
    words = WORD_RE.findall(transcript)
    if not words:
        return None
    return round(len(words) / (duration / 60.0), 1)


def _parse_stamp(value: str | None) -> datetime | None:
    if not value:
        return None
    text = str(value).strip()
    if len(text) == 10 and text[4] == "-" and text[7] == "-":
        try:
            return datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def age_adjusted_velocity(
    *,
    likes: int | None,
    comment_count: int | None,
    published_at: str | None,
    captured_at: str | None,
) -> dict[str, Any] | None:
    dt_pub = _parse_stamp(published_at)
    dt_cap = _parse_stamp(captured_at)
    if dt_pub is None or dt_cap is None:
        return None
    hours = (dt_cap - dt_pub).total_seconds() / 3600.0
    if hours <= 0:
        return None
    return {
        "hours_since_publish": round(hours, 2),
        "likes_per_hour": round(likes / hours, 2) if likes is not None else None,
        "comments_per_hour": round(comment_count / hours, 2) if comment_count is not None else None,
    }


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2 == 1:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def robust_outlier_scores(items: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Calcula lift vs. mediana e robust Z-score (MAD) em log1p(likes) por criador."""
    by_author: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        author = str(item.get("author") or "").strip().lower()
        likes = item.get("likes")
        if not author or likes is None or likes < 0:
            continue
        by_author[author].append(item)

    results: list[dict[str, Any]] = []
    for author, rows in by_author.items():
        raw_likes = [float(row["likes"]) for row in rows]
        med_likes = _median(raw_likes)
        log_likes = [math.log1p(val) for val in raw_likes]
        med_log = _median(log_likes)
        abs_devs = [abs(val - med_log) for val in log_likes]
        mad = _median(abs_devs) if abs_devs else 0.0

        for row, likes_val, log_val in zip(rows, raw_likes, log_likes):
            lift = round(likes_val / med_likes, 2) if med_likes > 0 else None
            if len(rows) < 3 or mad == 0:
                robust_z = None
                is_outlier = False
                status = "insufficient_history" if len(rows) < 3 else "flat_distribution"
            else:
                robust_z = round((log_val - med_log) / (1.4826 * mad), 2)
                is_outlier = robust_z >= 1.5 and (lift or 0.0) >= 1.5
                status = "ok"
            results.append(
                {
                    "shortcode": row.get("shortcode"),
                    "author": author,
                    "likes": int(likes_val),
                    "author_reels_count": len(rows),
                    "author_median_likes": round(med_likes, 1),
                    "lift_vs_median": lift,
                    "robust_z": robust_z,
                    "is_outlier": is_outlier,
                    "status": status,
                }
            )
    results.sort(key=lambda r: (r["is_outlier"], r["robust_z"] or -999, r["lift_vs_median"] or 0), reverse=True)
    return results


def deduplicate_comments(
    comments: Iterable[Any],
    *,
    similarity_threshold: float = 0.75,
    min_tokens: int = 6,
) -> tuple[list[Any], int]:
    """Filtra comentários quase duplicados/copiados (Jaccard) para não inflar keywords."""
    kept: list[Any] = []
    seen_sets: list[set[str]] = []
    duplicates = 0

    for comment in comments:
        text = str(getattr(comment, "text", comment) or "")
        tokens = set(WORD_RE.findall(text.lower()))
        if len(tokens) < min_tokens:
            kept.append(comment)
            continue
        is_dup = False
        for prev in seen_sets:
            union = len(tokens | prev)
            if union == 0:
                continue
            if (len(tokens & prev) / union) >= similarity_threshold:
                is_dup = True
                break
        if is_dup:
            duplicates += 1
            continue
        seen_sets.append(tokens)
        kept.append(comment)
    return kept, duplicates


def compute_tfidf_terms(
    documents: dict[str, list[str]],
    *,
    top_n: int = 8,
) -> dict[str, list[dict[str, Any]]]:
    """Calcula TF-IDF em Python puro entre documentos (Reels)."""
    n_docs = len(documents)
    if n_docs == 0:
        return {}
    df: Counter[str] = Counter()
    tfs: dict[str, Counter[str]] = {}
    for doc_id, tokens in documents.items():
        counts = Counter(tokens)
        tfs[doc_id] = counts
        df.update(counts.keys())

    output: dict[str, list[dict[str, Any]]] = {}
    for doc_id, counts in tfs.items():
        total = sum(counts.values())
        if total == 0:
            output[doc_id] = []
            continue
        scored = []
        for term, count in counts.items():
            tf = count / total
            idf = math.log((1.0 + n_docs) / (1.0 + df[term])) + 1.0
            scored.append({"term": term, "score": round(tf * idf, 4), "count": count})
        scored.sort(key=lambda item: (item["score"], item["count"]), reverse=True)
        output[doc_id] = scored[:top_n]
    return output


def compute_pagerank(
    edges: Iterable[tuple[str, str, float]],
    *,
    damping: float = 0.85,
    iterations: int = 40,
) -> list[tuple[str, float]]:
    """PageRank ponderado via power iteration (stdlib pura)."""
    out_weights: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    nodes: set[str] = set()
    for src, dst, weight in edges:
        w = max(0.0, float(weight))
        if w <= 0:
            continue
        nodes.add(src)
        nodes.add(dst)
        out_weights[src][dst] += w

    n = len(nodes)
    if n == 0:
        return []
    out_totals = {node: sum(out_weights[node].values()) for node in nodes}
    ranks = {node: 1.0 / n for node in nodes}
    base = (1.0 - damping) / n

    for _ in range(iterations):
        dangling_sum = sum(ranks[node] for node in nodes if out_totals[node] == 0.0)
        new_ranks = {node: base + damping * (dangling_sum / n) for node in nodes}
        for src, targets in out_weights.items():
            total = out_totals[src]
            if total == 0.0:
                continue
            share = damping * ranks[src] / total
            for dst, weight in targets.items():
                new_ranks[dst] += share * weight
        ranks = new_ranks

    ranked = sorted(ranks.items(), key=lambda pair: pair[1], reverse=True)
    return [(node, round(score, 6)) for node, score in ranked]
