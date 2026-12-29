"""Orchestrate download, transcription, frame extraction, skip logic, and digests."""

from __future__ import annotations

import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable

from .analytics import analyze_creative
from .comments import CommentsError, fetch_reel_comments
from .cookies import Cookie, load_cookies, resolve_cookies_path, write_netscape_file
from .dashboard import export_dashboard
from .digest import write_digest
from .download import DownloadError, download_reel_media, merge_metadata
from .frames import FrameExtractionError, analyze_media_pacing, extract_frames, probe_duration
from .models import ReelComment, ReelMetadata, ReelRecord, RunItem
from .output import (
    already_transcribed,
    is_processed,
    load_processed,
    mark_processed,
    reel_dir,
    save_processed,
    write_index,
    write_record,
)
from .profile import ProfileError, create_instaloader, list_profile_reels
from .sna import export_sna
from .store import default_db_path, export_datasets, save_record_to_db
from .subtitles import spoken_hook_at_cut, write_subtitles
from .transcribe import TranscriptionError, transcribe_audio
from .urls import Target, canonical_reel_url, classify_target, load_profiles_file, load_targets_file

SleepFn = Callable[[float], None]
DownloadFn = Callable[..., tuple[Path, ReelMetadata, Path]]
TranscribeFn = Callable[..., object]
ListProfileFn = Callable[..., list[ReelMetadata]]
ExtractFramesFn = Callable[..., list[Path]]
FetchCommentsFn = Callable[..., list[ReelComment]]
AnalyzeFn = Callable[..., dict]


@dataclass
class PipelineConfig:
    output_dir: Path
    fmt: str = "both"
    provider: str = "auto"
    model: str | None = None
    language: str | None = None
    force: bool = False
    delay: float = 3.0
    extract_frames: bool = False
    max_frames: int = 4
    scene_frames: bool = False
    cookies_path: Path | None = None
    limit: int | None = None
    since: date | None = None
    write_digest_files: bool = True
    fetch_comments: bool = False
    max_comments: int = 50
    fetch_replies: bool = False
    max_replies_per_comment: int = 5
    analyze_llm: bool = False
    classify_comments: bool = False
    use_db: bool = True
    db_path: Path | None = None
    export_sna: bool = False
    export_dataset: bool = False
    export_dashboard: bool = False
    subtitles: bool = False
    workers: int = 1


@dataclass
class _StagedJob:
    url: str
    shortcode: str
    profile_meta: ReelMetadata | None
    tmpdir: tempfile.TemporaryDirectory[str]
    audio_path: Path
    media_path: Path
    metadata: ReelMetadata
    comments: list[ReelComment]
    comments_error: str | None


@dataclass
class PipelineResult:
    items: list[RunItem] = field(default_factory=list)
    records: list[ReelRecord] = field(default_factory=list)
    provider: str | None = None
    digest_files: dict[str, str] = field(default_factory=dict)
    index_path: str | None = None
    db_path: str | None = None
    sna_files: dict[str, str] = field(default_factory=dict)
    dataset_files: dict[str, str] = field(default_factory=dict)
    dashboard_path: str | None = None
    run_metrics: dict[str, object] = field(default_factory=dict)


def collect_targets(
    positional: list[str],
    *,
    file_path: str | None = None,
    profile: str | None = None,
    profiles_file: str | None = None,
) -> list[Target]:
    raw_items: list[str] = []
    raw_items.extend(positional)
    if file_path:
        raw_items.extend(load_targets_file(file_path))
    if profile:
        raw_items.append(profile if profile.startswith("@") or "instagram.com" in profile else f"@{profile}")
    if profiles_file:
        raw_items.extend(f"@{username}" for username in load_profiles_file(profiles_file))

    targets: list[Target] = []
    seen: set[tuple[str, str]] = set()
    for item in raw_items:
        target = classify_target(item)
        key = (target.kind, target.value)
        if key in seen:
            continue
        seen.add(key)
        targets.append(target)
    return targets


def expand_targets(
    targets: list[Target],
    config: PipelineConfig,
    *,
    cookies: list[Cookie] | None = None,
    list_profile_fn: ListProfileFn = list_profile_reels,
    sleep_fn: SleepFn = time.sleep,
    log: Callable[[str], None] = print,
    profile_errors: list[RunItem] | None = None,
) -> list[tuple[str, ReelMetadata | None]]:
    jobs: list[tuple[str, ReelMetadata | None]] = []
    seen_shortcodes: set[str] = set()
    profile_seen = False

    for target in targets:
        if target.kind == "reel":
            if target.value in seen_shortcodes:
                continue
            seen_shortcodes.add(target.value)
            jobs.append((canonical_reel_url(target.value), None))
            continue

        if profile_seen and config.delay > 0:
            sleep_fn(config.delay)
        profile_seen = True
        log(f"Listando Reels de @{target.value}...")
        try:
            reels = list_profile_fn(
                target.value,
                limit=config.limit,
                since=config.since,
                cookies=cookies,
            )
        except ProfileError as exc:
            # Um perfil com problema (privado, login, rate-limit) não derruba o lote.
            log(f"Erro no perfil @{target.value}: {exc}")
            if profile_errors is not None:
                profile_errors.append(
                    RunItem(
                        shortcode=None,
                        url=f"https://www.instagram.com/{target.value}/",
                        status="error",
                        error=str(exc),
                        author=target.value,
                    )
                )
            continue
        for metadata in reels:
            if not metadata.shortcode or metadata.shortcode in seen_shortcodes:
                continue
            seen_shortcodes.add(metadata.shortcode)
            jobs.append((metadata.url or canonical_reel_url(metadata.shortcode), metadata))
    return jobs


def run_pipeline(
    targets: list[Target],
    config: PipelineConfig,
    *,
    download_fn: DownloadFn = download_reel_media,
    transcribe_fn: TranscribeFn = transcribe_audio,
    list_profile_fn: ListProfileFn = list_profile_reels,
    extract_frames_fn: ExtractFramesFn = extract_frames,
    fetch_comments_fn: FetchCommentsFn = fetch_reel_comments,
    analyze_fn: AnalyzeFn = analyze_creative,
    sleep_fn: SleepFn = time.sleep,
    log: Callable[[str], None] = print,
) -> PipelineResult:
    cookies, netscape_cookie_file, cookie_tmpdir = _prepare_cookies(config.cookies_path)
    started_at = time.monotonic()
    result = PipelineResult()
    processed = load_processed(config.output_dir)
    config.output_dir.mkdir(parents=True, exist_ok=True)
    comments_loader = None
    if config.fetch_comments and cookies and fetch_comments_fn is fetch_reel_comments:
        try:
            comments_loader = create_instaloader(cookies)
        except Exception as exc:
            log(f"Aviso: falha ao inicializar sessão autenticada do instaloader ({exc})")

    try:
        profile_errors: list[RunItem] = []
        jobs = expand_targets(
            targets,
            config,
            cookies=cookies,
            list_profile_fn=list_profile_fn,
            sleep_fn=sleep_fn,
            log=log,
            profile_errors=profile_errors,
        )
        result.items.extend(profile_errors)
        if not jobs:
            log("Nenhum Reel encontrado para processar.")

        def _commit_outcome(item: RunItem, record: ReelRecord | None) -> None:
            result.items.append(item)
            if record is not None:
                result.records.append(record)
                result.provider = record.provider
                mark_processed(processed, record)
                if config.use_db:
                    db_target = config.db_path or default_db_path(config.output_dir)
                    try:
                        save_record_to_db(db_target, record)
                    except Exception as exc:
                        log(f"Aviso em {record.metadata.url}: falha ao gravar histórico SQLite ({exc})")

        if config.workers <= 1:
            for index, (url, profile_meta) in enumerate(jobs):
                if index > 0 and config.delay > 0:
                    sleep_fn(config.delay)
                skipped, staged = _stage_download_and_comments(
                    url,
                    profile_meta,
                    config,
                    processed=processed,
                    cookies_file=netscape_cookie_file,
                    cookies=cookies,
                    comments_loader=comments_loader,
                    download_fn=download_fn,
                    fetch_comments_fn=fetch_comments_fn,
                    log=log,
                )
                if skipped is not None:
                    _commit_outcome(skipped, None)
                    continue
                assert staged is not None
                item, record = _finish_staged_job(
                    staged,
                    config,
                    transcribe_fn=transcribe_fn,
                    extract_frames_fn=extract_frames_fn,
                    analyze_fn=analyze_fn,
                    log=log,
                )
                _commit_outcome(item, record)
        else:
            slot_results: list[tuple[RunItem, ReelRecord | None] | None] = [None] * len(jobs)
            staged_entries: list[tuple[int, _StagedJob]] = []
            for index, (url, profile_meta) in enumerate(jobs):
                if index > 0 and config.delay > 0:
                    sleep_fn(config.delay)
                skipped, staged = _stage_download_and_comments(
                    url,
                    profile_meta,
                    config,
                    processed=processed,
                    cookies_file=netscape_cookie_file,
                    cookies=cookies,
                    comments_loader=comments_loader,
                    download_fn=download_fn,
                    fetch_comments_fn=fetch_comments_fn,
                    log=log,
                )
                if skipped is not None:
                    slot_results[index] = (skipped, None)
                elif staged is not None:
                    staged_entries.append((index, staged))

            log_lock = threading.Lock()

            def safe_log(message: str) -> None:
                with log_lock:
                    log(message)

            if staged_entries:
                max_workers = max(1, min(config.workers, len(staged_entries)))
                with ThreadPoolExecutor(max_workers=max_workers) as pool:
                    futures = [
                        (
                            idx,
                            pool.submit(
                                _finish_staged_job,
                                staged,
                                config,
                                transcribe_fn=transcribe_fn,
                                extract_frames_fn=extract_frames_fn,
                                analyze_fn=analyze_fn,
                                log=safe_log,
                            ),
                        )
                        for idx, staged in staged_entries
                    ]
                    for idx, future in futures:
                        slot_results[idx] = future.result()

            for entry in slot_results:
                if entry is not None:
                    _commit_outcome(entry[0], entry[1])
    finally:
        if cookie_tmpdir is not None:
            cookie_tmpdir.cleanup()

    save_processed(config.output_dir, processed)
    elapsed_sec = round(max(0.0, time.monotonic() - started_at), 2)
    result.run_metrics = _build_run_metrics(result, config, elapsed_sec)
    index_path = write_index(
        config.output_dir,
        result.items,
        provider=result.provider,
        fmt=config.fmt,
        run_metrics=result.run_metrics,
    )
    result.index_path = str(index_path)

    should_digest = config.write_digest_files and (
        len(result.records) > 0 or any(target.kind == "profile" for target in targets)
    )
    if should_digest:
        result.digest_files = write_digest(config.output_dir, result.records)
        log(f"Digest: {result.digest_files['markdown']}")

    db_file = config.db_path or default_db_path(config.output_dir)
    if config.use_db:
        result.db_path = str(db_file)
    if config.export_sna and db_file.is_file():
        result.sna_files = export_sna(db_file, config.output_dir)
        log(f"SNA: {result.sna_files['markdown']}")
    if config.export_dataset and db_file.is_file():
        result.dataset_files = export_datasets(db_file, config.output_dir)
        log(f"Dataset: {result.dataset_files['reels_csv']}")
    if config.export_dashboard and db_file.is_file():
        result.dashboard_path = export_dashboard(db_file, config.output_dir)
        log(f"Dashboard: {result.dashboard_path}")
    return result


def _stage_download_and_comments(
    url: str,
    profile_meta: ReelMetadata | None,
    config: PipelineConfig,
    *,
    processed: dict,
    cookies_file: Path | None,
    cookies: list[Cookie] | None,
    comments_loader: object | None = None,
    download_fn: DownloadFn,
    fetch_comments_fn: FetchCommentsFn,
    log: Callable[[str], None],
) -> tuple[RunItem | None, _StagedJob | None]:
    """Fase 1 (serial): respeita --delay e mantém scraping/cookies numa única thread."""
    shortcode = profile_meta.shortcode if profile_meta else None
    if shortcode is None:
        from .urls import extract_shortcode

        shortcode = extract_shortcode(url)

    if (
        shortcode
        and not config.force
        and (
            already_transcribed(config.output_dir, shortcode, config.fmt)
            or is_processed(processed, shortcode)
        )
    ):
        log(f"Pulando {shortcode} (já transcrito). Use --force para refazer.")
        return (
            RunItem(
                shortcode=shortcode,
                url=url,
                status="skipped",
                author=profile_meta.author if profile_meta else None,
            ),
            None,
        )

    tmpdir = tempfile.TemporaryDirectory(prefix="reels-")
    try:
        workdir = Path(tmpdir.name)
        audio_path, downloaded_meta, media_path = download_fn(
            url,
            workdir,
            cookies_file=cookies_file,
        )
        metadata = merge_metadata(downloaded_meta, profile_meta)
        _fill_duration_from_media(metadata, media_path)

        comments: list[ReelComment] = []
        comments_error: str | None = None
        if config.fetch_comments:
            try:
                comment_kwargs: dict[str, object] = {
                    "max_comments": config.max_comments,
                    "cookies": cookies,
                }
                if comments_loader is not None and fetch_comments_fn is fetch_reel_comments:
                    comment_kwargs["loader"] = comments_loader
                if fetch_comments_fn is fetch_reel_comments:
                    comment_kwargs["fetch_replies"] = config.fetch_replies
                    comment_kwargs["max_replies_per_comment"] = config.max_replies_per_comment
                    comment_kwargs["on_warning"] = log
                comments = list(fetch_comments_fn(metadata.shortcode, **comment_kwargs))
            except Exception as exc:
                # Comentários são um extra: login/rate-limit não pode derrubar o Reel.
                comments_error = str(exc) if str(exc) else CommentsError.__name__
                log(f"Aviso em {url}: comentários não coletados ({comments_error})")

        return (
            None,
            _StagedJob(
                url=url,
                shortcode=metadata.shortcode or shortcode or "",
                profile_meta=profile_meta,
                tmpdir=tmpdir,
                audio_path=audio_path,
                media_path=media_path,
                metadata=metadata,
                comments=comments,
                comments_error=comments_error,
            ),
        )
    except (DownloadError, ProfileError, OSError) as exc:
        tmpdir.cleanup()
        log(f"Erro em {url}: {exc}")
        return (
            RunItem(
                shortcode=shortcode,
                url=url,
                status="error",
                error=str(exc),
                author=profile_meta.author if profile_meta else None,
            ),
            None,
        )
    except Exception:
        tmpdir.cleanup()
        raise


def _finish_staged_job(
    staged: _StagedJob,
    config: PipelineConfig,
    *,
    transcribe_fn: TranscribeFn,
    extract_frames_fn: ExtractFramesFn,
    analyze_fn: AnalyzeFn,
    log: Callable[[str], None],
) -> tuple[RunItem, ReelRecord | None]:
    """Fase 2 (paralelizável): ffmpeg, transcrição, frames, análise/LLM e escrita do Reel."""
    metadata = staged.metadata
    try:
        transcribe_kwargs: dict[str, object] = {
            "provider": config.provider,
            "model": config.model,
            "language": config.language,
        }
        if config.subtitles and transcribe_fn is transcribe_audio:
            transcribe_kwargs["timestamps"] = True
        transcript = transcribe_fn(staged.audio_path, **transcribe_kwargs)
        segments = list(getattr(transcript, "segments", None) or [])
        media_metrics: dict = {}
        try:
            media_metrics = analyze_media_pacing(staged.media_path, duration=metadata.duration)
        except Exception as exc:
            log(f"Aviso em {staged.url}: métricas de ritmo não medidas ({exc})")

        frame_paths: list[Path] = []
        frames: list[str] = []
        if config.extract_frames:
            frames_dir = reel_dir(config.output_dir, metadata.shortcode) / "frames"
            try:
                extract_kwargs: dict[str, object] = {
                    "duration": metadata.duration,
                    "max_frames": config.max_frames,
                }
                if config.scene_frames and extract_frames_fn is extract_frames:
                    extract_kwargs["smart_scenes"] = True
                    extract_kwargs["cut_timestamps"] = media_metrics.get("cut_timestamps")
                extracted = extract_frames_fn(
                    staged.media_path,
                    frames_dir,
                    **extract_kwargs,
                )
                frame_paths = [Path(path) for path in extracted]
                frames = [_display_frame_path(path, config.output_dir) for path in frame_paths]
            except FrameExtractionError as exc:
                # Frames são um extra: não perder a transcrição por causa deles.
                log(f"Aviso em {staged.url}: frames não extraídos ({exc})")

        transcript_text = getattr(transcript, "text", str(transcript))
        try:
            analyze_kwargs: dict[str, object] = {
                "caption": metadata.caption,
                "transcript": transcript_text,
                "comments": staged.comments,
                "analyze_llm": config.analyze_llm,
                "frames": [str(path) for path in frame_paths],
                "duration": metadata.duration,
                "likes": metadata.likes,
                "comment_count": metadata.comments,
                "published_at": metadata.published_at,
                "media_metrics": media_metrics,
            }
            if config.classify_comments:
                analyze_kwargs["classify_comments"] = True
            analytics = analyze_fn(**analyze_kwargs)
        except Exception as exc:
            analytics = {"llm_error": str(exc)}
            log(f"Aviso em {staged.url}: análise de texto incompleta ({exc})")

        hook_at_cut = spoken_hook_at_cut(segments, media_metrics.get("first_cut_sec"))
        if hook_at_cut is not None:
            analytics.setdefault("spoken_at_first_cut", hook_at_cut)

        record = ReelRecord(
            metadata=metadata,
            transcript=transcript_text,
            provider=getattr(transcript, "provider", config.provider),
            model=getattr(transcript, "model", config.model or ""),
            language=getattr(transcript, "language", config.language),
            frames=frames,
            comments=staged.comments,
            comments_error=staged.comments_error,
            analytics=analytics,
            segments=segments,
        )
        files = write_record(config.output_dir, record, config.fmt)
        if config.subtitles:
            if segments:
                sub_files = write_subtitles(
                    reel_dir(config.output_dir, metadata.shortcode),
                    metadata.shortcode,
                    segments,
                )
                files.update(sub_files)
            elif record.provider == "openai" and "whisper-1" not in (record.model or "").lower():
                log(
                    f"Aviso em {staged.url}: modelo {record.model} não retorna timestamps; "
                    "use --provider groq, --provider local ou --model whisper-1 para gerar .srt/.vtt."
                )
        log(f"OK {metadata.shortcode} ({record.provider})")
        return (
            RunItem(
                shortcode=metadata.shortcode,
                url=metadata.url,
                status="ok",
                files=files,
                author=metadata.author,
            ),
            record,
        )
    except (DownloadError, TranscriptionError, ProfileError, FrameExtractionError, OSError) as exc:
        log(f"Erro em {staged.url}: {exc}")
        return (
            RunItem(
                shortcode=staged.shortcode,
                url=staged.url,
                status="error",
                error=str(exc),
                author=staged.profile_meta.author if staged.profile_meta else None,
            ),
            None,
        )
    finally:
        staged.tmpdir.cleanup()


def _build_run_metrics(
    result: PipelineResult,
    config: PipelineConfig,
    elapsed_sec: float,
) -> dict[str, object]:
    ok_records = result.records
    n_ok = len(ok_records)
    attempted = sum(1 for item in result.items if item.status in {"ok", "error"})
    pacing_ok = sum(1 for r in ok_records if (r.analytics or {}).get("media", {}).get("scene_cuts") is not None)
    frames_ok = sum(1 for r in ok_records if r.frames)
    comments_ok = sum(1 for r in ok_records if not r.comments_error and (r.comments or config.fetch_comments))
    comments_err = sum(1 for r in ok_records if r.comments_error)
    llm_ok = sum(1 for r in ok_records if (r.analytics or {}).get("llm"))
    llm_err = sum(1 for r in ok_records if (r.analytics or {}).get("llm_error"))
    intent_ok = sum(1 for r in ok_records if (r.analytics or {}).get("comment_intents"))
    intent_err = sum(1 for r in ok_records if (r.analytics or {}).get("intent_error"))

    def _rate(num: int, den: int) -> float | None:
        return round(num / den, 4) if den > 0 else None

    return {
        "duration_sec_total": elapsed_sec,
        "avg_sec_per_reel": round(elapsed_sec / attempted, 2) if attempted > 0 else None,
        "reels_attempted": attempted,
        "reels_ok": n_ok,
        "pacing_ok": pacing_ok,
        "frames_requested": config.extract_frames,
        "frames_ok": frames_ok if config.extract_frames else 0,
        "comments_requested": config.fetch_comments,
        "comments_ok": comments_ok if config.fetch_comments else 0,
        "comments_errors": comments_err if config.fetch_comments else 0,
        "llm_requested": config.analyze_llm,
        "llm_ok": llm_ok if config.analyze_llm else 0,
        "llm_errors": llm_err if config.analyze_llm else 0,
        "classify_comments_requested": config.classify_comments,
        "intent_ok": intent_ok if config.classify_comments else 0,
        "intent_errors": intent_err if config.classify_comments else 0,
        "stage_success_rates": {
            "pipeline_ok": _rate(n_ok, attempted),
            "frames_ok": _rate(frames_ok, n_ok) if config.extract_frames else None,
            "comments_ok": _rate(comments_ok, n_ok) if config.fetch_comments else None,
            "llm_ok": _rate(llm_ok, n_ok) if config.analyze_llm else None,
            "intent_ok": _rate(intent_ok, n_ok) if config.classify_comments else None,
        },
    }


def _display_frame_path(path: Path, output_dir: Path) -> str:
    if not output_dir.is_absolute():
        try:
            rel = path.resolve().relative_to(output_dir.resolve())
            return (output_dir / rel).as_posix()
        except (ValueError, OSError):
            pass
    try:
        return path.resolve().relative_to(output_dir.resolve()).as_posix()
    except (ValueError, OSError):
        return path.as_posix()


def _fill_duration_from_media(metadata: ReelMetadata, media_path: Path) -> None:
    """Preenche metadata.duration com ffprobe quando o Instagram/yt-dlp não informa."""
    if metadata.duration is not None and metadata.duration > 0:
        return
    probed = probe_duration(media_path)
    if probed is not None:
        metadata.duration = round(probed, 2)


def _prepare_cookies(
    explicit: Path | None,
) -> tuple[list[Cookie] | None, Path | None, tempfile.TemporaryDirectory[str] | None]:
    path = explicit or resolve_cookies_path(None)
    if path is None:
        return None, None, None
    cookies = load_cookies(path)
    tmp = tempfile.TemporaryDirectory(prefix="reels-cookies-")
    netscape_path = write_netscape_file(cookies, Path(tmp.name) / "cookies.txt")
    return cookies, netscape_path, tmp
