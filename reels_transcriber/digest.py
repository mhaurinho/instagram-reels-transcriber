"""Build a consolidated content-ideas digest sorted by engagement."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

from .models import ReelRecord, is_short_transcript, today_stamp, utc_now_iso
from .output import render_analytics_markdown, render_comments_markdown


def sort_by_engagement(records: Iterable[ReelRecord]) -> list[ReelRecord]:
    return sorted(
        records,
        key=lambda record: record.metadata.engagement_score(),
        reverse=True,
    )


def summarize_batch(records: Iterable[ReelRecord]) -> dict[str, Any]:
    """Calcula resumo executivo do lote (hashtags, CTAs, sentimento, intenções, ritmo e maior controvérsia)."""
    items = list(records)
    hashtags: Counter[str] = Counter()
    ctas: Counter[str] = Counter()
    sentiment_dist: Counter[str] = Counter()
    intent_dist: Counter[str] = Counter()
    irony_total = 0
    cuts_vals: list[float] = []
    first_cut_vals: list[float] = []
    total_likes = 0
    total_comments = 0
    top_controversy: dict[str, Any] | None = None

    for rec in items:
        meta = rec.metadata
        if meta.likes is not None:
            total_likes += int(meta.likes)
        if meta.comments is not None:
            total_comments += int(meta.comments)
        an = rec.analytics or {}
        for tag in an.get("hashtags") or []:
            hashtags[str(tag).lower()] += 1
        for cta in an.get("cta_triggers") or []:
            ctas[str(cta).lower()] += 1
        sent_label = (an.get("sentiment") or {}).get("overall_label")
        if sent_label:
            sentiment_dist[str(sent_label)] += 1
        intents = an.get("comment_intents") or {}
        for key, count in (intents.get("intent_counts") or {}).items():
            intent_dist[str(key)] += int(count)
        irony_total += int(intents.get("irony_count") or 0)
        media = an.get("media") or {}
        if media.get("cuts_per_min") is not None:
            cuts_vals.append(float(media["cuts_per_min"]))
        if media.get("first_cut_sec") is not None:
            first_cut_vals.append(float(media["first_cut_sec"]))
        cs = ((an.get("stats") or {}).get("controversy") or {}).get("score")
        if cs is not None and (top_controversy is None or float(cs) > top_controversy["score"]):
            top_controversy = {
                "shortcode": meta.shortcode,
                "author": meta.author,
                "score": float(cs),
            }

    return {
        "reels_count": len(items),
        "total_likes": total_likes,
        "total_comments": total_comments,
        "top_hashtags": [{"term": k, "count": v} for k, v in hashtags.most_common(6)],
        "top_ctas": [{"term": k, "count": v} for k, v in ctas.most_common(6)],
        "sentiment_distribution": dict(sentiment_dist.most_common()),
        "intent_totals": dict(intent_dist.most_common()),
        "irony_total": irony_total,
        "avg_cuts_per_min": round(sum(cuts_vals) / len(cuts_vals), 1) if cuts_vals else None,
        "avg_first_cut_sec": round(sum(first_cut_vals) / len(first_cut_vals), 2) if first_cut_vals else None,
        "top_controversy": top_controversy,
    }


def render_digest_markdown(records: Iterable[ReelRecord], *, generated_at: str | None = None) -> str:
    ranked = sort_by_engagement(records)
    stamp = generated_at or utc_now_iso()
    summary = summarize_batch(ranked)
    lines = [
        f"# Digest de Reels — {stamp[:10]}",
        "",
        "Arquivo consolidado para um agente de IA extrair ganchos, ângulos, formatos e ideias de conteúdo.",
        "Os Reels abaixo estão ordenados por engajamento (views, depois likes, depois comentários).",
        "",
        f"- Gerado em: {stamp}",
        f"- Reels novos: {len(ranked)}",
        "",
        "## Resumo do lote",
        "",
    ]
    if ranked:
        lines.append(f"- Totais declarados: {summary['total_likes']} likes, {summary['total_comments']} comentários")
        if summary["top_hashtags"]:
            lines.append(
                "- Top hashtags: " + ", ".join(f"{h['term']} ({h['count']})" for h in summary["top_hashtags"])
            )
        if summary["top_ctas"]:
            lines.append("- Top CTAs: " + ", ".join(f"{c['term']} ({c['count']})" for c in summary["top_ctas"]))
        if summary["sentiment_distribution"]:
            lines.append(
                "- Sentimento por Reel: "
                + ", ".join(f"{k}={v}" for k, v in summary["sentiment_distribution"].items())
            )
        if summary["intent_totals"]:
            extra = f" | irônicos: {summary['irony_total']}" if summary["irony_total"] else ""
            lines.append(
                "- Intenções (LLM): "
                + ", ".join(f"{k}={v}" for k, v in summary["intent_totals"].items())
                + extra
            )
        pacing_bits = []
        if summary["avg_cuts_per_min"] is not None:
            pacing_bits.append(f"média {summary['avg_cuts_per_min']} cortes/min")
        if summary["avg_first_cut_sec"] is not None:
            pacing_bits.append(f"1º corte médio {summary['avg_first_cut_sec']}s")
        if pacing_bits:
            lines.append("- Ritmo médio: " + " | ".join(pacing_bits))
        if summary["top_controversy"]:
            tc = summary["top_controversy"]
            lines.append(
                f"- Maior controvérsia: `{tc['shortcode']}` (@{tc['author'] or 'n/d'}, {tc['score']}/100)"
            )
        lines.append("")
    lines.extend(
        [
            "## Como analisar",
            "",
            "Para cada Reel, observe:",
            "1. Gancho dos primeiros segundos (caption + início da transcrição ou texto na tela).",
            "2. Formato (talking head, texto + música, tutorial, lista, storytelling).",
            "3. Ângulo e promessa.",
            "4. CTA e métricas.",
            "5. Se `transcript_is_short` for verdadeiro, leia os frames listados.",
            "6. Use temas, CTAs, sentimento e perguntas da audiência para replicar o criativo.",
            "",
        ]
    )
    if not ranked:
        lines.append("_Nenhum Reel novo nesta execução._")
        lines.append("")
        return "\n".join(lines)

    for index, record in enumerate(ranked, start=1):
        meta = record.metadata
        author = f"@{meta.author}" if meta.author else "autor desconhecido"
        lines.append(f"## {index}. {author} — {meta.shortcode}")
        lines.append("")
        lines.append(f"- URL: {meta.url}")
        if meta.published_at:
            lines.append(f"- Publicado em: {meta.published_at}")
        lines.append(
            f"- Views: {meta.views if meta.views is not None else 'n/d (o yt-dlp não recebe views do Instagram)'}"
        )
        lines.append(f"- Likes: {meta.likes if meta.likes is not None else 'n/d'}")
        lines.append(f"- Comentários: {meta.comments if meta.comments is not None else 'n/d'}")
        if meta.duration is not None:
            lines.append(f"- Duração: {meta.duration:.1f}s")
        lines.append(f"- Transcrição curta: {'sim' if is_short_transcript(record.transcript) else 'não'}")
        lines.append("")
        lines.append("### Caption")
        lines.append("")
        lines.append(meta.caption.strip() if meta.caption else "_Sem caption._")
        lines.append("")
        lines.append("### Transcript")
        lines.append("")
        lines.append(record.transcript.strip() if record.transcript else "_Transcrição vazia._")
        lines.append("")
        if record.frames:
            lines.append("### Frames")
            lines.append("")
            for frame in record.frames:
                lines.append(f"- `{frame.replace(chr(92), '/')}`")
            lines.append("")
        lines.extend(render_analytics_markdown(record, heading="###"))
        lines.extend(render_comments_markdown(record, heading="###"))
    return "\n".join(lines)


def render_digest_json(records: Iterable[ReelRecord], *, generated_at: str | None = None) -> str:
    ranked = sort_by_engagement(records)
    payload = {
        "generated_at": generated_at or utc_now_iso(),
        "count": len(ranked),
        "sorted_by": ["views", "likes", "comments"],
        "purpose": "content-ideas",
        "summary": summarize_batch(ranked),
        "items": [record.to_dict() for record in ranked],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def write_digest(
    output_dir: Path,
    records: Iterable[ReelRecord],
    *,
    day: str | None = None,
) -> dict[str, str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = day or today_stamp()
    generated_at = utc_now_iso()
    md_path = output_dir / f"digest-{stamp}.md"
    json_path = output_dir / f"digest-{stamp}.json"
    record_list = list(records)
    md_path.write_text(
        render_digest_markdown(record_list, generated_at=generated_at),
        encoding="utf-8",
    )
    json_path.write_text(
        render_digest_json(record_list, generated_at=generated_at),
        encoding="utf-8",
    )
    return {"markdown": str(md_path), "json": str(json_path)}
