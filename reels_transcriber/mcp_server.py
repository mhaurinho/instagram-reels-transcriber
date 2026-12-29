"""Minimal dependency-free MCP server (JSON-RPC 2.0 over stdio) for AI agents."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, TextIO

from . import __version__
from .dashboard import export_dashboard
from .doctor import run_doctor
from .envfile import load_dotenv
from .pipeline import PipelineConfig, collect_targets, run_pipeline
from .sna import compute_sna_report, export_sna
from .store import LATEST_COMMENTS_SQL, connect_db, default_db_path, export_datasets

MCP_PROTOCOL_VERSION = "2024-11-05"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "doctor",
        "description": "Check ffmpeg, yt-dlp, instaloader, and configured transcription providers (Groq/OpenAI/local).",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "transcribe_reel",
        "description": "Download, transcribe, and analyze a public Instagram Reel URL into Markdown/JSON (and optional frames, comments, LLM vision, subtitles).",
        "inputSchema": {
            "type": "object",
            "required": ["url"],
            "properties": {
                "url": {"type": "string", "description": "Public Instagram Reel or Post URL."},
                "output_dir": {"type": "string", "default": "output"},
                "provider": {"type": "string", "enum": ["auto", "openai", "groq", "local"], "default": "auto"},
                "language": {"type": "string", "description": "Optional ISO-639-1 code (e.g. pt, en)."},
                "extract_frames": {"type": "boolean", "default": False},
                "scene_frames": {"type": "boolean", "default": False},
                "fetch_comments": {"type": "boolean", "default": False},
                "fetch_replies": {"type": "boolean", "default": False},
                "max_comments": {"type": "integer", "default": 50},
                "analyze_llm": {"type": "boolean", "default": False},
                "classify_comments": {"type": "boolean", "default": False},
                "subtitles": {"type": "boolean", "default": False},
                "force": {"type": "boolean", "default": False},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "list_reels",
        "description": "List Reels stored in the local SQLite Feature Store (reels.db) with pacing, controversy, and sentiment metrics.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "output_dir": {"type": "string", "default": "output"},
                "author": {"type": "string", "description": "Optional creator @handle filter."},
                "limit": {"type": "integer", "default": 20},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_reel_detail",
        "description": "Read full caption, transcript, measured pacing, stats, intent counts, and top latest comments for a single shortcode from reels.db.",
        "inputSchema": {
            "type": "object",
            "required": ["shortcode"],
            "properties": {
                "shortcode": {"type": "string", "description": "Instagram Reel shortcode."},
                "output_dir": {"type": "string", "default": "output"},
                "max_comments": {"type": "integer", "default": 15},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_sna_report",
        "description": "Compute Social Network Analysis (PageRank, cross-creator audience, reply threads, TF-IDF, MAD outliers, velocity) over reels.db.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "output_dir": {"type": "string", "default": "output"},
                "top_n": {"type": "integer", "default": 15},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "export_artifacts",
        "description": "Export SNA reports, tabular DS Feature Store CSVs, and/or offline interactive HTML dashboard from reels.db.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "output_dir": {"type": "string", "default": "output"},
                "targets": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["sna", "dataset", "dashboard"]},
                    "default": ["sna", "dataset", "dashboard"],
                },
            },
            "additionalProperties": False,
        },
    },
]


def _text_result(payload: Any, *, is_error: bool = False) -> dict[str, Any]:
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, indent=2)
    return {
        "content": [{"type": "text", "text": text}],
        "isError": is_error,
    }


def _call_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name == "doctor":
        code, report = run_doctor()
        return _text_result({"exit_code": code, "report": report.strip()}, is_error=code != 0)

    output_dir = Path(str(arguments.get("output_dir") or "output"))
    db_path = default_db_path(output_dir)

    if name == "transcribe_reel":
        url = str(arguments.get("url") or "").strip()
        if not url:
            return _text_result("Missing required argument: url", is_error=True)
        try:
            targets = collect_targets([url])
        except ValueError as exc:
            return _text_result(str(exc), is_error=True)
        logs: list[str] = []
        config = PipelineConfig(
            output_dir=output_dir,
            provider=str(arguments.get("provider") or "auto"),
            language=arguments.get("language") or None,
            extract_frames=bool(arguments.get("extract_frames", False)),
            scene_frames=bool(arguments.get("scene_frames", False)),
            fetch_comments=bool(arguments.get("fetch_comments", False)),
            fetch_replies=bool(arguments.get("fetch_replies", False)),
            max_comments=max(1, int(arguments.get("max_comments") or 50)),
            analyze_llm=bool(arguments.get("analyze_llm", False)),
            classify_comments=bool(arguments.get("classify_comments", False)),
            subtitles=bool(arguments.get("subtitles", False)),
            force=bool(arguments.get("force", False)),
        )
        res = run_pipeline(targets, config, log=logs.append)
        item = res.items[0] if res.items else None
        if item is not None and item.status == "error":
            return _text_result({"status": "error", "error": item.error, "logs": logs}, is_error=True)
        rec = res.records[0] if res.records else None
        return _text_result(
            {
                "status": item.status if item else "empty",
                "shortcode": item.shortcode if item else None,
                "files": item.files if item else {},
                "provider": rec.provider if rec else None,
                "language": rec.language if rec else None,
                "likes": rec.metadata.likes if rec else None,
                "comment_count": rec.metadata.comments if rec else None,
                "fetched_comments": len(rec.comments) if rec else 0,
                "comments_error": rec.comments_error if rec else None,
                "transcript_preview": (rec.transcript[:400] if rec else ""),
                "analytics_keys": sorted((rec.analytics or {}).keys()) if rec else [],
                "run_metrics": res.run_metrics,
                "logs": logs,
            }
        )

    if not db_path.is_file():
        return _text_result(f"SQLite database not found: {db_path}", is_error=True)

    if name == "list_reels":
        author = str(arguments.get("author") or "").strip().lstrip("@").lower() or None
        limit = max(1, min(200, int(arguments.get("limit") or 20)))
        sql = (
            "SELECT shortcode, author, url, published_at, language, duration, "
            "latest_likes, latest_comments, cuts_per_min, first_cut_sec, "
            "leading_silence_sec, wpm, controversy_score, sentiment_label, sentiment_entropy "
            "FROM reels "
        )
        params: list[Any] = []
        if author:
            sql += "WHERE LOWER(author) = ? "
            params.append(author)
        sql += "ORDER BY latest_likes DESC, shortcode ASC LIMIT ?"
        params.append(limit)
        with connect_db(db_path) as conn:
            rows = [dict(row) for row in conn.execute(sql, params)]
        return _text_result({"db_path": str(db_path), "count": len(rows), "reels": rows})

    if name == "get_reel_detail":
        shortcode = str(arguments.get("shortcode") or "").strip()
        if not shortcode:
            return _text_result("Missing required argument: shortcode", is_error=True)
        max_comments = max(1, min(100, int(arguments.get("max_comments") or 15)))
        with connect_db(db_path) as conn:
            row = conn.execute("SELECT * FROM reels WHERE shortcode = ?", (shortcode,)).fetchone()
            if row is None:
                return _text_result(f"Reel not found in {db_path}: {shortcode}", is_error=True)
            reel_dict = dict(row)
            comments = sorted(
                (dict(c) for c in conn.execute(LATEST_COMMENTS_SQL) if c["shortcode"] == shortcode),
                key=lambda c: (-(c.get("likes") or 0), c.get("id") or 0),
            )[:max_comments]
        try:
            intent_counts = json.loads(reel_dict.get("intent_counts_json") or "{}")
        except (TypeError, json.JSONDecodeError):
            intent_counts = {}
        return _text_result(
            {
                "shortcode": reel_dict["shortcode"],
                "author": reel_dict.get("author"),
                "url": reel_dict.get("url"),
                "published_at": reel_dict.get("published_at"),
                "language": reel_dict.get("language"),
                "duration": reel_dict.get("duration"),
                "likes": reel_dict.get("latest_likes"),
                "comment_count": reel_dict.get("latest_comments"),
                "views": reel_dict.get("latest_views"),
                "caption": reel_dict.get("caption"),
                "transcript": reel_dict.get("transcript"),
                "pacing": {
                    "scene_cuts": reel_dict.get("scene_cuts"),
                    "cuts_per_min": reel_dict.get("cuts_per_min"),
                    "first_cut_sec": reel_dict.get("first_cut_sec"),
                    "leading_silence_sec": reel_dict.get("leading_silence_sec"),
                    "wpm": reel_dict.get("wpm"),
                },
                "stats": {
                    "controversy_score": reel_dict.get("controversy_score"),
                    "comment_to_like_ratio": reel_dict.get("comment_to_like_ratio"),
                    "sentiment_label": reel_dict.get("sentiment_label"),
                    "sentiment_score": reel_dict.get("sentiment_score"),
                    "sentiment_entropy": reel_dict.get("sentiment_entropy"),
                    "unique_commenter_ratio": reel_dict.get("unique_commenter_ratio"),
                },
                "intent_counts": intent_counts,
                "top_comments": [
                    {
                        "author": c.get("author"),
                        "likes": c.get("likes"),
                        "is_reply": bool(c.get("is_reply")),
                        "parent_author": c.get("parent_author"),
                        "sentiment_label": c.get("sentiment_label"),
                        "intent": c.get("intent"),
                        "is_ironic": bool(c["is_ironic"]) if c.get("is_ironic") is not None else None,
                        "text": c.get("text"),
                    }
                    for c in comments
                ],
            }
        )

    if name == "get_sna_report":
        top_n = max(1, min(100, int(arguments.get("top_n") or 15)))
        return _text_result(compute_sna_report(db_path, top_n=top_n))

    if name == "export_artifacts":
        targets_req = list(arguments.get("targets") or ["sna", "dataset", "dashboard"])
        written: dict[str, Any] = {}
        if "sna" in targets_req:
            written["sna"] = export_sna(db_path, output_dir)
        if "dataset" in targets_req:
            written["dataset"] = export_datasets(db_path, output_dir)
        if "dashboard" in targets_req:
            written["dashboard"] = export_dashboard(db_path, output_dir)
        return _text_result({"output_dir": str(output_dir), "written": written})

    return _text_result(f"Unknown tool: {name}", is_error=True)


def handle_request(message: dict[str, Any]) -> dict[str, Any] | None:
    """Process a single JSON-RPC 2.0 MCP message and return a response dict (or None for notifications)."""
    method = message.get("method")
    msg_id = message.get("id")
    params = message.get("params") or {}

    if msg_id is None:
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "instagram-reels-transcriber", "version": __version__},
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        name = str(params.get("name") or "")
        arguments = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        try:
            result = _call_tool(name, arguments)
        except Exception as exc:
            result = _text_result(f"Tool error ({type(exc).__name__}): {exc}", is_error=True)
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve_stdio(stdin: TextIO = sys.stdin, stdout: TextIO = sys.stdout) -> int:
    """Serve MCP over newline-delimited JSON-RPC 2.0 on stdio."""
    for raw_line in stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError as exc:
            resp: dict[str, Any] = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            stdout.flush()
            continue
        if not isinstance(message, dict):
            continue
        response = handle_request(message)
        if response is not None:
            stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            stdout.flush()
    return 0


def main() -> int:
    load_dotenv()
    return serve_stdio()


if __name__ == "__main__":
    raise SystemExit(main())
