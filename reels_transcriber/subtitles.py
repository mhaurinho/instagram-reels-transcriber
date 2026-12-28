"""SRT/VTT subtitle rendering and hook-alignment helpers from transcript segments."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .models import TranscriptSegment


def _split_time(seconds: float) -> tuple[int, int, int, int]:
    total_ms = max(0, int(round(float(seconds) * 1000)))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return hours, minutes, secs, ms


def format_srt_timestamp(seconds: float) -> str:
    h, m, s, ms = _split_time(seconds)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def format_vtt_timestamp(seconds: float) -> str:
    h, m, s, ms = _split_time(seconds)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def render_srt(segments: list[TranscriptSegment]) -> str:
    blocks: list[str] = []
    idx = 1
    for seg in segments:
        text = " ".join(seg.text.split())
        if not text:
            continue
        start = format_srt_timestamp(seg.start)
        end = format_srt_timestamp(max(seg.end, seg.start))
        blocks.append(f"{idx}\n{start} --> {end}\n{text}")
        idx += 1
    return ("\n\n".join(blocks) + "\n") if blocks else ""


def render_vtt(segments: list[TranscriptSegment]) -> str:
    lines = ["WEBVTT", ""]
    for seg in segments:
        text = " ".join(seg.text.split())
        if not text:
            continue
        start = format_vtt_timestamp(seg.start)
        end = format_vtt_timestamp(max(seg.end, seg.start))
        lines.append(f"{start} --> {end}")
        lines.append(text)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def write_subtitles(
    folder: Path,
    shortcode: str,
    segments: list[TranscriptSegment],
) -> dict[str, str]:
    srt_content = render_srt(segments)
    if not srt_content:
        return {}
    folder.mkdir(parents=True, exist_ok=True)
    srt_path = folder / f"{shortcode}.srt"
    vtt_path = folder / f"{shortcode}.vtt"
    srt_path.write_text(srt_content, encoding="utf-8")
    vtt_path.write_text(render_vtt(segments), encoding="utf-8")
    return {"srt": str(srt_path), "vtt": str(vtt_path)}


def spoken_hook_at_cut(
    segments: list[TranscriptSegment],
    first_cut_sec: float | None,
    *,
    fallback_window_sec: float = 3.0,
) -> dict[str, Any] | None:
    """Extrai o que foi falado até o 1º corte visual (ou janela inicial de 3s)."""
    valid = [s for s in segments if s.text.strip()]
    if not valid:
        return None
    cutoff = float(first_cut_sec) if first_cut_sec is not None and first_cut_sec > 0 else fallback_window_sec
    label = "first_cut" if first_cut_sec is not None and first_cut_sec > 0 else "opening_window"
    matched = [s.text.strip() for s in valid if s.start < cutoff]
    if not matched:
        return None
    return {
        "anchor": label,
        "cutoff_sec": round(cutoff, 2),
        "text": " ".join(matched).strip(),
    }
