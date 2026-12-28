from pathlib import Path

from reels_transcriber.models import ReelRecord
from reels_transcriber.output import (
    already_transcribed,
    is_processed,
    load_processed,
    mark_processed,
    save_processed,
    write_record,
)


def test_processed_index_tracks_shortcodes(tmp_path: Path, sample_metadata):
    record = ReelRecord(
        metadata=sample_metadata,
        transcript="texto longo o bastante para o registro",
        provider="openai",
        model="gpt-transcribe",
    )
    write_record(tmp_path, record, "both")
    processed = load_processed(tmp_path)
    mark_processed(processed, record)
    save_processed(tmp_path, processed)

    reloaded = load_processed(tmp_path)
    assert is_processed(reloaded, sample_metadata.shortcode) is True
    assert already_transcribed(tmp_path, sample_metadata.shortcode, "md") is True
    assert already_transcribed(tmp_path, sample_metadata.shortcode, "json") is True
