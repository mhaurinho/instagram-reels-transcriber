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


def sentiment_entropy(positive: int, neutral: int, negative: int) -> dict[str, Any]:
    """Entropia de Shannon do mix de sentimento: separa consenso apático de polarização."""
    counts = [max(0, int(positive)), max(0, int(neutral)), max(0, int(negative))]
    total = sum(counts)
    if total == 0:
        return {"bits": 0.0, "normalized": 0.0, "label": "empty"}
    probs = [c / total for c in counts if c > 0]
    bits = -sum(p * math.log2(p) for p in probs)
    max_bits = math.log2(3.0)
    norm = bits / max_bits if max_bits > 0 else 0.0
    pos_p, neu_p, neg_p = counts[0] / total, counts[1] / total, counts[2] / total
    if pos_p >= 0.25 and neg_p >= 0.25:
        label = "polarized"
    elif pos_p >= 0.70:
        label = "consensus_positive"
    elif neg_p >= 0.70:
        label = "consensus_negative"
    elif neu_p >= 0.70:
        label = "consensus_neutral"
    else:
        label = "mixed"
    return {
        "bits": round(bits, 4),
        "normalized": round(norm, 4),
        "label": label,
    }


def unique_commenter_ratio(comments: Iterable[Any]) -> dict[str, Any]:
    """Mede diversidade de autores nos comentários (detecta flood/concentração)."""
    authors: list[str] = []
    for comment in comments:
        raw = getattr(comment, "author", None)
        handle = str(raw or "").strip().lstrip("@").lower()
        if handle:
            authors.append(handle)
    total = len(authors)
    if total == 0:
        return {"total": 0, "unique_authors": 0, "ratio": 0.0, "top1_share": 0.0}
    counts = Counter(authors)
    top1 = counts.most_common(1)[0][1]
    return {
        "total": total,
        "unique_authors": len(counts),
        "ratio": round(len(counts) / total, 4),
        "top1_share": round(top1 / total, 4),
    }


def compute_pmi_bigrams(
    token_segments: Iterable[list[str]],
    *,
    min_count: int = 2,
    top_n: int = 12,
) -> list[dict[str, Any]]:
    """Pointwise Mutual Information (PMI) para destacar bigramas realmente coesos/distintivos."""
    unigrams: Counter[str] = Counter()
    bigrams: Counter[tuple[str, str]] = Counter()
    total_uni = 0
    total_bi = 0
    for seg in token_segments:
        if not seg:
            continue
        unigrams.update(seg)
        total_uni += len(seg)
        for left, right in zip(seg, seg[1:]):
            bigrams[(left, right)] += 1
            total_bi += 1
    if total_uni == 0 or total_bi == 0:
        return []
    scored: list[dict[str, Any]] = []
    for (left, right), count in bigrams.items():
        if count < min_count:
            continue
        p_xy = count / total_bi
        p_x = unigrams[left] / total_uni
        p_y = unigrams[right] / total_uni
        denom = p_x * p_y
        if denom <= 0:
            continue
        pmi = math.log2(p_xy / denom)
        scored.append({"term": f"{left} {right}", "count": count, "pmi": round(pmi, 3)})
    scored.sort(key=lambda item: (item["pmi"], item["count"]), reverse=True)
    return scored[:top_n]


def _average_ranks(values: list[float]) -> list[float]:
    indexed = sorted(enumerate(values), key=lambda pair: pair[1])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(indexed):
        j = i
        while j + 1 < len(indexed) and indexed[j + 1][1] == indexed[i][1]:
            j += 1
        avg_rank = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[indexed[k][0]] = avg_rank
        i = j + 1
    return ranks


def spearman_correlation(xs: list[float], ys: list[float]) -> float | None:
    """Correlação de Spearman com ranks médios para empates (stdlib pura)."""
    if len(xs) != len(ys) or len(xs) < 5:
        return None
    rx = _average_ranks(xs)
    ry = _average_ranks(ys)
    mx = sum(rx) / len(rx)
    my = sum(ry) / len(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den_x = math.sqrt(sum((a - mx) ** 2 for a in rx))
    den_y = math.sqrt(sum((b - my) ** 2 for b in ry))
    if den_x == 0 or den_y == 0:
        return None
    return round(num / (den_x * den_y), 4)


def mann_whitney_effect(group_true: list[float], group_false: list[float]) -> dict[str, Any]:
    """Teste não-paramétrico Mann-Whitney U + tamanho de efeito rank-biserial."""
    n1, n2 = len(group_true), len(group_false)
    if n1 < 2 or n2 < 2:
        return {"n_true": n1, "n_false": n2, "status": "insufficient_n", "rank_biserial": None, "p_value": None}
    combined = group_true + group_false
    ranks = _average_ranks(combined)
    r1 = sum(ranks[:n1])
    u1 = r1 - n1 * (n1 + 1) / 2.0
    total_pairs = n1 * n2
    rank_biserial = (2.0 * u1 / total_pairs) - 1.0

    p_value: float | None = None
    if n1 >= 5 and n2 >= 5:
        mu = total_pairs / 2.0
        sigma = math.sqrt(total_pairs * (n1 + n2 + 1) / 12.0)
        if sigma > 0:
            z = (u1 - mu) / sigma
            p_value = round(math.erfc(abs(z) / math.sqrt(2.0)), 4)

    med_t = _median(group_true)
    med_f = _median(group_false)
    lift = round(math.exp(med_t - med_f), 2) if abs(med_t - med_f) < 20 else None
    return {
        "n_true": n1,
        "n_false": n2,
        "median_true": round(med_t, 4),
        "median_false": round(med_f, 4),
        "median_lift": lift,
        "rank_biserial": round(rank_biserial, 4),
        "p_value": p_value,
        "status": "ok" if p_value is not None else "low_power",
    }


def feature_lift_report(
    rows: list[dict[str, Any]],
    *,
    target_key: str = "log_lift_vs_median",
) -> dict[str, Any]:
    """Calcula correlação de Spearman e lifts não-paramétricos sobre o Feature Store."""
    numeric_cols = (
        "duration",
        "scene_cuts",
        "cuts_per_min",
        "first_cut_sec",
        "leading_silence_sec",
        "wpm",
        "caption_len",
        "transcript_len",
        "hashtag_count",
        "mention_count",
        "cta_count",
        "comment_to_like_ratio",
        "controversy_score",
        "sentiment_entropy",
        "unique_commenter_ratio",
    )
    correlations: list[dict[str, Any]] = []
    for col in numeric_cols:
        xs: list[float] = []
        ys: list[float] = []
        for row in rows:
            xv = row.get(col)
            yv = row.get(target_key)
            if xv is None or yv is None:
                continue
            try:
                xs.append(float(xv))
                ys.append(float(yv))
            except (TypeError, ValueError):
                continue
        rho = spearman_correlation(xs, ys)
        correlations.append(
            {
                "feature": col,
                "n": len(xs),
                "spearman_rho": rho,
                "status": "ok" if rho is not None else "insufficient_n",
            }
        )
    correlations.sort(key=lambda item: abs(item["spearman_rho"] or 0.0), reverse=True)

    binary_checks = {
        "first_cut_lt_2s": lambda r: (r.get("first_cut_sec") is not None and float(r["first_cut_sec"]) < 2.0),
        "no_leading_silence": lambda r: (r.get("leading_silence_sec") is not None and float(r["leading_silence_sec"]) == 0.0),
        "has_question_hook": lambda r: bool(r.get("has_question_hook")),
        "has_cta": lambda r: bool(r.get("has_cta")),
    }
    lifts: list[dict[str, Any]] = []
    for name, predicate in binary_checks.items():
        gt: list[float] = []
        gf: list[float] = []
        for row in rows:
            yv = row.get(target_key)
            if yv is None:
                continue
            if name in {"first_cut_lt_2s", "no_leading_silence"}:
                key = "first_cut_sec" if name == "first_cut_lt_2s" else "leading_silence_sec"
                if row.get(key) is None:
                    continue
            (gt if predicate(row) else gf).append(float(yv))
        lifts.append({"rule": name, **mann_whitney_effect(gt, gf)})

    return {
        "target": target_key,
        "sample_size": sum(1 for r in rows if r.get(target_key) is not None),
        "min_n_note": "Correlações exigem n >= 5; p-values de Mann-Whitney exigem >= 5 em cada grupo.",
        "correlations": correlations,
        "binary_lifts": lifts,
    }

