"""Download Reel media with yt-dlp and extract compact 16 kHz mono MP3 audio."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .models import ReelMetadata
from .urls import canonical_reel_url


class DownloadError(RuntimeError):
    """Raised when media download or audio extraction fails."""


def which_or_none(command: str) -> str | None:
    return shutil.which(command)


def yt_dlp_available() -> bool:
    if which_or_none("yt-dlp"):
        return True
    try:
        import yt_dlp  # noqa: F401
    except ImportError:
        return False
    return True


def ffmpeg_available() -> bool:
    return which_or_none("ffmpeg") is not None


def download_reel_audio(
    url: str,
    workdir: Path,
    *,
    cookies_file: Path | None = None,
) -> tuple[Path, ReelMetadata]:
    audio_path, metadata, _media_path = download_reel_media(
        url, workdir, cookies_file=cookies_file
    )
    return audio_path, metadata


def download_reel_media(
    url: str,
    workdir: Path,
    *,
    cookies_file: Path | None = None,
) -> tuple[Path, ReelMetadata, Path]:
    if not ffmpeg_available():
        raise DownloadError("ffmpeg não encontrado. Instale com: sudo apt-get install -y ffmpeg")
    if not yt_dlp_available():
        raise DownloadError("yt-dlp não encontrado. Instale com: pip install -U yt-dlp")

    workdir.mkdir(parents=True, exist_ok=True)
    info = _extract_info(url, workdir, cookies_file=cookies_file, download=True)
    media_path = _locate_downloaded_media(workdir, info)
    audio_path = workdir / "audio.mp3"
    extract_mp3(media_path, audio_path)
    metadata = metadata_from_ytdlp(info, fallback_url=url)
    return audio_path, metadata, media_path


def fetch_reel_metadata(
    url: str,
    *,
    cookies_file: Path | None = None,
) -> ReelMetadata:
    info = _extract_info(url, Path("."), cookies_file=cookies_file, download=False)
    return metadata_from_ytdlp(info, fallback_url=url)


def extract_mp3(source: Path, destination: Path) -> None:
    command = [
        "ffmpeg",
        "-nostdin",
        "-y",
        "-i",
        str(source),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-b:a",
        "48k",
        str(destination),
    ]
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except FileNotFoundError as exc:
        raise DownloadError("ffmpeg não encontrado.") from exc
    except subprocess.TimeoutExpired as exc:
        raise DownloadError("ffmpeg excedeu o tempo limite (120s) ao extrair áudio.") from exc
    if completed.returncode != 0 or not destination.is_file():
        detail = (completed.stderr or completed.stdout or "").strip().splitlines()
        tail = detail[-1] if detail else "erro desconhecido"
        raise DownloadError(f"ffmpeg falhou ao extrair áudio: {tail}")


def metadata_from_ytdlp(info: dict[str, Any], fallback_url: str) -> ReelMetadata:
    shortcode = str(info.get("id") or info.get("display_id") or "").strip()
    webpage = str(info.get("webpage_url") or info.get("original_url") or fallback_url)
    if not shortcode:
        from .urls import extract_shortcode

        shortcode = extract_shortcode(webpage) or extract_shortcode(fallback_url) or "unknown"

    # yt-dlp devolve uploader_id numérico no Instagram; o @handle vem em "channel".
    uploader_id = info.get("uploader_id")
    if isinstance(uploader_id, str) and uploader_id.isdigit():
        uploader_id = None
    author = (
        info.get("channel")
        or uploader_id
        or info.get("uploader")
        or info.get("creator")
    )
    if isinstance(author, str) and author.startswith("@"):
        author = author[1:]

    published = _normalize_upload_date(info.get("upload_date") or info.get("timestamp"))
    caption = info.get("description") or info.get("title")
    duration = info.get("duration")
    try:
        duration_value = float(duration) if duration is not None else None
    except (TypeError, ValueError):
        duration_value = None

    return ReelMetadata(
        shortcode=shortcode,
        url=canonical_reel_url(shortcode) if shortcode != "unknown" else webpage,
        author=str(author) if author else None,
        published_at=published,
        caption=str(caption) if caption else None,
        views=_as_int(info.get("view_count") or info.get("play_count")),
        likes=_as_int(info.get("like_count")),
        comments=_as_int(info.get("comment_count")),
        duration=duration_value,
        title=str(info.get("title")) if info.get("title") else None,
    )


def merge_metadata(primary: ReelMetadata, extra: ReelMetadata | None) -> ReelMetadata:
    if extra is None:
        return primary
    data = primary.to_dict()
    for key, value in extra.to_dict().items():
        if data.get(key) in (None, "", "unknown") and value not in (None, ""):
            data[key] = value
    return ReelMetadata(**data)


def _extract_info(
    url: str,
    workdir: Path,
    *,
    cookies_file: Path | None,
    download: bool,
) -> dict[str, Any]:
    try:
        import yt_dlp
    except ImportError:
        return _extract_info_cli(url, workdir, cookies_file=cookies_file, download=download)

    outtmpl = str(workdir / "%(id)s.%(ext)s")
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "outtmpl": outtmpl,
        "format": "best[vcodec!=none][acodec!=none]/bestvideo*+bestaudio/best",
        "noplaylist": True,
        "retries": 3,
    }
    if cookies_file:
        opts["cookiefile"] = str(cookies_file)
    if not download:
        opts["skip_download"] = True

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=download)
    except Exception as exc:  # yt-dlp raises many extractor errors
        raise DownloadError(_friendly_download_error(url, exc)) from exc

    if not isinstance(info, dict):
        raise DownloadError(f"yt-dlp não retornou metadados para {url}")
    if "entries" in info and info["entries"]:
        first = next((entry for entry in info["entries"] if entry), None)
        if isinstance(first, dict):
            info = first
    return info


def _extract_info_cli(
    url: str,
    workdir: Path,
    *,
    cookies_file: Path | None,
    download: bool,
) -> dict[str, Any]:
    binary = which_or_none("yt-dlp")
    if not binary:
        raise DownloadError("yt-dlp não encontrado. Instale com: pip install -U yt-dlp")

    command = [binary, "--no-progress", "--no-warnings", "--no-playlist", "-J"]
    if cookies_file:
        command.extend(["--cookies", str(cookies_file)])
    if download:
        command.extend(["-f", "best[vcodec!=none][acodec!=none]/bestvideo*+bestaudio/best", "-o", str(workdir / "%(id)s.%(ext)s")])
    else:
        command.append("--skip-download")
    command.append(url)

    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except subprocess.TimeoutExpired as exc:
        raise DownloadError(f"yt-dlp excedeu o tempo limite (120s) em {url}.") from exc
    if completed.returncode != 0:
        raise DownloadError(_friendly_download_error(url, completed.stderr or completed.stdout))
    try:
        info = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise DownloadError("yt-dlp retornou JSON inválido.") from exc
    if not isinstance(info, dict):
        raise DownloadError("yt-dlp não retornou metadados.")
    return info


def _locate_downloaded_media(workdir: Path, info: dict[str, Any]) -> Path:
    requested = info.get("requested_downloads") or []
    for item in requested:
        filepath = item.get("filepath")
        if filepath and Path(filepath).is_file():
            return Path(filepath)
    filename = info.get("_filename")
    if filename and Path(filename).is_file():
        return Path(filename)

    shortcode = str(info.get("id") or "")
    candidates = sorted(
        [
            path
            for path in workdir.iterdir()
            if path.is_file() and path.suffix.lower() not in {".json", ".mp3", ".part"}
        ],
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    if shortcode:
        for path in candidates:
            if path.stem == shortcode:
                return path
    if candidates:
        return candidates[0]
    raise DownloadError("Download concluído, mas o arquivo de mídia não foi encontrado.")


def _normalize_upload_date(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        from datetime import datetime, timezone

        return datetime.fromtimestamp(value, tz=timezone.utc).date().isoformat()
    text = str(value).strip()
    if len(text) == 8 and text.isdigit():
        return f"{text[0:4]}-{text[4:6]}-{text[6:8]}"
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        return text[:10]
    return text or None


def _as_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _friendly_download_error(url: str, error: Any) -> str:
    text = str(error)
    lowered = text.lower()
    hint = ""
    if any(token in lowered for token in ("login", "cookie", "rate-limit", "429", "forbidden", "401")):
        hint = (
            " O Instagram pode exigir cookies de uma conta secundária. "
            "Use --cookies cookies.txt ou IG_COOKIES_FILE."
        )
    return f"Falha ao baixar {url}: {text}.{hint}"
