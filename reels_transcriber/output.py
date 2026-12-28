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
    looks_scalar = bool(
        text.lower() in {"true", "false", "null", "yes", "no", "on", "off"}
        or text.strip() != text
        or text[0] in "-~."
        or text.replace("_", "").isdigit()
    )
    needs_quotes = looks_scalar or any(ch in text for ch in ":#{}[],&*?|>!%@`'\"\n")
    if needs_quotes:
        escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        return f'"{escaped}"'
    return text


def _portable_frame_href(frame: str, record_folder: Path | None = None) -> str:
    raw = Path(frame)
    if record_folder is not None:
        try:
            return raw.resolve().relative_to(record_folder.resolve()).as_posix()
        except (ValueError, OSError):
            pass
    parts = frame.replace("\\", "/").split("/")
    if "frames" in parts:
        idx = parts.index("frames")
        return "/".join(parts[idx:])
    return f"frames/{raw.name}"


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
    else:
        metrics.append("views n/d")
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
            portable = frame.replace("\\", "/")
            href = _portable_frame_href(frame)
            lines.append(f"- `{portable}`")
            lines.append(f"  ![{meta.shortcode} frame]({href})")
        lines.append("")
    lines.extend(render_analytics_markdown(record, heading="##"))
    lines.extend(render_comments_markdown(record, heading="##"))
    return "\n".join(lines)


def render_analytics_markdown(record: ReelRecord, *, heading: str = "##") -> list[str]:
    analytics = record.analytics or {}
    if not analytics:
        return []
    sentiment = analytics.get("sentiment") or {}
    lines = [f"{heading} Análise de texto e sentimento", ""]
    keywords = _join_terms(analytics.get("keywords"))
    bigrams = _join_terms(analytics.get("bigrams"))
    hashtags = ", ".join(analytics.get("hashtags") or []) or "n/d"
    ctas = ", ".join(analytics.get("cta_triggers") or []) or "n/d"
    lines.append(f"- Palavras-chave: {keywords}")
    lines.append(f"- Bigramas: {bigrams}")
    lines.append(f"- Hashtags: {hashtags}")
    mentions = analytics.get("mentions") or []
    if mentions:
        lines.append("- Menções: " + ", ".join(f"@{m}" for m in mentions[:10]))
    lines.append(f"- CTAs: {ctas}")
    comment_ctas = analytics.get("comment_cta_mentions") or []
    if comment_ctas:
        lines.append(f"- CTAs citados nos comentários: {', '.join(comment_ctas)}")
    if sentiment:
        source = (
            f"comentários, n={sentiment.get('sample_size', 0)}"
            if analytics.get("comment_sentiment")
            else "caption+transcript"
        )
        lines.append(
            "- Sentimento: "
            f"{sentiment.get('overall_label', 'neutral')} "
            f"({source}; score {sentiment.get('average_score', 0)}; "
            f"+{((sentiment.get('positive') or {}).get('percent', 0))}% / "
            f"~{((sentiment.get('neutral') or {}).get('percent', 0))}% / "
            f"-{((sentiment.get('negative') or {}).get('percent', 0))}%)"
        )
    media = analytics.get("media") or {}
    stats = analytics.get("stats") or {}
    pacing_bits = []
    if media.get("scene_cuts") is not None:
        cuts_min = f"{media['cuts_per_min']} cortes/min" if media.get("cuts_per_min") is not None else "n/d"
        first_cut = f"1º corte {media['first_cut_sec']}s" if media.get("first_cut_sec") is not None else "sem corte detectado"
        pacing_bits.append(f"{media['scene_cuts']} cortes ({cuts_min}, {first_cut}, {media.get('pacing_label', 'n/d')})")
    if stats.get("wpm") is not None:
        pacing_bits.append(f"{stats['wpm']} WPM")
    if media.get("leading_silence_sec") is not None:
        pacing_bits.append(f"silêncio inicial {media['leading_silence_sec']}s")
    if pacing_bits:
        lines.append("- Ritmo medido: " + " | ".join(pacing_bits))
    spoken_hook = stats.get("spoken_at_first_cut") or analytics.get("spoken_at_first_cut")
    if isinstance(spoken_hook, dict) and spoken_hook.get("text"):
        lines.append(f"- Gancho falado até {spoken_hook['cutoff_sec']}s ({spoken_hook['anchor']}): \"{spoken_hook['text']}\"")
    controversy = stats.get("controversy") or {}
    if controversy:
        risk_bits = []
        if controversy.get("comment_to_like_ratio") is not None:
            risk_bits.append(f"comments/likes {controversy['comment_to_like_ratio'] * 100:.2f}%")
        if controversy.get("score") is not None:
            risk_bits.append(f"controvérsia {controversy['score']}/100 ({controversy.get('level')})")
        pos_w = stats.get("positive_wilson_95") or {}
        if pos_w.get("n"):
            risk_bits.append(f"IC95+ [{pos_w['lower'] * 100:.1f}%–{pos_w['upper'] * 100:.1f}%]")
        dups = stats.get("duplicate_comments_filtered") or 0
        if dups:
            risk_bits.append(f"duplicados filtrados: {dups}")
        ent = stats.get("sentiment_entropy") or {}
        if ent.get("label") and ent.get("label") != "empty":
            risk_bits.append(f"entropia {ent['bits']:.2f} ({ent['label']})")
        uniq = stats.get("unique_commenters") or {}
        if uniq.get("total"):
            risk_bits.append(f"autores únicos {uniq['unique_authors']}/{uniq['total']} ({uniq['ratio'] * 100:.0f}%)")
        if risk_bits:
            lines.append("- Estatística/risco: " + " | ".join(risk_bits))
    intents = analytics.get("comment_intents") or {}
    if intents.get("intent_percents"):
        parts = [f"{k} {v}%" for k, v in intents["intent_percents"].items()]
        irony = intents.get("irony_count") or 0
        extra = f" | irônicos: {irony}" if irony else ""
        lines.append("- Intenções (LLM): " + ", ".join(parts) + extra)
    if analytics.get("intent_error"):
        lines.append(f"- Aviso intenções: {analytics['intent_error']}")
    questions = analytics.get("audience_questions") or []
    if questions:
        lines.append("- Perguntas da audiência:")
        for question in questions[:5]:
            likes = question.get("likes")
            suffix = f" ({likes} likes)" if likes is not None else ""
            lines.append(f"  - {question.get('text')}{suffix}")
    llm = analytics.get("llm") or {}
    if llm:
        if llm.get("hook_analysis"):
            lines.append(f"- Gancho (LLM): {llm['hook_analysis']}")
        if llm.get("visual_hook"):
            lines.append(f"- Gancho visual: {llm['visual_hook']}")
        if llm.get("on_screen_text"):
            on_screen = llm["on_screen_text"]
            if isinstance(on_screen, list):
                on_screen = "; ".join(str(item) for item in on_screen if str(item).strip())
            if on_screen:
                lines.append(f"- Texto na tela: {on_screen}")
        if llm.get("pacing_notes"):
            lines.append(f"- Ritmo: {llm['pacing_notes']}")
        if llm.get("audience_sentiment_summary"):
            lines.append(f"- Sentimento (LLM): {llm['audience_sentiment_summary']}")
        objections = llm.get("top_objections") or []
        if objections:
            lines.append("- Objeções: " + "; ".join(objections))
        angles = llm.get("creative_angles") or []
        if angles:
            lines.append("- Ângulos: " + "; ".join(angles))
    if analytics.get("llm_error"):
        lines.append(f"- Aviso LLM: {analytics['llm_error']}")
    lines.append("")
    return lines


def render_comments_markdown(record: ReelRecord, *, heading: str = "##") -> list[str]:
    if not record.comments and not record.comments_error:
        return []
    lines = [f"{heading} Comentários em destaque", ""]
    if record.comments_error:
        lines.append(f"_Não foi possível coletar comentários: {record.comments_error}_")
        lines.append("")
    ranked = sorted(record.comments, key=lambda item: item.likes or 0, reverse=True)
    for comment in ranked[:8]:
        author = f"@{comment.author}" if comment.author else "anônimo"
        likes = f"{comment.likes} likes" if comment.likes is not None else "likes n/d"
        date = f", {comment.published_at}" if comment.published_at else ""
        lines.append(f"- {author} ({likes}{date}): {comment.text}")
    if ranked:
        lines.append("")
    return lines


def _join_terms(items: Any) -> str:
    if not items:
        return "n/d"
    labels = []
    for item in items[:8]:
        if isinstance(item, dict):
            labels.append(str(item.get("term") or ""))
        else:
            labels.append(str(item))
    cleaned = [label for label in labels if label]
    return ", ".join(cleaned) if cleaned else "n/d"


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
    run_metrics: dict[str, Any] | None = None,
) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    payload_items = [item.to_dict() for item in items]
    payload: dict[str, Any] = {
        "generated_at": utc_now_iso(),
        "provider": provider,
        "format": fmt,
        "count": len(payload_items),
        "ok": sum(1 for item in payload_items if item["status"] == "ok"),
        "skipped": sum(1 for item in payload_items if item["status"] == "skipped"),
        "error": sum(1 for item in payload_items if item["status"] == "error"),
        "items": payload_items,
    }
    if run_metrics is not None:
        payload["run_metrics"] = run_metrics
    path = output_dir / "index.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path
