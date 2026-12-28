"""Tests for the self-contained HTML dashboard exporter."""

from __future__ import annotations

import json
import re
from pathlib import Path

from reels_transcriber.analytics import analyze_creative
from reels_transcriber.cli import main as cli_main
from reels_transcriber.dashboard import build_dashboard_data, export_dashboard
from reels_transcriber.models import ReelComment, ReelMetadata, ReelRecord
from reels_transcriber.pipeline import PipelineConfig, run_pipeline
from reels_transcriber.store import default_db_path, save_record_to_db
from reels_transcriber.urls import Target


def _make_record(
    shortcode: str,
    author: str,
    likes: int,
    comment_count: int,
    transcript: str,
    comments: list[ReelComment],
    captured_at: str,
    media_metrics: dict | None = None,
) -> ReelRecord:
    analytics = analyze_creative(
        caption="Teste gancho com @hub_demo! Comenta QUERO #demo #ai",
        transcript=transcript,
        comments=comments,
        duration=20.0,
        likes=likes,
        comment_count=comment_count,
        media_metrics=media_metrics or {"scene_cuts": 8, "cuts_per_min": 24.0, "first_cut_sec": 1.2, "leading_silence_sec": 0.1, "pacing_label": "fast"},
    )
    if any(c.intent for c in comments):
        counts: dict[str, int] = {}
        for c in comments:
            if c.intent:
                counts[c.intent] = counts.get(c.intent, 0) + 1
        analytics["comment_intents"] = {
            "intent_counts": counts,
            "intent_percents": {k: round(v / len(comments) * 100, 1) for k, v in counts.items()},
            "irony_count": sum(1 for c in comments if c.is_ironic),
        }
    return ReelRecord(
        metadata=ReelMetadata(
            shortcode=shortcode,
            url=f"https://www.instagram.com/reel/{shortcode}/",
            author=author,
            published_at="2026-12-20",
            caption="Teste gancho com @hub_demo! Comenta QUERO #demo #ai",
            likes=likes,
            comments=comment_count,
            duration=20.0,
        ),
        transcript=transcript,
        provider="openai",
        model="gpt-transcribe",
        language="pt",
        transcribed_at=captured_at,
        comments=comments,
        analytics=analytics,
    )


def test_build_dashboard_data_dedup_snapshots_and_escapes_script(tmp_path: Path) -> None:
    db_path = tmp_path / "reels.db"
    c1 = [
        ReelComment(text="Excelente conteúdo! </script><!-- xss -->", author="viewer_01", likes=12, intent="praise", is_ironic=False),
        ReelComment(text="Como funciona isso?", author="viewer_02", likes=5, parent_author="viewer_01", is_reply=True, intent="question", is_ironic=True),
    ]
    c2 = [
        ReelComment(text="Amei demais", author="viewer_01", likes=3, intent="praise", is_ironic=False),
    ]
    r_old = _make_record("R1", "creator_a", 100, 10, "Olá pessoal tudo bem.", c1, "2026-12-20T10:00:00Z")
    # Re-snapshot same shortcode with updated likes and same comments -> should NOT double-count.
    r_new = _make_record("R1", "creator_a", 250, 20, "Olá pessoal tudo bem.", c1, "2026-12-21T10:00:00Z")
    r_other = _make_record("R2", "creator_b", 50, 5, "Outro vídeo rápido de teste.", c2, "2026-12-21T12:00:00Z")

    save_record_to_db(db_path, r_old)
    save_record_to_db(db_path, r_new)
    save_record_to_db(db_path, r_other)

    data = build_dashboard_data(db_path)
    assert data["summary"]["reels_count"] == 2
    assert data["summary"]["creators_count"] == 2
    assert data["summary"]["comments_count"] == 3  # 2 from latest R1 + 1 from R2
    assert data["summary"]["edges_count"] == 5  # latest R1 (mention + comment_on + reply_to) + R2 (mention + comment_on)
    assert data["summary"]["irony_count"] == 1
    assert data["intent_totals"] == {"praise": 2, "question": 1}
    assert len(data["snapshots_series"]) == 1
    assert data["snapshots_series"][0]["shortcode"] == "R1"
    assert [p["likes"] for p in data["snapshots_series"][0]["points"]] == [100, 250]

    out_path = Path(export_dashboard(db_path, tmp_path / "dash"))
    html_text = out_path.read_text(encoding="utf-8")
    assert "</script><!-- xss -->" not in html_text
    assert "\\u003c/script\\u003e\\u003c!-- xss --\\u003e" in html_text
    assert "https://cdn." not in html_text
    assert "googleapis" not in html_text
    assert "Top PageRank Nodes" in html_text
    assert "Cross-Creator Audience" in html_text
    assert "Snapshot Growth Curve" in html_text

    match = re.search(r'<script id="dashboard-data" type="application/json">(.*?)</script>', html_text, re.S)
    assert match is not None
    embedded = json.loads(match.group(1))
    assert embedded["summary"]["reels_count"] == 2
    assert embedded["reels"][0]["shortcode"] == "R1"
    assert embedded["reels"][0]["likes"] == 250
    assert "</script><!-- xss -->" in embedded["reels"][0]["top_comments"][0]["text"]


def test_dashboard_empty_db_renders_cleanly(tmp_path: Path) -> None:
    db_path = tmp_path / "empty.db"
    from reels_transcriber.store import open_db

    open_db(db_path).close()
    out_path = Path(export_dashboard(db_path, tmp_path / "out"))
    html_text = out_path.read_text(encoding="utf-8")
    assert "No social edges yet" in html_text
    assert "Instagram Reels Transcriber" in html_text


def test_cli_export_dashboard_standalone_and_pipeline(tmp_path: Path, capsys) -> None:
    out_dir = tmp_path / "out"
    db_path = default_db_path(out_dir)
    rec = _make_record(
        "ABC123",
        "brand_demo",
        400,
        40,
        "Você já perdeu clientes nos 2 primeiros segundos?",
        [ReelComment(text="Quero testar!", author="viewer_01", likes=9, intent="cta_request", is_ironic=False)],
        "2026-12-22T10:00:00Z",
    )
    save_record_to_db(db_path, rec)

    code = cli_main(["--export-dashboard", "--output-dir", str(out_dir)])
    assert code == 0
    captured = capsys.readouterr()
    assert "Dashboard HTML:" in captured.out
    assert (out_dir / "dashboard.html").is_file()

    # Pipeline flag path
    def fake_download(url, workdir, cookies_file=None):
        audio = workdir / "a.mp3"
        media = workdir / "v.mp4"
        audio.write_bytes(b"a")
        media.write_bytes(b"v")
        return audio, rec.metadata, media

    class FakeTranscript:
        text = rec.transcript
        provider = "openai"
        model = "gpt-transcribe"
        language = "pt"

    pipe_out = tmp_path / "pipe"
    res = run_pipeline(
        [Target(kind="reel", value="ABC123", original="https://www.instagram.com/reel/ABC123/")],
        PipelineConfig(output_dir=pipe_out, export_dashboard=True, write_digest_files=False),
        download_fn=fake_download,
        transcribe_fn=lambda *a, **kw: FakeTranscript(),
        log=lambda _m: None,
    )
    assert res.dashboard_path is not None
    assert Path(res.dashboard_path).is_file()
