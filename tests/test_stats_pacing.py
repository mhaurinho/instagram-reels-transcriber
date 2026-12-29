from pathlib import Path

from reels_transcriber.analytics import analyze_creative
from reels_transcriber.frames import (
    detect_leading_silence,
    detect_scene_cuts,
    scene_frame_timestamps,
)
from reels_transcriber.models import ReelComment, ReelMetadata, ReelRecord
from reels_transcriber.output import render_markdown
from reels_transcriber.sna import compute_sna_report, render_sna_markdown
from reels_transcriber.stats import (
    age_adjusted_velocity,
    compute_pagerank,
    compute_tfidf_terms,
    controversy_index,
    deduplicate_comments,
    robust_outlier_scores,
    speech_wpm,
    wilson_interval,
)
from reels_transcriber.store import save_record_to_db


def test_wilson_interval_and_empty_case():
    small = wilson_interval(2, 2)
    large = wilson_interval(48, 99)
    assert small["lower"] < large["lower"] or small["upper"] == 1.0
    assert small["lower"] < 0.4
    assert 0.38 < large["lower"] < 0.40
    assert wilson_interval(0, 0) == {"proportion": 0.0, "lower": 0.0, "upper": 0.0, "n": 0}


def test_controversy_index_separates_crisis_from_viral_reel():
    nubank = controversy_index(comment_count=101, likes=315, negative_percent=25.8, reply_ratio=0.24)
    natgeo = controversy_index(comment_count=905, likes=309137, negative_percent=6.0, reply_ratio=0.35)
    assert nubank["level"] == "high"
    assert natgeo["level"] == "low"
    assert nubank["score"] > natgeo["score"]


def test_speech_wpm_and_age_velocity():
    text = " ".join(["palavra"] * 30)
    assert speech_wpm(text, 15.0) == 120.0
    assert speech_wpm("", 15.0) is None
    vel = age_adjusted_velocity(
        likes=1200,
        comment_count=120,
        published_at="2026-12-25",
        captured_at="2026-12-26T00:00:00Z",
    )
    assert vel["hours_since_publish"] == 24.0
    assert vel["likes_per_hour"] == 50.0
    assert vel["comments_per_hour"] == 5.0


def test_robust_outlier_scores_per_author():
    items = [
        {"shortcode": "A1", "author": "perfil", "likes": 100},
        {"shortcode": "A2", "author": "perfil", "likes": 110},
        {"shortcode": "A3", "author": "perfil", "likes": 95},
        {"shortcode": "A4", "author": "perfil", "likes": 105},
        {"shortcode": "A5", "author": "perfil", "likes": 2500},
        {"shortcode": "B1", "author": "novo", "likes": 50},
    ]
    results = {row["shortcode"]: row for row in robust_outlier_scores(items)}
    assert results["A5"]["is_outlier"] is True
    assert results["A5"]["lift_vs_median"] >= 20.0
    assert results["A1"]["is_outlier"] is False
    assert results["B1"]["status"] == "insufficient_history"


def test_deduplicate_comments_filters_copied_long_text_only():
    comments = [
        ReelComment(text="Amei demais!", author="a"),
        ReelComment(text="Amei demais!", author="b"),
        ReelComment(text="Esta é uma carta romântica muito linda escrita à mão hoje", author="c"),
        ReelComment(text="Esta é uma carta romântica muito linda escrita à mão hoje!", author="d"),
        ReelComment(text="Comentário totalmente diferente sobre edição e ritmo do vídeo", author="e"),
    ]
    kept, dup_count = deduplicate_comments(comments)
    assert dup_count == 1
    assert len(kept) == 4


def test_tfidf_and_pagerank():
    tfidf = compute_tfidf_terms(
        {
            "R1": ["arctic", "arctic", "snow", "video"],
            "R2": ["banco", "empresa", "video"],
        }
    )
    assert tfidf["R1"][0]["term"] == "arctic"
    assert tfidf["R2"][0]["term"] in {"banco", "empresa"}

    ranked = compute_pagerank([("a", "hub", 2.0), ("b", "hub", 1.0), ("c", "hub", 1.0), ("hub", "a", 1.0)])
    assert ranked[0][0] == "hub"
    assert abs(sum(score for _, score in ranked) - 1.0) < 0.01


def test_scene_cuts_silence_and_smart_timestamps(monkeypatch, tmp_path: Path):
    media = tmp_path / "video.mp4"
    media.write_bytes(b"fake")

    def fake_run(command, check=False, capture_output=True, text=True, timeout=None):
        joined = " ".join(command)
        stderr = ""
        if "showinfo" in joined:
            stderr = "pts_time:1.25 foo\npts_time:3.80 bar\npts_time:7.10 baz\n"
        elif "silencedetect" in joined:
            stderr = "silence_start: 0.0\nsilence_end: 0.45 | silence_duration: 0.45\n"
        return type("Res", (), {"returncode": 0, "stderr": stderr, "stdout": ""})()

    monkeypatch.setattr("reels_transcriber.frames.shutil.which", lambda name: "/usr/bin/ffmpeg")
    monkeypatch.setattr("reels_transcriber.frames.subprocess.run", fake_run)

    scenes = detect_scene_cuts(media, duration=15.0)
    assert scenes["scene_cuts"] == 3
    assert scenes["first_cut_sec"] == 1.25
    assert scenes["cuts_per_min"] == 12.0
    assert scenes["pacing_label"] == "moderate"
    assert detect_leading_silence(media) == 0.45

    stamps = scene_frame_timestamps(15.0, 4, scenes["cut_timestamps"])
    assert len(stamps) == 4
    assert stamps[0] == 0.5
    assert stamps == sorted(stamps)


def test_analyze_creative_markdown_and_sna_include_stats(tmp_path: Path):
    comments = [
        ReelComment(text="App travado e péssimo suporte!", author="u1", likes=5),
        ReelComment(text="Excelente vídeo!", author="u2", likes=2),
    ]
    analytics = analyze_creative(
        caption="Teste de marca #financas",
        transcript=" ".join(["palavra"] * 20),
        comments=comments,
        duration=10.0,
        likes=10,
        comment_count=5,
        published_at="2026-12-25",
        captured_at="2026-12-26T00:00:00Z",
        media_metrics={"scene_cuts": 4, "cuts_per_min": 24.0, "first_cut_sec": 0.9, "pacing_label": "fast", "leading_silence_sec": 0.0},
    )
    assert analytics["stats"]["wpm"] == 120.0
    assert analytics["stats"]["controversy"]["level"] == "high"
    assert analytics["media"]["pacing_label"] == "fast"

    record = ReelRecord(
        metadata=ReelMetadata(
            shortcode="STAT1",
            url="https://www.instagram.com/reel/STAT1/",
            author="marca",
            caption="Teste #financas",
            likes=10,
            comments=5,
            duration=10.0,
        ),
        transcript="palavra " * 20,
        provider="openai",
        model="gpt-transcribe",
        transcribed_at="2026-12-26T00:00:00Z",
        comments=comments,
        analytics=analytics,
    )
    md = render_markdown(record)
    assert "Ritmo medido: 4 cortes (24.0 cortes/min, 1º corte 0.9s, fast) | 120.0 WPM" in md
    assert "Estatística/risco: comments/likes 50.00% | controvérsia" in md

    db_path = tmp_path / "reels.db"
    save_record_to_db(db_path, record)
    report = compute_sna_report(db_path)
    assert report["pagerank_top"]
    assert "STAT1" in report["distinctive_terms_tfidf"]
    assert report["outlier_reels"][0]["shortcode"] == "STAT1"
    sna_md = render_sna_markdown(report)
    assert "## PageRank (nós mais centrais)" in sna_md
    assert "## Termos distintivos por Reel (TF-IDF)" in sna_md
    assert "## Outliers por criador" in sna_md
