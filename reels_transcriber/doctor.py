"""Environment checks for yt-dlp, ffmpeg, instaloader, and transcription providers."""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass

from .analytics import DEFAULT_GROQ_CHAT_MODEL, DEFAULT_OPENAI_CHAT_MODEL
from .cookies import CookieError, resolve_cookies_path
from .download import ffmpeg_available, yt_dlp_available
from .profile import instaloader_available
from .transcribe import (
    DEFAULT_GROQ_MODEL,
    DEFAULT_LOCAL_MODEL,
    DEFAULT_OPENAI_MODEL,
    faster_whisper_available,
)


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str
    install: str | None = None
    optional: bool = False


def run_doctor() -> tuple[int, str]:
    checks = collect_checks()
    lines = ["Reels Transcriber — diagnóstico", ""]
    missing_required = False
    provider_ready = False

    for check in checks:
        if check.ok:
            mark = "ok"
        elif check.optional:
            mark = "opcional"
        else:
            mark = "faltando"
            missing_required = True
        lines.append(f"[{mark}] {check.name}: {check.detail}")
        if not check.ok and check.install:
            lines.append(f"         {check.install}")
        if check.name.startswith("Provedor") and check.ok:
            provider_ready = True

    lines.append("")
    if not provider_ready:
        missing_required = True
        lines.append(
            "Nenhum provedor de transcrição pronto. Configure GROQ_API_KEY, OPENAI_API_KEY ou instale faster-whisper."
        )
    elif missing_required:
        lines.append("Há dependências obrigatórias faltando. Instale os itens acima e rode --doctor de novo.")
    else:
        lines.append("Tudo pronto para transcrever Reels.")

    return (1 if missing_required else 0), "\n".join(lines) + "\n"


def collect_checks() -> list[CheckResult]:
    python_ok = sys.version_info >= (3, 10)
    groq = bool(os.environ.get("GROQ_API_KEY"))
    openai = bool(os.environ.get("OPENAI_API_KEY"))
    local = faster_whisper_available()
    ffprobe_path = shutil.which("ffprobe")
    cookies_detail = "não detectado (opcional para Reels avulsos)"
    cookies_ok = False
    try:
        resolved_cookies = resolve_cookies_path(None)
        if resolved_cookies is not None:
            cookies_ok = True
            cookies_detail = f"detectado: {resolved_cookies.name} (valores ocultos)"
    except CookieError:
        cookies_detail = "IG_COOKIES_FILE configurado, mas arquivo não encontrado"

    openai_w = os.environ.get("OPENAI_WHISPER_MODEL") or DEFAULT_OPENAI_MODEL
    openai_c = os.environ.get("OPENAI_CHAT_MODEL") or DEFAULT_OPENAI_CHAT_MODEL
    groq_w = os.environ.get("GROQ_WHISPER_MODEL") or DEFAULT_GROQ_MODEL
    groq_c = os.environ.get("GROQ_CHAT_MODEL") or DEFAULT_GROQ_CHAT_MODEL
    local_m = os.environ.get("LOCAL_WHISPER_MODEL") or DEFAULT_LOCAL_MODEL

    return [
        CheckResult(
            name="Python",
            ok=python_ok,
            detail=sys.version.split()[0],
            install="Use Python 3.10 ou superior.",
        ),
        CheckResult(
            name="ffmpeg",
            ok=ffmpeg_available(),
            detail=shutil.which("ffmpeg") or "não encontrado",
            install="sudo apt-get update && sudo apt-get install -y ffmpeg",
        ),
        CheckResult(
            name="ffprobe",
            ok=ffprobe_path is not None,
            detail=ffprobe_path or "não encontrado (recomendado para duração exata)",
            install="sudo apt-get update && sudo apt-get install -y ffmpeg",
            optional=True,
        ),
        CheckResult(
            name="yt-dlp",
            ok=yt_dlp_available(),
            detail=shutil.which("yt-dlp") or ("módulo Python disponível" if yt_dlp_available() else "não encontrado"),
            install="pip install -U yt-dlp",
        ),
        CheckResult(
            name="instaloader",
            ok=instaloader_available(),
            detail="disponível" if instaloader_available() else "não encontrado (necessário para monitorar perfis)",
            install="pip install instaloader",
            optional=True,
        ),
        CheckResult(
            name="Cookies",
            ok=cookies_ok,
            detail=cookies_detail,
            optional=True,
        ),
        CheckResult(
            name="Provedor Groq",
            ok=groq,
            detail=(
                f"GROQ_API_KEY definida (whisper={groq_w}, chat={groq_c})"
                if groq
                else "GROQ_API_KEY ausente"
            ),
            install="export GROQ_API_KEY=sua_chave",
            optional=True,
        ),
        CheckResult(
            name="Provedor OpenAI",
            ok=openai,
            detail=(
                f"OPENAI_API_KEY definida (whisper={openai_w}, chat={openai_c})"
                if openai
                else "OPENAI_API_KEY ausente"
            ),
            install="export OPENAI_API_KEY=sua_chave",
            optional=True,
        ),
        CheckResult(
            name="Provedor local",
            ok=local,
            detail=(
                f"faster-whisper instalado (model={local_m})"
                if local
                else "faster-whisper não instalado"
            ),
            install="pip install faster-whisper",
            optional=True,
        ),
    ]
