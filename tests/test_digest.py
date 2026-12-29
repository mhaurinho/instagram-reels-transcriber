import json
from pathlib import Path

from reels_transcriber.digest import render_digest_json, render_digest_markdown, sort_by_engagement, write_digest
from reels_transcriber.models import ReelMetadata, ReelRecord


def _record(shortcode: str, views: int, likes: int, author: str = "a") -> ReelRecord:
    return ReelRecord(
        metadata=ReelMetadata(
            shortcode=shortcode,
            url=f"https://www.instagram.com/reel/{shortcode}/",
            author=author,
            caption=f"caption {shortcode}",
            views=views,
            likes=likes,
            comments=1,
        ),
        transcript=f"transcript {shortcode}",
        provider="openai",
        model="gpt-transcribe",
        language="pt",
    )


def test_digest_sorts_by_engagement():
    low = _record("LOW111", 10, 100)
    high = _record("HIGH22", 9000, 10)
    ranked = sort_by_engagement([low, high])
    assert [item.metadata.shortcode for item in ranked] == ["HIGH22", "LOW111"]


def test_digest_markdown_and_json_include_caption_and_transcript():
    records = [_record("HIGH22", 9000, 10, "ref")]
    markdown = render_digest_markdown(records, generated_at="2026-12-26T12:00:00Z")
    assert "Digest de Reels" in markdown
    assert "@ref" in markdown
    assert "caption HIGH22" in markdown
    assert "transcript HIGH22" in markdown
    payload = json.loads(render_digest_json(records, generated_at="2026-12-26T12:00:00Z"))
    assert payload["purpose"] == "content-ideas"
    assert payload["items"][0]["shortcode"] == "HIGH22"


def test_write_digest_files(tmp_path: Path):
    files = write_digest(tmp_path, [_record("HIGH22", 9000, 10)], day="2026-12-26")
    assert Path(files["markdown"]).name == "digest-2026-12-26.md"
    assert Path(files["json"]).is_file()


def test_digest_includes_executive_batch_summary():
    r1 = _record("SUM1", 0, 120, "c1")
    r1.metadata.comments = 20
    r1.analytics = {
        "hashtags": ["#reels", "#growth"],
        "cta_triggers": ["comenta"],
        "sentiment": {"overall_label": "positive"},
        "comment_intents": {"intent_counts": {"praise": 3, "support_complaint": 2}, "irony_count": 1},
        "media": {"cuts_per_min": 24.0, "first_cut_sec": 1.2},
        "stats": {"controversy": {"score": 72.5}},
    }
    r2 = _record("SUM2", 0, 80, "c2")
    r2.metadata.comments = 5
    r2.analytics = {
        "hashtags": ["#reels"],
        "cta_triggers": ["salva"],
        "sentiment": {"overall_label": "neutral"},
        "media": {"cuts_per_min": 12.0, "first_cut_sec": 2.8},
        "stats": {"controversy": {"score": 18.0}},
    }
    md = render_digest_markdown([r1, r2], generated_at="2026-12-29T12:00:00Z")
    assert "## Resumo do lote" in md
    assert "200 likes, 25 comentários" in md
    assert "#reels (2)" in md
    assert "comenta (1)" in md
    assert "support_complaint=2" in md
    assert "irônicos: 1" in md
    assert "média 18.0 cortes/min" in md
    assert "1º corte médio 2.0s" in md
    assert "`SUM1` (@c1, 72.5/100)" in md

    payload = json.loads(render_digest_json([r1, r2], generated_at="2026-12-29T12:00:00Z"))
    assert payload["summary"]["total_likes"] == 200
    assert payload["summary"]["top_controversy"]["shortcode"] == "SUM1"
