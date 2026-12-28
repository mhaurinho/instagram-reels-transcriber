import json
from pathlib import Path

from reels_transcriber.models import ReelMetadata
from reels_transcriber.pipeline import PipelineConfig, collect_targets, run_pipeline
from reels_transcriber.urls import classify_target
from tests.conftest import FakeTranscript, fake_download


def test_collect_targets_from_profiles_file(tmp_path: Path):
    path = tmp_path / "referencias.txt"
    path.write_text("# refs\n@natgeo\nhttps://www.instagram.com/outro/\n", encoding="utf-8")
    targets = collect_targets([], profiles_file=str(path))
    assert [target.value for target in targets] == ["natgeo", "outro"]
    assert all(target.kind == "profile" for target in targets)


def test_pipeline_skips_existing_and_writes_digest(tmp_path: Path):
    sleeps: list[float] = []
    downloads: list[str] = []

    def download(url, workdir, cookies_file=None):
        downloads.append(url)
        return fake_download(url, workdir, cookies_file)

    def transcribe(audio_path, provider, model, language):
        return FakeTranscript()

    config = PipelineConfig(
        output_dir=tmp_path,
        fmt="both",
        provider="openai",
        delay=3.0,
        force=False,
    )
    targets = [
        classify_target("https://www.instagram.com/reel/FIRST111/"),
        classify_target("https://www.instagram.com/reel/SECOND22/"),
    ]
    first = run_pipeline(
        targets,
        config,
        download_fn=download,
        transcribe_fn=transcribe,
        sleep_fn=sleeps.append,
        log=lambda *_: None,
    )
    assert [item.status for item in first.items] == ["ok", "ok"]
    assert sleeps == [3.0]
    digest_md = list(tmp_path.glob("digest-*.md"))
    digest_json = list(tmp_path.glob("digest-*.json"))
    assert digest_md and digest_json
    assert (tmp_path / "processed.json").is_file()

    downloads.clear()
    sleeps.clear()
    second = run_pipeline(
        targets,
        config,
        download_fn=download,
        transcribe_fn=transcribe,
        sleep_fn=sleeps.append,
        log=lambda *_: None,
    )
    assert [item.status for item in second.items] == ["skipped", "skipped"]
    assert downloads == []


def test_pipeline_extract_frames_and_profiles_delay(tmp_path: Path):
    sleeps: list[float] = []
    extracted: list[int] = []

    def list_profile(username, limit=None, since=None, cookies=None):
        return [
            ReelMetadata(
                shortcode=f"{username[:5]}111",
                url=f"https://www.instagram.com/reel/{username[:5]}111/",
                author=username,
                views=10,
                likes=1,
            )
        ]

    def download(url, workdir, cookies_file=None):
        return fake_download(url, workdir, cookies_file)

    def transcribe(audio_path, provider, model, language):
        return FakeTranscript(text="")

    def extract(media_path, destination_dir, duration=None, max_frames=4):
        extracted.append(max_frames)
        dest = Path(destination_dir)
        dest.mkdir(parents=True, exist_ok=True)
        frame = dest / "frame_01.jpg"
        frame.write_bytes(b"jpg")
        return [frame]

    config = PipelineConfig(
        output_dir=tmp_path,
        delay=2.5,
        extract_frames=True,
        max_frames=2,
        limit=3,
    )
    targets = [classify_target("@alpha"), classify_target("@bravo")]
    result = run_pipeline(
        targets,
        config,
        download_fn=download,
        transcribe_fn=transcribe,
        list_profile_fn=list_profile,
        extract_frames_fn=extract,
        sleep_fn=sleeps.append,
        log=lambda *_: None,
    )
    assert [item.status for item in result.items] == ["ok", "ok"]
    assert extracted == [2, 2]
    # delay between profiles, then delay between the two reels
    assert sleeps == [2.5, 2.5]
    record_json = next(tmp_path.glob("*/*.json"))
    assert record_json.is_file()
    markdown = next(tmp_path.glob("*/*.md")).read_text(encoding="utf-8")
    assert "frame_01.jpg" in markdown


def test_private_profile_does_not_crash_batch(tmp_path: Path):
    from reels_transcriber.profile import ProfileError

    def list_profile(handle, limit=None, since=None, cookies=None):
        raise ProfileError(f"O perfil @{handle} é privado.")

    def transcribe(audio_path, provider, model, language):
        return FakeTranscript()

    config = PipelineConfig(output_dir=tmp_path, fmt="both", provider="openai", delay=0, force=False)
    targets = [classify_target("@privado"), classify_target("https://www.instagram.com/reel/OK111/")]
    result = run_pipeline(
        targets, config, download_fn=fake_download, transcribe_fn=transcribe,
        list_profile_fn=list_profile, sleep_fn=lambda s: None, log=lambda m: None,
    )
    statuses = sorted(item.status for item in result.items)
    assert statuses == ["error", "ok"]
    assert any("privado" in (item.error or "") for item in result.items)


def test_frame_failure_keeps_transcript(tmp_path: Path):
    from reels_transcriber.frames import FrameExtractionError

    def bad_frames(*args, **kwargs):
        raise FrameExtractionError("sem vídeo")

    def transcribe(audio_path, provider, model, language):
        return FakeTranscript()

    config = PipelineConfig(output_dir=tmp_path, fmt="both", provider="openai", delay=0, force=False,
                            extract_frames=True)
    result = run_pipeline(
        [classify_target("https://www.instagram.com/reel/FRAME11/")], config,
        download_fn=fake_download, transcribe_fn=transcribe, extract_frames_fn=bad_frames,
        sleep_fn=lambda s: None, log=lambda m: None,
    )
    assert [item.status for item in result.items] == ["ok"]
    assert result.records[0].frames == []


def test_pipeline_fills_duration_from_ffprobe_when_missing(tmp_path: Path, monkeypatch):
    probed_paths: list[Path] = []

    def download(url, workdir, cookies_file=None):
        audio, metadata, media = fake_download(url, workdir, cookies_file)
        metadata.duration = None
        return audio, metadata, media

    def transcribe(audio_path, provider, model, language):
        return FakeTranscript()

    def fake_probe(media_path):
        probed_paths.append(Path(media_path))
        return 7.3333

    monkeypatch.setattr("reels_transcriber.pipeline.probe_duration", fake_probe)

    config = PipelineConfig(
        output_dir=tmp_path,
        fmt="both",
        provider="openai",
        delay=0,
        extract_frames=False,
    )
    result = run_pipeline(
        [classify_target("https://www.instagram.com/reel/NODUR01/")],
        config,
        download_fn=download,
        transcribe_fn=transcribe,
        sleep_fn=lambda s: None,
        log=lambda *_: None,
    )

    assert [item.status for item in result.items] == ["ok"]
    assert probed_paths and probed_paths[0].name == "video.mp4"
    assert result.records[0].metadata.duration == 7.33

    record_json = json.loads((tmp_path / "NODUR01" / "NODUR01.json").read_text(encoding="utf-8"))
    assert record_json["duration"] == 7.33
    markdown = (tmp_path / "NODUR01" / "NODUR01.md").read_text(encoding="utf-8")
    assert "duration: 7.33" in markdown
    digest_md = next(tmp_path.glob("digest-*.md")).read_text(encoding="utf-8")
    assert "Duração: 7.3s" in digest_md
    digest_json = json.loads(next(tmp_path.glob("digest-*.json")).read_text(encoding="utf-8"))
    assert digest_json["items"][0]["duration"] == 7.33


def test_pipeline_fills_non_positive_duration_from_ffprobe(tmp_path: Path, monkeypatch):
    def download(url, workdir, cookies_file=None):
        audio, metadata, media = fake_download(url, workdir, cookies_file)
        metadata.duration = 0
        return audio, metadata, media

    def transcribe(audio_path, provider, model, language):
        return FakeTranscript()

    monkeypatch.setattr("reels_transcriber.pipeline.probe_duration", lambda media_path: 4.567)

    config = PipelineConfig(output_dir=tmp_path, fmt="json", provider="openai", delay=0)
    result = run_pipeline(
        [classify_target("https://www.instagram.com/reel/ZERODUR/")],
        config,
        download_fn=download,
        transcribe_fn=transcribe,
        sleep_fn=lambda s: None,
        log=lambda *_: None,
    )
    assert result.records[0].metadata.duration == 4.57


def test_pipeline_keeps_downloader_duration(tmp_path: Path, monkeypatch):
    calls = []

    def transcribe(audio_path, provider, model, language):
        return FakeTranscript()

    def fake_probe(media_path):
        calls.append(media_path)
        return 99.0

    monkeypatch.setattr("reels_transcriber.pipeline.probe_duration", fake_probe)
    config = PipelineConfig(output_dir=tmp_path, fmt="json", provider="openai", delay=0)
    result = run_pipeline(
        [classify_target("https://www.instagram.com/reel/HASDUR1/")],
        config,
        download_fn=fake_download,
        transcribe_fn=transcribe,
        sleep_fn=lambda s: None,
        log=lambda *_: None,
    )
    assert calls == []
    assert result.records[0].metadata.duration == 12.0


def test_pipeline_comment_failure_is_not_fatal(tmp_path: Path):
    from reels_transcriber.comments import CommentsError

    def transcribe(audio_path, provider, model, language):
        return FakeTranscript(text="fala o gancho e pede para comentar")

    def boom(shortcode, max_comments=50, cookies=None):
        raise CommentsError("O Instagram pediu login para ler comentários.")

    config = PipelineConfig(
        output_dir=tmp_path,
        fmt="both",
        provider="openai",
        delay=0,
        fetch_comments=True,
        max_comments=10,
    )
    result = run_pipeline(
        [classify_target("https://www.instagram.com/reel/COMM111/")],
        config,
        download_fn=fake_download,
        transcribe_fn=transcribe,
        fetch_comments_fn=boom,
        sleep_fn=lambda s: None,
        log=lambda *_: None,
    )
    assert [item.status for item in result.items] == ["ok"]
    record = result.records[0]
    assert record.comments == []
    assert "login" in (record.comments_error or "")
    payload = json.loads((tmp_path / "COMM111" / "COMM111.json").read_text(encoding="utf-8"))
    assert payload["comments_error"]
    assert payload["analytics"]["keywords"]
    markdown = (tmp_path / "COMM111" / "COMM111.md").read_text(encoding="utf-8")
    assert "## Análise de texto e sentimento" in markdown
    assert "Não foi possível coletar comentários" in markdown
    digest_md = next(tmp_path.glob("digest-*.md")).read_text(encoding="utf-8")
    assert "Análise de texto e sentimento" in digest_md


def test_pipeline_passes_extracted_frames_to_analyze_llm(tmp_path: Path):
    captured = {}

    def transcribe(audio_path, provider, model, language):
        return FakeTranscript(text="fala curta")

    def extract(media_path, destination_dir, duration=None, max_frames=4):
        dest = Path(destination_dir)
        dest.mkdir(parents=True, exist_ok=True)
        frame = dest / "frame_01.jpg"
        frame.write_bytes(b"jpg-bytes")
        return [frame]

    def analyze(**kwargs):
        captured.update(kwargs)
        return {
            "keywords": [{"term": "fala", "count": 1}],
            "llm": {
                "hook_analysis": "gancho",
                "visual_hook": "abre no rosto",
                "on_screen_text": "ASSISTA",
                "pacing_notes": "lento",
            },
        }

    config = PipelineConfig(
        output_dir=tmp_path,
        fmt="both",
        provider="openai",
        delay=0,
        extract_frames=True,
        analyze_llm=True,
    )
    result = run_pipeline(
        [classify_target("https://www.instagram.com/reel/VISION1/")],
        config,
        download_fn=fake_download,
        transcribe_fn=transcribe,
        extract_frames_fn=extract,
        analyze_fn=analyze,
        sleep_fn=lambda s: None,
        log=lambda *_: None,
    )
    assert [item.status for item in result.items] == ["ok"]
    assert captured["analyze_llm"] is True
    assert captured["frames"]
    assert captured["frames"][0].endswith("frame_01.jpg")
    markdown = (tmp_path / "VISION1" / "VISION1.md").read_text(encoding="utf-8")
    assert "Gancho visual: abre no rosto" in markdown
    assert "Texto na tela: ASSISTA" in markdown
    payload = json.loads((tmp_path / "VISION1" / "VISION1.json").read_text(encoding="utf-8"))
    assert payload["analytics"]["llm"]["pacing_notes"] == "lento"


def test_pipeline_writes_analytics_without_fetching_comments(tmp_path: Path):
    def transcribe(audio_path, provider, model, language):
        return FakeTranscript(text="salva esse reel e comenta QUERO agora")

    config = PipelineConfig(output_dir=tmp_path, fmt="both", provider="openai", delay=0)
    result = run_pipeline(
        [classify_target("https://www.instagram.com/reel/ANALYT1/")],
        config,
        download_fn=fake_download,
        transcribe_fn=transcribe,
        sleep_fn=lambda s: None,
        log=lambda *_: None,
    )
    analytics = result.records[0].analytics
    assert analytics["keywords"]
    assert "comenta" in analytics["cta_triggers"]
    payload = json.loads((tmp_path / "ANALYT1" / "ANALYT1.json").read_text(encoding="utf-8"))
    assert payload["comments"] == []
    assert payload["analytics"]["cta_triggers"]


def test_pipeline_writes_fetched_comments_and_questions(tmp_path: Path):
    from reels_transcriber.models import ReelComment

    def transcribe(audio_path, provider, model, language):
        return FakeTranscript(text="tutorial rápido de gancho")

    def fetch(shortcode, max_comments=50, cookies=None):
        assert shortcode == "COMM222"
        assert max_comments == 5
        return [
            ReelComment(text="amei demais", author="fã", likes=30),
            ReelComment(text="como eu começo?", author="novo", likes=9),
        ]

    config = PipelineConfig(
        output_dir=tmp_path,
        fmt="both",
        provider="openai",
        delay=0,
        fetch_comments=True,
        max_comments=5,
    )
    result = run_pipeline(
        [classify_target("https://www.instagram.com/reel/COMM222/")],
        config,
        download_fn=fake_download,
        transcribe_fn=transcribe,
        fetch_comments_fn=fetch,
        sleep_fn=lambda s: None,
        log=lambda *_: None,
    )
    record = result.records[0]
    assert record.comments_error is None
    assert len(record.comments) == 2
    assert record.analytics["audience_questions"][0]["author"] == "novo"
    markdown = (tmp_path / "COMM222" / "COMM222.md").read_text(encoding="utf-8")
    assert "## Comentários em destaque" in markdown
    assert "como eu começo?" in markdown
    digest_json = json.loads(next(tmp_path.glob("digest-*.json")).read_text(encoding="utf-8"))
    assert digest_json["items"][0]["comments"][0]["author"] == "fã"


def test_pipeline_workers_keeps_scraping_serial_and_transcribes_in_parallel(tmp_path: Path):
    import threading
    import time

    from reels_transcriber.cli import main as cli_main
    from reels_transcriber.store import connect_db

    assert cli_main(["--workers", "0", "https://www.instagram.com/reel/W1/"]) == 2

    lock = threading.Lock()
    scrape_active = 0
    max_scrape = 0
    transcribe_active = 0
    max_transcribe = 0
    barrier = threading.Barrier(2, timeout=2.0)

    def download(url, workdir, cookies_file=None):
        nonlocal scrape_active, max_scrape
        with lock:
            scrape_active += 1
            max_scrape = max(max_scrape, scrape_active)
        time.sleep(0.02)
        result = fake_download(url, workdir, cookies_file)
        with lock:
            scrape_active -= 1
        return result

    def fetch(shortcode, max_comments=50, cookies=None):
        nonlocal scrape_active, max_scrape
        with lock:
            scrape_active += 1
            max_scrape = max(max_scrape, scrape_active)
        time.sleep(0.01)
        with lock:
            scrape_active -= 1
        return []

    def transcribe(audio_path, provider, model, language):
        nonlocal transcribe_active, max_transcribe
        with lock:
            transcribe_active += 1
            max_transcribe = max(max_transcribe, transcribe_active)
        try:
            barrier.wait()
        except threading.BrokenBarrierError:
            pass
        time.sleep(0.02)
        with lock:
            transcribe_active -= 1
        return FakeTranscript(text=f"texto {audio_path.parent.name}")

    targets = [
        classify_target("https://www.instagram.com/reel/WORK001/"),
        classify_target("https://www.instagram.com/reel/WORK002/"),
        classify_target("https://www.instagram.com/reel/WORK003/"),
    ]
    res = run_pipeline(
        targets,
        PipelineConfig(output_dir=tmp_path, delay=0, fetch_comments=True, workers=3),
        download_fn=download,
        fetch_comments_fn=fetch,
        transcribe_fn=transcribe,
        sleep_fn=lambda _s: None,
        log=lambda _m: None,
    )
    assert [item.shortcode for item in res.items] == ["WORK001", "WORK002", "WORK003"]
    assert all(item.status == "ok" for item in res.items)
    assert max_scrape == 1
    assert max_transcribe >= 2
    with connect_db(tmp_path / "reels.db") as conn:
        rows = [r[0] for r in conn.execute("SELECT shortcode FROM reels ORDER BY shortcode")]
    assert rows == ["WORK001", "WORK002", "WORK003"]
