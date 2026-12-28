"""Multi-provider transcription: Groq, OpenAI, and local faster-whisper."""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Callable

from .http import HttpError, post_multipart, read_file_bytes
from .models import TranscriptResult, TranscriptSegment

OPENAI_TRANSCRIBE_URL = "https://api.openai.com/v1/audio/transcriptions"
GROQ_TRANSCRIBE_URL = "https://api.groq.com/openai/v1/audio/transcriptions"

DEFAULT_OPENAI_MODEL = "gpt-transcribe"
DEFAULT_GROQ_MODEL = "whisper-large-v3"
DEFAULT_LOCAL_MODEL = "base"

PROVIDER_CHOICES = ("auto", "openai", "groq", "local")
_LOCAL_MODEL_CACHE: dict[tuple[int, str, str, str], object] = {}
_LOCAL_MODEL_LOCK = threading.Lock()


class TranscriptionError(RuntimeError):
    """Raised when no provider is configured or a transcription call fails."""


def faster_whisper_available() -> bool:
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        return False
    return True


def resolve_provider(requested: str = "auto") -> str:
    requested = (requested or "auto").lower()
    if requested not in PROVIDER_CHOICES:
        raise TranscriptionError(
            f"Provedor inválido: {requested}. Use auto, openai, groq ou local."
        )
    if requested != "auto":
        _ensure_provider_ready(requested)
        return requested

    if os.environ.get("GROQ_API_KEY"):
        return "groq"
    if os.environ.get("OPENAI_API_KEY"):
        return "openai"
    if faster_whisper_available():
        return "local"

    raise TranscriptionError(setup_help_message())


def default_model_for(provider: str, override: str | None = None) -> str:
    if override:
        return override
    if provider == "openai":
        return os.environ.get("OPENAI_WHISPER_MODEL") or DEFAULT_OPENAI_MODEL
    if provider == "groq":
        return os.environ.get("GROQ_WHISPER_MODEL") or DEFAULT_GROQ_MODEL
    if provider == "local":
        return os.environ.get("LOCAL_WHISPER_MODEL") or DEFAULT_LOCAL_MODEL
    raise TranscriptionError(f"Provedor desconhecido: {provider}")


def setup_help_message() -> str:
    return (
        "Nenhum provedor de transcrição está configurado.\n"
        "Escolha uma opção:\n"
        "  1) Groq (rápido, free-tier): export GROQ_API_KEY=...\n"
        "  2) OpenAI: export OPENAI_API_KEY=...\n"
        "  3) Local (sem chave): pip install faster-whisper\n"
        "Depois rode: python3 reels.py --doctor"
    )


def transcribe_audio(
    audio_path: str | Path,
    *,
    provider: str,
    model: str | None = None,
    language: str | None = None,
    timestamps: bool = False,
) -> TranscriptResult:
    resolved = resolve_provider(provider)
    chosen_model = default_model_for(resolved, model)
    path = Path(audio_path)
    if not path.is_file():
        raise TranscriptionError(f"Arquivo de áudio não encontrado: {path}")

    handlers: dict[str, Callable[..., TranscriptResult]] = {
        "openai": transcribe_openai,
        "groq": transcribe_groq,
        "local": transcribe_local,
    }
    return handlers[resolved](path, model=chosen_model, language=language, timestamps=timestamps)


def transcribe_openai(
    audio_path: Path,
    *,
    model: str,
    language: str | None = None,
    timestamps: bool = False,
) -> TranscriptResult:
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise TranscriptionError("OPENAI_API_KEY não está definida.")
    return _transcribe_openai_compatible(
        audio_path,
        url=OPENAI_TRANSCRIBE_URL,
        api_key=api_key,
        model=model,
        language=language,
        provider="openai",
        timestamps=timestamps,
    )


def transcribe_groq(
    audio_path: Path,
    *,
    model: str,
    language: str | None = None,
    timestamps: bool = False,
) -> TranscriptResult:
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        raise TranscriptionError("GROQ_API_KEY não está definida.")
    return _transcribe_openai_compatible(
        audio_path,
        url=GROQ_TRANSCRIBE_URL,
        api_key=api_key,
        model=model,
        language=language,
        provider="groq",
        timestamps=timestamps,
    )


def transcribe_local(
    audio_path: Path,
    *,
    model: str,
    language: str | None = None,
    timestamps: bool = False,
) -> TranscriptResult:
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise TranscriptionError(
            "faster-whisper não está instalado. Rode: pip install faster-whisper"
        ) from exc

    device = "cpu"
    compute_type = "int8"
    cache_key = (id(WhisperModel), model, device, compute_type)
    kwargs: dict[str, object] = {
        # Reduz alucinações clássicas ("Thanks for watching!") em Reels só com música.
        "vad_filter": True,
        "condition_on_previous_text": False,
    }
    if language:
        kwargs["language"] = language
    # Protege cache e inferência CTranslate2 quando --workers > 1.
    parsed_segments: list[TranscriptSegment] = []
    with _LOCAL_MODEL_LOCK:
        whisper = _LOCAL_MODEL_CACHE.get(cache_key)
        if whisper is None:
            whisper = WhisperModel(model, device=device, compute_type=compute_type)
            _LOCAL_MODEL_CACHE[cache_key] = whisper
        segments, info = whisper.transcribe(str(audio_path), **kwargs)
        texts: list[str] = []
        for segment in segments:
            seg_text = (segment.text or "").strip()
            if not seg_text:
                continue
            texts.append(seg_text)
            start = getattr(segment, "start", None)
            end = getattr(segment, "end", None)
            if start is not None and end is not None:
                parsed_segments.append(TranscriptSegment(start=float(start), end=float(end), text=seg_text))
        text = " ".join(texts).strip()
    detected = getattr(info, "language", None) or language
    return TranscriptResult(
        text=text,
        provider="local",
        model=model,
        language=detected,
        segments=parsed_segments,
    )


def _openai_uses_languages_field(model: str) -> bool:
    """gpt-transcribe espera `languages[]`; modelos legados ainda usam `language`."""
    normalized = (model or "").strip().lower()
    return normalized == "gpt-transcribe" or normalized.startswith("gpt-transcribe-")


def _detected_language(payload: dict, fallback: str | None) -> str | None:
    language = payload.get("language") or fallback
    if language:
        return str(language)
    languages = payload.get("languages") or []
    if not languages:
        return None
    first = languages[0]
    if isinstance(first, dict):
        code = first.get("code")
        return str(code) if code else None
    return str(first) if first else None


def _supports_verbose_json(provider: str, model: str) -> bool:
    """Groq e whisper-1 suportam verbose_json com segmentos; gpt-transcribe não suporta."""
    normalized = (model or "").strip().lower()
    if provider == "groq":
        return True
    return provider == "openai" and normalized == "whisper-1"


def _parse_segments(payload: dict) -> list[TranscriptSegment]:
    raw = payload.get("segments") or []
    result: list[TranscriptSegment] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        try:
            start = float(item.get("start", 0.0))
            end = float(item.get("end", start))
        except (TypeError, ValueError):
            continue
        result.append(TranscriptSegment(start=start, end=end, text=text))
    return result


def _transcribe_openai_compatible(
    audio_path: Path,
    *,
    url: str,
    api_key: str,
    model: str,
    language: str | None,
    provider: str,
    timestamps: bool = False,
) -> TranscriptResult:
    response_format = "verbose_json" if (timestamps and _supports_verbose_json(provider, model)) else "json"
    fields: dict[str, str | list[str]] = {"model": model, "response_format": response_format}
    if language:
        if provider == "openai" and _openai_uses_languages_field(model):
            fields["languages[]"] = [language]
        else:
            fields["language"] = language
    mime = "audio/mpeg" if audio_path.suffix.lower() == ".mp3" else "application/octet-stream"
    try:
        payload = post_multipart(
            url,
            headers={"Authorization": f"Bearer {api_key}"},
            fields=fields,
            files={"file": (audio_path.name, read_file_bytes(audio_path), mime)},
        )
    except HttpError as exc:
        raise TranscriptionError(str(exc)) from exc

    text = str(payload.get("text") or "").strip()
    detected = _detected_language(payload, language)
    segments = _parse_segments(payload)
    return TranscriptResult(
        text=text,
        provider=provider,
        model=model,
        language=detected,
        segments=segments,
    )


def _ensure_provider_ready(provider: str) -> None:
    if provider == "openai" and not os.environ.get("OPENAI_API_KEY"):
        raise TranscriptionError("OPENAI_API_KEY não está definida.")
    if provider == "groq" and not os.environ.get("GROQ_API_KEY"):
        raise TranscriptionError("GROQ_API_KEY não está definida.")
    if provider == "local" and not faster_whisper_available():
        raise TranscriptionError(
            "faster-whisper não está instalado. Rode: pip install faster-whisper"
        )
