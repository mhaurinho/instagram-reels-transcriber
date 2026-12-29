"""Extract representative video frames and measure real pacing metrics with ffmpeg."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

PTS_TIME_RE = re.compile(r"pts_time:([0-9]+(?:\.[0-9]+)?)")
SILENCE_START_RE = re.compile(r"silence_start:\s*([0-9]+(?:\.[0-9]+)?)")
SILENCE_END_RE = re.compile(r"silence_end:\s*([0-9]+(?:\.[0-9]+)?)")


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


def scene_frame_timestamps(
    duration: float | None,
    max_frames: int,
    cut_timestamps: list[float] | None,
) -> list[float]:
    """Ancora o 1º frame no gancho (0.5s) e prioriza momentos reais de troca de cena."""
    if max_frames <= 0:
        return []
    if duration is None or duration <= 0:
        return [0.0]
    cuts = sorted(ts for ts in (cut_timestamps or []) if 0.2 <= ts < max(0.2, duration - 0.2))
    if not cuts:
        return frame_timestamps(duration, max_frames)

    hook_ts = round(min(0.5, duration * 0.2), 3)
    candidates: list[float] = [hook_ts]
    min_gap = max(1.0, duration / (max_frames * 2.0))
    for cut in cuts:
        # 0.25s depois do corte evita frame de transição/blur.
        target = round(min(duration - 0.1, cut + 0.25), 3)
        if target - candidates[-1] >= min_gap:
            candidates.append(target)
        if len(candidates) >= max_frames:
            break

    if len(candidates) < max_frames:
        for fallback in frame_timestamps(duration, max_frames):
            if all(abs(fallback - existing) >= min_gap * 0.6 for existing in candidates):
                candidates.append(fallback)
            if len(candidates) >= max_frames:
                break
    return sorted(candidates[:max_frames])


def probe_duration(media_path: str | Path) -> float | None:
    """Lê a duração do arquivo com ffprobe (o Instagram nem sempre informa)."""
    if shutil.which("ffprobe") is None:
        return None
    try:
        completed = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(media_path)],
            check=False, capture_output=True, text=True, timeout=30,
        )
    except subprocess.TimeoutExpired:
        return None
    try:
        value = float((completed.stdout or "").strip())
    except ValueError:
        return None
    return value if value > 0 else None


def detect_scene_cuts(
    media_path: str | Path,
    *,
    threshold: float = 0.3,
    duration: float | None = None,
) -> dict[str, Any] | None:
    """Detecta cortes de cena reais usando ffmpeg (`select='gt(scene,...)'`)."""
    source = Path(media_path)
    if not source.is_file() or shutil.which("ffmpeg") is None:
        return None
    if duration is None or duration <= 0:
        duration = probe_duration(source)
    command = [
        "ffmpeg",
        "-nostdin",
        "-i",
        str(source),
        "-vf",
        f"select='gt(scene,{threshold})',showinfo",
        "-an",
        "-f",
        "null",
        "-",
    ]
    try:
        completed = subprocess.run(command, check=False, capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        return None
    if completed.returncode != 0:
        return None
    raw_stamps = [round(float(match), 2) for match in PTS_TIME_RE.findall(completed.stderr or "")]
    cuts_count = len(raw_stamps)
    cuts_per_min = round(cuts_count / (duration / 60.0), 1) if duration and duration > 0 else None
    first_cut = raw_stamps[0] if raw_stamps else None
    if cuts_per_min is None:
        pacing = "unknown"
    elif cuts_per_min >= 20.0:
        pacing = "fast"
    elif cuts_per_min >= 8.0:
        pacing = "moderate"
    else:
        pacing = "calm"
    return {
        "scene_cuts": cuts_count,
        "cut_timestamps": raw_stamps[:50],
        "cuts_per_min": cuts_per_min,
        "first_cut_sec": first_cut,
        "pacing_label": pacing,
        "threshold": threshold,
    }


def detect_leading_silence(
    media_path: str | Path,
    *,
    noise_db: str = "-30dB",
    min_duration: float = 0.3,
    duration: float | None = None,
) -> float | None:
    """Mede silêncio inicial em segundos via ffmpeg `silencedetect`."""
    source = Path(media_path)
    if not source.is_file() or shutil.which("ffmpeg") is None:
        return None
    command = [
        "ffmpeg",
        "-nostdin",
        "-i",
        str(source),
        "-af",
        f"silencedetect=noise={noise_db}:d={min_duration}",
        "-vn",
        "-f",
        "null",
        "-",
    ]
    try:
        completed = subprocess.run(command, check=False, capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        return None
    if completed.returncode != 0:
        return None
    stderr = completed.stderr or ""
    start_match = SILENCE_START_RE.search(stderr)
    if not start_match or float(start_match.group(1)) > 0.1:
        return 0.0
    end_match = SILENCE_END_RE.search(stderr, start_match.end())
    if not end_match:
        if duration is not None and duration > 0:
            return round(float(duration), 2)
        return None
    return round(max(0.0, float(end_match.group(1)) - float(start_match.group(1))), 2)


def analyze_media_pacing(
    media_path: str | Path,
    *,
    duration: float | None = None,
    scene_threshold: float = 0.3,
) -> dict[str, Any]:
    """Coleta métricas objetivas de edição/ritmo (cortes + silêncio inicial) via ffmpeg."""
    metrics: dict[str, Any] = {}
    scenes = detect_scene_cuts(media_path, threshold=scene_threshold, duration=duration)
    if scenes is not None:
        metrics.update(scenes)
    leading_silence = detect_leading_silence(media_path, duration=duration)
    if leading_silence is not None:
        metrics["leading_silence_sec"] = leading_silence
    return metrics


def extract_frames(
    media_path: str | Path,
    destination_dir: str | Path,
    *,
    duration: float | None = None,
    max_frames: int = 4,
    smart_scenes: bool = False,
    cut_timestamps: list[float] | None = None,
) -> list[Path]:
    source = Path(media_path)
    dest = Path(destination_dir)
    if not source.is_file():
        raise FrameExtractionError(f"Mídia não encontrada para extrair frames: {source}")
    if shutil.which("ffmpeg") is None:
        raise FrameExtractionError("ffmpeg não encontrado. Instale com: sudo apt-get install -y ffmpeg")

    if duration is None or duration <= 0:
        duration = probe_duration(source)
    if smart_scenes:
        if cut_timestamps is None:
            detected = detect_scene_cuts(source, duration=duration)
            cut_timestamps = detected.get("cut_timestamps") if detected else []
        stamps = scene_frame_timestamps(duration, max_frames, cut_timestamps)
    else:
        stamps = frame_timestamps(duration, max_frames)

    dest.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for index, stamp in enumerate(stamps, start=1):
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
        try:
            completed = subprocess.run(command, check=False, capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired as exc:
            raise FrameExtractionError(f"ffmpeg excedeu o tempo limite (60s) ao extrair frame em {stamp:.3f}s.") from exc
        if completed.returncode != 0 or not frame_path.is_file():
            detail = (completed.stderr or completed.stdout or "").strip().splitlines()
            tail = detail[-1] if detail else "erro desconhecido"
            raise FrameExtractionError(f"ffmpeg falhou ao extrair frame em {stamp:.3f}s: {tail}")
        written.append(frame_path)
    return written
