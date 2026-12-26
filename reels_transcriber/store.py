"""SQLite persistence for Reels metadata, engagement snapshots, comments, and SNA edges."""

from __future__ import annotations

from contextlib import contextmanager
import json
import sqlite3
from pathlib import Path
from typing import Iterator

from .analytics import extract_mentions, score_sentiment
from .models import ReelRecord

DEFAULT_DB_NAME = "reels.db"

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


def default_db_path(output_dir: Path) -> Path:
    return output_dir / DEFAULT_DB_NAME


def open_db(db_path: str | Path) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(SCHEMA_SQL)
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
    hashtags = list(analytics.get("hashtags") or [])
    content_mentions = list(
        analytics.get("content_mentions")
        or extract_mentions(f"{meta.caption or ''}\n{record.transcript or ''}")
    )

    with connect_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO reels (
                shortcode, url, author, published_at, caption, transcript,
                provider, model, language, duration, hashtags_json, mentions_json,
                first_seen_at, last_seen_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            conn.execute(
                """
                INSERT INTO comments (
                    shortcode, captured_at, author, parent_author, is_reply,
                    text, likes, published_at, sentiment_label, sentiment_score, mentions_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
