import json
from pathlib import Path

from reels_transcriber.models import ReelRecord
from reels_transcriber.output import (
    already_transcribed,
    render_json,
    render_markdown,
    write_record,
)


def test_markdown_contains_frontmatter_caption_and_transcript(sample_metadata):
    record = ReelRecord(
        metadata=sample_metadata,
        transcript="Texto falado no reel",
        provider="openai",
        model="gpt-transcribe",
        language="pt",
        frames=["output/ABC123xyz/frames/frame_01.jpg"],
    )
    markdown = render_markdown(record)
    assert markdown.startswith("---\n")
    assert "shortcode: ABC123xyz" in markdown
    assert "provider: openai" in markdown
    assert "## Caption" in markdown
    assert "Gancho forte no primeiro segundo" in markdown
    assert "## Transcript" in markdown
    assert "Texto falado no reel" in markdown
    assert "## Frames" in markdown
    assert "frames/frame_01.jpg" in markdown
    assert "![ABC123xyz frame](frames/frame_01.jpg)" in markdown


def test_json_contains_metrics_and_frames(sample_metadata):
    record = ReelRecord(
        metadata=sample_metadata,
        transcript="oi",
        provider="groq",
        model="whisper-large-v3",
        language="pt",
        frames=["frames/frame_01.jpg"],
    )
    payload = json.loads(render_json(record))
    assert payload["views"] == 15000
    assert payload["likes"] == 900
    assert payload["comment_count"] == 40
    assert payload["comments"] == []
    assert payload["transcript"] == "oi"
    assert payload["frames"] == ["frames/frame_01.jpg"]
    assert payload["transcript_is_short"] is True


def test_yaml_escape_quotes_numeric_and_leading_dash():
    from reels_transcriber.output import yaml_escape

    assert yaml_escape("123456") == '"123456"'
    assert yaml_escape("-flag") == '"-flag"'
    assert yaml_escape("ABC123") == "ABC123"


def test_markdown_and_json_include_visual_llm_fields(sample_metadata):
    record = ReelRecord(
        metadata=sample_metadata,
        transcript="Texto falado no reel",
        provider="openai",
        model="whisper-1",
        language="pt",
        analytics={
            "keywords": [{"term": "gancho", "count": 1}],
            "llm": {
                "hook_analysis": "abre com pergunta",
                "visual_hook": "close no produto nos 2 primeiros segundos",
                "on_screen_text": "OFERTA RELÂMPAGO",
                "pacing_notes": "cortes a cada 1s",
                "audience_sentiment_summary": "positivo",
                "top_objections": ["preço"],
                "creative_angles": ["tutorial"],
            },
        },
    )
    markdown = render_markdown(record)
    assert "Gancho visual: close no produto nos 2 primeiros segundos" in markdown
    assert "Texto na tela: OFERTA RELÂMPAGO" in markdown
    assert "Ritmo: cortes a cada 1s" in markdown
    payload = json.loads(render_json(record))
    assert payload["analytics"]["llm"]["visual_hook"] == "close no produto nos 2 primeiros segundos"
    assert payload["analytics"]["llm"]["on_screen_text"] == "OFERTA RELÂMPAGO"
    assert payload["analytics"]["llm"]["pacing_notes"] == "cortes a cada 1s"


def test_write_record_and_resume_skip(tmp_path: Path, sample_metadata):
    record = ReelRecord(
        metadata=sample_metadata,
        transcript="conteudo suficiente para nao ser curto demais",
        provider="local",
        model="base",
        language="pt",
    )
    written = write_record(tmp_path, record, "both")
    assert Path(written["markdown"]).is_file()
    assert Path(written["json"]).is_file()
    assert already_transcribed(tmp_path, sample_metadata.shortcode, "both") is True
    assert already_transcribed(tmp_path, "OUTRO", "both") is False
