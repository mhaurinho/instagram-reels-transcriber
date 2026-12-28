"""SQLite Feature Store & history for Reels, snapshots, comments, SNA edges, and dataset export."""

from __future__ import annotations

import csv
import json
import math
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .analytics import extract_mentions, score_sentiment, tokenize
from .models import ReelRecord, is_short_transcript, utc_now_iso
from .stats import compute_pmi_bigrams, feature_lift_report, robust_outlier_scores

DEFAULT_DB_NAME = "reels.db"

LATEST_COMMENTS_SQL = """
SELECT c.*, r.author AS reel_author
FROM comments c
LEFT JOIN reels r ON r.shortcode = c.shortcode
INNER JOIN (
    SELECT shortcode, MAX(captured_at) AS max_ts
    FROM comments
    GROUP BY shortcode
) latest ON c.shortcode = latest.shortcode AND c.captured_at = latest.max_ts
ORDER BY c.shortcode, c.id
"""

LATEST_EDGES_SQL = """
SELECT e.id, e.shortcode, e.captured_at, e.source, e.target, e.kind, e.weight, e.context
FROM edges e
WHERE (
    e.kind = 'mention_in_caption'
    AND e.captured_at = (
        SELECT MAX(e2.captured_at)
        FROM edges e2
        WHERE e2.shortcode = e.shortcode AND e2.kind = 'mention_in_caption'
    )
) OR (
    e.kind != 'mention_in_caption'
    AND e.captured_at = (
        SELECT MAX(c.captured_at)
        FROM comments c
        WHERE c.shortcode = e.shortcode
    )
)
ORDER BY e.id ASC
"""

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS reels (
    shortcode TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    author TEXT,
    published_at TEXT,
    caption TEXT,
    transcript TEXT,
    provider TEXT,
    model TEXT,
    language TEXT,
    duration REAL,
    hashtags_json TEXT,
    mentions_json TEXT,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    shortcode TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    views INTEGER,
    likes INTEGER,
    comment_count INTEGER,
    fetched_comments INTEGER NOT NULL DEFAULT 0,
    sentiment_label TEXT,
    sentiment_score REAL,
    FOREIGN KEY (shortcode) REFERENCES reels (shortcode)
);

CREATE TABLE IF NOT EXISTS comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    shortcode TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    author TEXT,
    parent_author TEXT,
    is_reply INTEGER NOT NULL DEFAULT 0,
    text TEXT NOT NULL,
    likes INTEGER,
    published_at TEXT,
    sentiment_label TEXT,
    sentiment_score REAL,
    mentions_json TEXT,
    intent TEXT,
    is_ironic INTEGER,
    FOREIGN KEY (shortcode) REFERENCES reels (shortcode)
);

CREATE TABLE IF NOT EXISTS edges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    shortcode TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    source TEXT NOT NULL,
    target TEXT NOT NULL,
    kind TEXT NOT NULL,
    weight INTEGER NOT NULL DEFAULT 1,
    context TEXT,
    FOREIGN KEY (shortcode) REFERENCES reels (shortcode)
);

CREATE INDEX IF NOT EXISTS idx_snapshots_shortcode ON snapshots (shortcode, captured_at);
CREATE INDEX IF NOT EXISTS idx_comments_shortcode ON comments (shortcode, captured_at);
CREATE INDEX IF NOT EXISTS idx_edges_kind ON edges (kind);
CREATE INDEX IF NOT EXISTS idx_edges_source_target ON edges (source, target);
"""

REEL_FEATURE_MIGRATIONS: dict[str, str] = {
    "scene_cuts": "INTEGER",
    "cuts_per_min": "REAL",
    "first_cut_sec": "REAL",
    "leading_silence_sec": "REAL",
    "wpm": "REAL",
    "has_question_hook": "INTEGER",
    "has_cta": "INTEGER",
    "cta_count": "INTEGER",
    "hashtag_count": "INTEGER",
    "mention_count": "INTEGER",
    "caption_len": "INTEGER",
    "transcript_len": "INTEGER",
    "transcript_is_short": "INTEGER",
    "comment_to_like_ratio": "REAL",
    "controversy_score": "REAL",
    "sentiment_entropy": "REAL",
    "unique_commenter_ratio": "REAL",
    "duplicate_comments_filtered": "INTEGER",
    "latest_views": "INTEGER",
    "latest_likes": "INTEGER",
    "latest_comments": "INTEGER",
    "sentiment_label": "TEXT",
    "sentiment_score": "REAL",
    "intent_counts_json": "TEXT",
}

COMMENT_MIGRATIONS: dict[str, str] = {
    "intent": "TEXT",
    "is_ironic": "INTEGER",
}


def default_db_path(output_dir: Path) -> Path:
    return output_dir / DEFAULT_DB_NAME


def _ensure_columns(conn: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    for name, sql_type in columns.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {sql_type}")


def open_db(db_path: str | Path) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(SCHEMA_SQL)
    _ensure_columns(conn, "reels", REEL_FEATURE_MIGRATIONS)
    _ensure_columns(conn, "comments", COMMENT_MIGRATIONS)
    conn.commit()
    return conn


@contextmanager
def connect_db(db_path: str | Path) -> Iterator[sqlite3.Connection]:
    """Abre conexão SQLite garantindo fechamento do handle (crítico no Windows)."""
    conn = open_db(db_path)
    try:
        yield conn
    finally:
        conn.close()


def _norm_handle(value: str | None) -> str | None:
    if not value:
        return None
    handle = str(value).strip().lstrip("@").rstrip(".").lower()
    return handle or None


def save_record_to_db(db_path: str | Path, record: ReelRecord) -> None:
    meta = record.metadata
    captured_at = record.transcribed_at
    author = _norm_handle(meta.author)
    analytics = record.analytics or {}
    sentiment = analytics.get("sentiment") or {}
    media = analytics.get("media") or {}
    stats = analytics.get("stats") or {}
    controversy = stats.get("controversy") or {}
    entropy = stats.get("sentiment_entropy") or {}
    uniq_commenters = stats.get("unique_commenters") or {}
    intents = analytics.get("comment_intents") or {}
    ctas = list(analytics.get("cta_triggers") or [])
    hashtags = list(analytics.get("hashtags") or [])
    content_mentions = list(
        analytics.get("content_mentions")
        or extract_mentions(f"{meta.caption or ''}\n{record.transcript or ''}")
    )
    intent_counts = intents.get("intent_counts") or None

    with connect_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO reels (
                shortcode, url, author, published_at, caption, transcript,
                provider, model, language, duration, hashtags_json, mentions_json,
                scene_cuts, cuts_per_min, first_cut_sec, leading_silence_sec, wpm,
                has_question_hook, has_cta, cta_count, hashtag_count, mention_count,
                caption_len, transcript_len, transcript_is_short,
                comment_to_like_ratio, controversy_score, sentiment_entropy,
                unique_commenter_ratio, duplicate_comments_filtered,
                latest_views, latest_likes, latest_comments,
                sentiment_label, sentiment_score, intent_counts_json,
                first_seen_at, last_seen_at
            ) VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            ON CONFLICT(shortcode) DO UPDATE SET
                url = excluded.url,
                author = COALESCE(excluded.author, reels.author),
                published_at = COALESCE(excluded.published_at, reels.published_at),
                caption = COALESCE(excluded.caption, reels.caption),
                transcript = excluded.transcript,
                provider = excluded.provider,
                model = excluded.model,
                language = excluded.language,
                duration = COALESCE(excluded.duration, reels.duration),
                hashtags_json = excluded.hashtags_json,
                mentions_json = excluded.mentions_json,
                scene_cuts = COALESCE(excluded.scene_cuts, reels.scene_cuts),
                cuts_per_min = COALESCE(excluded.cuts_per_min, reels.cuts_per_min),
                first_cut_sec = COALESCE(excluded.first_cut_sec, reels.first_cut_sec),
                leading_silence_sec = COALESCE(excluded.leading_silence_sec, reels.leading_silence_sec),
                wpm = COALESCE(excluded.wpm, reels.wpm),
                has_question_hook = excluded.has_question_hook,
                has_cta = excluded.has_cta,
                cta_count = excluded.cta_count,
                hashtag_count = excluded.hashtag_count,
                mention_count = excluded.mention_count,
                caption_len = excluded.caption_len,
                transcript_len = excluded.transcript_len,
                transcript_is_short = excluded.transcript_is_short,
                comment_to_like_ratio = COALESCE(excluded.comment_to_like_ratio, reels.comment_to_like_ratio),
                controversy_score = COALESCE(excluded.controversy_score, reels.controversy_score),
                sentiment_entropy = COALESCE(excluded.sentiment_entropy, reels.sentiment_entropy),
                unique_commenter_ratio = COALESCE(excluded.unique_commenter_ratio, reels.unique_commenter_ratio),
                duplicate_comments_filtered = COALESCE(excluded.duplicate_comments_filtered, reels.duplicate_comments_filtered),
                latest_views = COALESCE(excluded.latest_views, reels.latest_views),
                latest_likes = COALESCE(excluded.latest_likes, reels.latest_likes),
                latest_comments = COALESCE(excluded.latest_comments, reels.latest_comments),
                sentiment_label = COALESCE(excluded.sentiment_label, reels.sentiment_label),
                sentiment_score = COALESCE(excluded.sentiment_score, reels.sentiment_score),
                intent_counts_json = COALESCE(excluded.intent_counts_json, reels.intent_counts_json),
                last_seen_at = excluded.last_seen_at
            """,
            (
                meta.shortcode,
                meta.url,
                author,
                meta.published_at,
                meta.caption,
                record.transcript,
                record.provider,
                record.model,
                record.language,
                meta.duration,
                json.dumps(hashtags, ensure_ascii=False),
                json.dumps(content_mentions, ensure_ascii=False),
                media.get("scene_cuts"),
                media.get("cuts_per_min"),
                media.get("first_cut_sec"),
                media.get("leading_silence_sec"),
                stats.get("wpm"),
                1 if stats.get("has_question_hook") else 0,
                1 if ctas else 0,
                len(ctas),
                len(hashtags),
                len(content_mentions),
                len((meta.caption or "").strip()),
                len((record.transcript or "").strip()),
                1 if is_short_transcript(record.transcript) else 0,
                controversy.get("comment_to_like_ratio"),
                controversy.get("score"),
                entropy.get("bits"),
                uniq_commenters.get("ratio") if uniq_commenters.get("total") else None,
                stats.get("duplicate_comments_filtered"),
                meta.views,
                meta.likes,
                meta.comments,
                sentiment.get("overall_label"),
                sentiment.get("average_score"),
                json.dumps(intent_counts, ensure_ascii=False) if intent_counts else None,
                captured_at,
                captured_at,
            ),
        )

        conn.execute(
            """
            INSERT INTO snapshots (
                shortcode, captured_at, views, likes, comment_count,
                fetched_comments, sentiment_label, sentiment_score
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                meta.shortcode,
                captured_at,
                meta.views,
                meta.likes,
                meta.comments,
                len(record.comments),
                sentiment.get("overall_label"),
                sentiment.get("average_score"),
            ),
        )

        edges_rows: list[tuple[str, str, str, str, str, int, str]] = []
        if author:
            for mentioned in content_mentions:
                target = _norm_handle(mentioned)
                if target and target != author:
                    edges_rows.append(
                        (meta.shortcode, captured_at, author, target, "mention_in_caption", 1, "content")
                    )

        for comment in record.comments:
            c_author = _norm_handle(comment.author)
            p_author = _norm_handle(comment.parent_author)
            mentions = list(comment.mentions) if comment.mentions else extract_mentions(comment.text)
            c_sent = score_sentiment(comment.text)
            is_ironic = None if comment.is_ironic is None else (1 if comment.is_ironic else 0)
            conn.execute(
                """
                INSERT INTO comments (
                    shortcode, captured_at, author, parent_author, is_reply,
                    text, likes, published_at, sentiment_label, sentiment_score,
                    mentions_json, intent, is_ironic
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    meta.shortcode,
                    captured_at,
                    c_author,
                    p_author,
                    1 if comment.is_reply else 0,
                    comment.text,
                    comment.likes,
                    comment.published_at,
                    c_sent["label"],
                    c_sent["score"],
                    json.dumps(mentions, ensure_ascii=False),
                    comment.intent,
                    is_ironic,
                ),
            )
            if not c_author:
                continue
            if comment.is_reply and p_author and p_author != c_author:
                edges_rows.append(
                    (meta.shortcode, captured_at, c_author, p_author, "reply_to", 1, comment.text[:140])
                )
            elif author and c_author != author:
                edges_rows.append(
                    (meta.shortcode, captured_at, c_author, author, "comment_on", 1, comment.text[:140])
                )
            for mentioned in mentions:
                target = _norm_handle(mentioned)
                if target and target != c_author:
                    edges_rows.append(
                        (meta.shortcode, captured_at, c_author, target, "mention_in_comment", 1, comment.text[:140])
                    )

        if edges_rows:
            conn.executemany(
                """
                INSERT INTO edges (shortcode, captured_at, source, target, kind, weight, context)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                edges_rows,
            )
        conn.commit()


def export_datasets(db_path: str | Path, output_dir: str | Path) -> dict[str, str]:
    """Exporta Feature Store tabular (`reels_features.csv`), comentários e `features_report.md`."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    with connect_db(db_path) as conn:
        reel_rows = [dict(row) for row in conn.execute("SELECT * FROM reels ORDER BY author, shortcode")]
        comment_rows = [dict(row) for row in conn.execute(LATEST_COMMENTS_SQL)]

    outlier_map = {
        row["shortcode"]: row
        for row in robust_outlier_scores(
            [
                {"shortcode": r["shortcode"], "author": r["author"], "likes": r.get("latest_likes")}
                for r in reel_rows
            ]
        )
    }

    feature_records: list[dict[str, Any]] = []
    segments: list[list[str]] = []
    for row in reel_rows:
        info = outlier_map.get(row["shortcode"]) or {}
        med_likes = info.get("author_median_likes")
        likes = row.get("latest_likes")
        log_lift = None
        if likes is not None and med_likes is not None and med_likes > 0 and info.get("author_reels_count", 0) >= 2:
            log_lift = round(math.log1p(float(likes)) - math.log1p(float(med_likes)), 4)
        rec = {
            "shortcode": row["shortcode"],
            "author": row.get("author"),
            "published_at": row.get("published_at"),
            "language": row.get("language"),
            "duration": row.get("duration"),
            "latest_views": row.get("latest_views"),
            "latest_likes": likes,
            "latest_comments": row.get("latest_comments"),
            "author_median_likes": med_likes,
            "lift_vs_median": info.get("lift_vs_median"),
            "log_lift_vs_median": log_lift,
            "robust_z": info.get("robust_z"),
            "is_outlier": 1 if info.get("is_outlier") else 0,
            "scene_cuts": row.get("scene_cuts"),
            "cuts_per_min": row.get("cuts_per_min"),
            "first_cut_sec": row.get("first_cut_sec"),
            "leading_silence_sec": row.get("leading_silence_sec"),
            "wpm": row.get("wpm"),
            "has_question_hook": row.get("has_question_hook"),
            "has_cta": row.get("has_cta"),
            "cta_count": row.get("cta_count"),
            "hashtag_count": row.get("hashtag_count"),
            "mention_count": row.get("mention_count"),
            "caption_len": row.get("caption_len"),
            "transcript_len": row.get("transcript_len"),
            "transcript_is_short": row.get("transcript_is_short"),
            "comment_to_like_ratio": row.get("comment_to_like_ratio"),
            "controversy_score": row.get("controversy_score"),
            "sentiment_label": row.get("sentiment_label"),
            "sentiment_score": row.get("sentiment_score"),
            "sentiment_entropy": row.get("sentiment_entropy"),
            "unique_commenter_ratio": row.get("unique_commenter_ratio"),
            "duplicate_comments_filtered": row.get("duplicate_comments_filtered"),
            "intent_counts_json": row.get("intent_counts_json"),
        }
        feature_records.append(rec)
        tokens = tokenize(f"{row.get('caption') or ''}\n{row.get('transcript') or ''}")
        if tokens:
            segments.append(tokens)

    reels_csv = out / "reels_features.csv"
    reel_cols = [
        "shortcode", "author", "published_at", "language", "duration",
        "latest_views", "latest_likes", "latest_comments",
        "author_median_likes", "lift_vs_median", "log_lift_vs_median", "robust_z", "is_outlier",
        "scene_cuts", "cuts_per_min", "first_cut_sec", "leading_silence_sec", "wpm",
        "has_question_hook", "has_cta", "cta_count", "hashtag_count", "mention_count",
        "caption_len", "transcript_len", "transcript_is_short",
        "comment_to_like_ratio", "controversy_score",
        "sentiment_label", "sentiment_score", "sentiment_entropy",
        "unique_commenter_ratio", "duplicate_comments_filtered", "intent_counts_json",
    ]
    with reels_csv.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=reel_cols)
        writer.writeheader()
        writer.writerows(feature_records)

    comments_csv = out / "comments_dataset.csv"
    comment_cols = [
        "shortcode", "reel_author", "captured_at", "author", "parent_author",
        "is_reply", "likes", "published_at", "sentiment_label", "sentiment_score",
        "intent", "is_ironic", "mentions_count", "text",
    ]
    with comments_csv.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=comment_cols)
        writer.writeheader()
        for row in comment_rows:
            try:
                mentions = json.loads(row.get("mentions_json") or "[]")
            except (TypeError, json.JSONDecodeError):
                mentions = []
            writer.writerow(
                {
                    "shortcode": row["shortcode"],
                    "reel_author": row.get("reel_author"),
                    "captured_at": row.get("captured_at"),
                    "author": row.get("author"),
                    "parent_author": row.get("parent_author"),
                    "is_reply": row.get("is_reply"),
                    "likes": row.get("likes"),
                    "published_at": row.get("published_at"),
                    "sentiment_label": row.get("sentiment_label"),
                    "sentiment_score": row.get("sentiment_score"),
                    "intent": row.get("intent"),
                    "is_ironic": row.get("is_ironic"),
                    "mentions_count": len(mentions),
                    "text": row.get("text"),
                }
            )

    lift = feature_lift_report(feature_records)
    pmi = compute_pmi_bigrams(segments, min_count=2, top_n=12)
    report_md = out / "features_report.md"
    report_md.write_text(
        _render_features_markdown(feature_records, comment_rows, lift, pmi),
        encoding="utf-8",
    )
    return {
        "reels_csv": str(reels_csv),
        "comments_csv": str(comments_csv),
        "report_md": str(report_md),
    }


def _render_features_markdown(
    reels: list[dict[str, Any]],
    comments: list[dict[str, Any]],
    lift: dict[str, Any],
    pmi: list[dict[str, Any]],
) -> str:
    lines = [
        f"# Relatório de Ciência de Dados — {utc_now_iso()[:10]}",
        "",
        f"- Reels no Feature Store: {len(reels)}",
        f"- Reels com baseline do criador (`>=2` Reels): {lift['sample_size']}",
        f"- Comentários/respostas no dataset: {len(comments)}",
        f"- Nota metodológica: {lift['min_n_note']}",
        "",
        "## Correlações de Spearman vs. `log_lift_vs_median`",
        "",
    ]
    ready_corr = [c for c in lift["correlations"] if c["status"] == "ok"]
    if ready_corr:
        lines.append("| Feature | n | Spearman rho |")
        lines.append("|---|---|---|")
        for c in ready_corr:
            lines.append(f"| `{c['feature']}` | {c['n']} | **{c['spearman_rho']:+.4f}** |")
    else:
        lines.append("_Amostra insuficiente (precisa de ≥ 5 Reels com baseline de criador)._")
    lines.extend(["", "## Lifts não-paramétricos (Mann-Whitney U)", ""])
    ready_lifts = [b for b in lift["binary_lifts"] if b["status"] != "insufficient_n"]
    if ready_lifts:
        lines.append("| Regra | n(True)/n(False) | Lift mediana | Rank-biserial | p-value |")
        lines.append("|---|---|---|---|---|")
        for b in ready_lifts:
            pval = f"{b['p_value']:.4f}" if b["p_value"] is not None else "n/d (baixo poder)"
            lines.append(
                f"| `{b['rule']}` | {b['n_true']}/{b['n_false']} | **{b['median_lift']}x** | {b['rank_biserial']:+.3f} | {pval} |"
            )
    else:
        lines.append("_Amostra insuficiente (precisa de ≥ 2 Reels em cada grupo True/False)._")
    lines.extend(["", "## Bigramas distintivos (PMI)", ""])
    if pmi:
        for item in pmi:
            lines.append(f"- `{item['term']}` (PMI {item['pmi']}, freq {item['count']})")
    else:
        lines.append("_Sem bigramas recorrentes (min_count=2) ainda._")
    lines.extend(["", "## Intenções de comentários (LLM)", ""])
    intents_total: dict[str, int] = {}
    irony_total = 0
    for c in comments:
        intent = c.get("intent")
        if intent:
            intents_total[intent] = intents_total.get(intent, 0) + 1
        if c.get("is_ironic") == 1:
            irony_total += 1
    if intents_total:
        for key, count in sorted(intents_total.items(), key=lambda kv: kv[1], reverse=True):
            lines.append(f"- `{key}`: {count}")
        lines.append(f"- Marcados como irônicos: {irony_total}")
    else:
        lines.append("_Rode com `--classify-comments` para popular rótulos de intenção/ironia._")
    lines.append("")
    return "\n".join(lines)
