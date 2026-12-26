"""Build a consolidated content-ideas digest sorted by engagement."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable

from .models import ReelRecord, is_short_transcript, today_stamp, utc_now_iso
from .output import render_analytics_markdown, render_comments_markdown


def sort_by_engagement(records: Iterable[ReelRecord]) -> list[ReelRecord]:
    return sorted(
        records,
        key=lambda record: record.metadata.engagement_score(),
        reverse=True,
    )


def render_digest_markdown(records: Iterable[ReelRecord], *, generated_at: str | None = None) -> str:
    ranked = sort_by_engagement(records)
    stamp = generated_at or utc_now_iso()
    lines = [
        f"# Digest de Reels — {stamp[:10]}",
        "",
        "Arquivo consolidado para um agente de IA extrair ganchos, ângulos, formatos e ideias de conteúdo.",
        "Os Reels abaixo estão ordenados por engajamento (views, depois likes, depois comentários).",
        "",
        f"- Gerado em: {stamp}",
        f"- Reels novos: {len(ranked)}",
        "",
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
