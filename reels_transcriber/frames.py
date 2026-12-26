"""Extract representative video frames with ffmpeg for vision-capable LLMs."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


class FrameExtractionError(RuntimeError):
    """Raised when ffmpeg cannot extract frames."""


def frame_timestamps(duration: float | None, max_frames: int) -> list[float]:
    if max_frames <= 0:
        return []
    if duration is None or duration <= 0:
        return [0.0]

    count = int(max_frames)
    # Reels curtos rendem frames quase idênticos se amostrarmos demais.
    if duration < 4.0:
        count = min(count, 1)
    elif duration < 8.0:
        count = min(count, 2)
    elif duration < 15.0:
        count = min(count, 3)

    if count == 1:
        return [round(duration * 0.5, 3)]
    # Sample interior points so we avoid black first/last frames when possible.
    stamps = [duration * (index + 1) / (count + 1) for index in range(count)]
    return [round(max(0.0, min(duration, stamp)), 3) for stamp in stamps]


def probe_duration(media_path: str | Path) -> float | None:
    """Lê a duração do arquivo com ffprobe (o Instagram nem sempre informa)."""
    if shutil.which("ffprobe") is None:
        return None
    completed = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(media_path)],
        check=False, capture_output=True, text=True,
    )
    try:
        value = float((completed.stdout or "").strip())
    except ValueError:
        return None
    return value if value > 0 else None


def extract_frames(
    media_path: str | Path,
    destination_dir: str | Path,
    *,
    duration: float | None = None,
    max_frames: int = 4,
) -> list[Path]:
    source = Path(media_path)
    dest = Path(destination_dir)
    if not source.is_file():
        raise FrameExtractionError(f"Mídia não encontrada para extrair frames: {source}")
    if shutil.which("ffmpeg") is None:
        raise FrameExtractionError("ffmpeg não encontrado. Instale com: sudo apt-get install -y ffmpeg")

    if duration is None or duration <= 0:
        duration = probe_duration(source)
    dest.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for index, stamp in enumerate(frame_timestamps(duration, max_frames), start=1):
        frame_path = dest / f"frame_{index:02d}.jpg"
        command = [
            "ffmpeg",
            "-nostdin",
            "-y",
            "-ss",
            f"{stamp:.3f}",
            "-i",
            str(source),
            "-frames:v",
            "1",
            "-q:v",
            "3",
            str(frame_path),
        ]
        completed = subprocess.run(command, check=False, capture_output=True, text=True)
        if completed.returncode != 0 or not frame_path.is_file():
            detail = (completed.stderr or completed.stdout or "").strip().splitlines()
            tail = detail[-1] if detail else "erro desconhecido"
            raise FrameExtractionError(f"ffmpeg falhou ao extrair frame em {stamp:.3f}s: {tail}")
        written.append(frame_path)
    return written
