"""Render Markdown notes and JSON records, and detect already transcribed Reels."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable

from .models import ReelRecord, RunItem, is_short_transcript, utc_now_iso

FORMAT_CHOICES = ("md", "json", "both")
PROCESSED_FILENAME = "processed.json"


def wanted_extensions(fmt: str) -> tuple[str, ...]:
    if fmt == "md":
        return (".md",)
    if fmt == "json":
        return (".json",)
    if fmt == "both":
        return (".md", ".json")
    raise ValueError(f"Formato inválido: {fmt}")


def reel_dir(output_dir: Path, shortcode: str) -> Path:
    return output_dir / shortcode


def record_paths(output_dir: Path, shortcode: str, fmt: str) -> dict[str, Path]:
    folder = reel_dir(output_dir, shortcode)
    paths: dict[str, Path] = {}
    for ext in wanted_extensions(fmt):
        key = "markdown" if ext == ".md" else "json"
        paths[key] = folder / f"{shortcode}{ext}"
    return paths


def already_transcribed(output_dir: Path, shortcode: str, fmt: str) -> bool:
    paths = record_paths(output_dir, shortcode, fmt)
    if all(path.is_file() for path in paths.values()):
        return True
    # Also accept a previous flat layout: output/SHORTCODE.md
    flat_ok = True
    for ext in wanted_extensions(fmt):
        if not (output_dir / f"{shortcode}{ext}").is_file():
            flat_ok = False
            break
    return flat_ok


def load_processed(output_dir: Path) -> dict[str, Any]:
    path = output_dir / PROCESSED_FILENAME
    if not path.is_file():
        return {"updated_at": None, "shortcodes": {}}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"updated_at": None, "shortcodes": {}}
    if not isinstance(payload, dict):
        return {"updated_at": None, "shortcodes": {}}
    shortcodes = payload.get("shortcodes")
    if not isinstance(shortcodes, dict):
        payload["shortcodes"] = {}
    return payload


def save_processed(output_dir: Path, processed: dict[str, Any]) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    processed["updated_at"] = utc_now_iso()
    path = output_dir / PROCESSED_FILENAME
    path.write_text(json.dumps(processed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def mark_processed(processed: dict[str, Any], record: ReelRecord) -> None:
    shortcodes = processed.setdefault("shortcodes", {})
    shortcodes[record.metadata.shortcode] = {
        "author": record.metadata.author,
        "url": record.metadata.url,
        "published_at": record.metadata.published_at,
        "transcribed_at": record.transcribed_at,
    }


def is_processed(processed: dict[str, Any], shortcode: str) -> bool:
    shortcodes = processed.get("shortcodes") or {}
    return shortcode in shortcodes


def yaml_escape(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value)
    if text == "":
        return '""'
    needs_quotes = any(ch in text for ch in ":#{}[],&*?|>!%@`'\"\n") or text.lower() in {
        "true",
        "false",
        "null",
        "yes",
        "no",
    }
    if needs_quotes:
        escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        return f'"{escaped}"'
    return text


def render_markdown(record: ReelRecord) -> str:
    meta = record.metadata
    frontmatter = {
        "shortcode": meta.shortcode,
        "url": meta.url,
        "author": meta.author,
        "published_at": meta.published_at,
        "views": meta.views,
        "likes": meta.likes,
        "comments": meta.comments,
        "duration": meta.duration,
        "provider": record.provider,
        "model": record.model,
        "language": record.language,
        "transcribed_at": record.transcribed_at,
        "transcript_is_short": is_short_transcript(record.transcript),
    }
    lines = ["---"]
    for key, value in frontmatter.items():
        lines.append(f"{key}: {yaml_escape(value)}")
    if record.frames:
        lines.append("frames:")
        for frame in record.frames:
            lines.append(f"  - {yaml_escape(frame)}")
    lines.append("---")
    lines.append("")
    heading_author = f"@{meta.author}" if meta.author else "Reel"
    lines.append(f"# {heading_author} — {meta.shortcode}")
    lines.append("")
    lines.append(f"- URL: {meta.url}")
    if meta.published_at:
        lines.append(f"- Publicado em: {meta.published_at}")
    metrics = []
    if meta.views is not None:
        metrics.append(f"{meta.views} views")
    if meta.likes is not None:
        metrics.append(f"{meta.likes} likes")
    if meta.comments is not None:
        metrics.append(f"{meta.comments} comentários")
    if meta.duration is not None:
        metrics.append(f"{meta.duration:.1f}s")
    if metrics:
        lines.append(f"- Métricas: {', '.join(metrics)}")
    lines.append("")
    lines.append("## Caption")
    lines.append("")
    lines.append(meta.caption.strip() if meta.caption else "_Sem caption._")
    lines.append("")
    lines.append("## Transcript")
    lines.append("")
    lines.append(record.transcript.strip() if record.transcript else "_Transcrição vazia._")
    lines.append("")
    if record.frames:
        lines.append("## Frames")
        lines.append("")
        lines.append(
            "Use estes frames com um modelo de visão para ler texto na tela quando o áudio for música ou a fala for curta."
        )
        lines.append("")
        for frame in record.frames:
            lines.append(f"- `{frame}`")
            lines.append(f"  ![{meta.shortcode} frame]({Path(frame).name})")
        lines.append("")
    return "\n".join(lines)


def render_json(record: ReelRecord) -> str:
    return json.dumps(record.to_dict(), ensure_ascii=False, indent=2) + "\n"


def write_record(output_dir: Path, record: ReelRecord, fmt: str) -> dict[str, str]:
    folder = reel_dir(output_dir, record.metadata.shortcode)
    folder.mkdir(parents=True, exist_ok=True)
    written: dict[str, str] = {}
    paths = record_paths(output_dir, record.metadata.shortcode, fmt)
    if "markdown" in paths:
        paths["markdown"].write_text(render_markdown(record), encoding="utf-8")
        written["markdown"] = str(paths["markdown"])
    if "json" in paths:
        paths["json"].write_text(render_json(record), encoding="utf-8")
        written["json"] = str(paths["json"])
    if record.frames:
        written["frames"] = str(folder / "frames")
    return written


def write_index(
    output_dir: Path,
    items: Iterable[RunItem],
    *,
    provider: str | None,
    fmt: str,
) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    payload_items = [item.to_dict() for item in items]
    payload = {
        "generated_at": utc_now_iso(),
        "provider": provider,
        "format": fmt,
        "count": len(payload_items),
        "ok": sum(1 for item in payload_items if item["status"] == "ok"),
        "skipped": sum(1 for item in payload_items if item["status"] == "skipped"),
        "error": sum(1 for item in payload_items if item["status"] == "error"),
        "items": payload_items,
    }
    path = output_dir / "index.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path
