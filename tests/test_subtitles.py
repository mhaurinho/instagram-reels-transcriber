"""Tests for SRT/VTT subtitle rendering, provider timestamps, and spoken_hook_at_cut."""

from __future__ import annotations

import json
from pathlib import Path

from reels_transcriber.models import TranscriptResult, TranscriptSegment
from reels_transcriber.pipeline import PipelineConfig, run_pipeline
from reels_transcriber.subtitles import (
    format_srt_timestamp,
    format_vtt_timestamp,
    render_srt,
    render_vtt,
    spoken_hook_at_cut,
)
from reels_transcriber.transcribe import transcribe_groq, transcribe_local, transcribe_openai
from reels_transcriber.urls import classify_target
from tests.conftest import fake_download


class _FakeResponse:
    def __init__(self, payload: dict):
        self._payload = payload
        self.status = 200

    def read(self):
        return json.dumps(self._payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_format_and_render_srt_vtt() -> None:
    assert format_srt_timestamp(3661.25) == "01:01:01,250"
    assert format_vtt_timestamp(3661.25) == "01:01:01.250"
    segs = [
        TranscriptSegment(start=0.0, end=1.8, text="  Pare tudo agora. "),
        TranscriptSegment(start=1.8, end=4.2, text="Olha esse gancho."),
        TranscriptSegment(start=4.2, end=4.5, text="   "),
    ]
    srt = render_srt(segs)
    vtt = render_vtt(segs)
    assert "1\n00:00:00,000 --> 00:00:01,800\nPare tudo agora." in srt
    assert "2\n00:00:01,800 --> 00:00:04,200\nOlha esse gancho." in srt
    assert vtt.startswith("WEBVTT\n\n00:00:00.000 --> 00:00:01.800\nPare tudo agora.")


def test_spoken_hook_at_cut_and_fallback() -> None:
    segs = [
        TranscriptSegment(start=0.0, end=1.1, text="Você já reparou"),
        TranscriptSegment(start=1.1, end=2.5, text="nesse erro comum?"),
        TranscriptSegment(start=3.4, end=5.0, text="Depois eu explico."),
    ]
    cut_hook = spoken_hook_at_cut(segs, 1.5)
    assert cut_hook is not None
    assert cut_hook["anchor"] == "first_cut"
    assert cut_hook["text"] == "Você já reparou nesse erro comum?"

    fallback = spoken_hook_at_cut(segs, None)
    assert fallback is not None
    assert fallback["anchor"] == "opening_window"
    assert "Depois eu explico." not in fallback["text"]


def test_providers_verbose_json_only_when_supported(monkeypatch, tmp_path: Path) -> None:
    audio = tmp_path / "audio.mp3"
    audio.write_bytes(b"ID3fake")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    seen_bodies: list[str] = []

    def fake_urlopen(request, timeout=None):
        seen_bodies.append(request.data.decode("utf-8", errors="replace"))
        return _FakeResponse(
            {
                "text": "Olá mundo",
                "language": "pt",
                "segments": [{"start": 0.0, "end": 1.2, "text": " Olá mundo "}],
            }
        )

    monkeypatch.setattr("reels_transcriber.http.urlopen", fake_urlopen)

    groq_res = transcribe_groq(audio, model="whisper-large-v3", timestamps=True)
    assert "verbose_json" in seen_bodies[-1]
    assert len(groq_res.segments) == 1
    assert groq_res.segments[0].text == "Olá mundo"

    # gpt-transcribe MUST stay on json (verbose_json returns HTTP 400 on OpenAI)
    transcribe_openai(audio, model="gpt-transcribe", timestamps=True)
    assert "verbose_json" not in seen_bodies[-1]

    # Legacy whisper-1 accepts verbose_json
    w1_res = transcribe_openai(audio, model="whisper-1", timestamps=True)
    assert "verbose_json" in seen_bodies[-1]
    assert len(w1_res.segments) == 1


def test_local_captures_segment_timestamps(monkeypatch, tmp_path: Path) -> None:
    audio = tmp_path / "audio.mp3"
    audio.write_bytes(b"ID3fake")

    class Seg:
        def __init__(self, start, end, text):
            self.start = start
            self.end = end
            self.text = text

    class Info:
        language = "pt"

    class FakeModel:
        def __init__(self, *a, **kw):
            pass

        def transcribe(self, path, **kw):
            return [Seg(0.2, 1.4, "Oi"), Seg(1.4, 3.0, "tudo bem")], Info()

    monkeypatch.setitem(__import__("sys").modules, "faster_whisper", type("fw", (), {"WhisperModel": FakeModel}))
    res = transcribe_local(audio, model="base", timestamps=True)
    assert len(res.segments) == 2
    assert res.segments[0].start == 0.2
    assert res.segments[1].end == 3.0


def test_pipeline_writes_srt_vtt_and_spoken_hook_markdown(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        "reels_transcriber.pipeline.analyze_media_pacing",
        lambda *a, **kw: {"scene_cuts": 4, "cuts_per_min": 20.0, "first_cut_sec": 1.6, "pacing_label": "moderate"},
    )

    def fake_transcribe(audio_path, provider, model, language):
        return TranscriptResult(
            text="Pare agora. Veja esse corte.",
            provider="groq",
            model="whisper-large-v3",
            language="pt",
            segments=[
                TranscriptSegment(start=0.0, end=1.4, text="Pare agora."),
                TranscriptSegment(start=1.8, end=3.5, text="Veja esse corte."),
            ],
        )

    res = run_pipeline(
        [classify_target("https://www.instagram.com/reel/SUB001/")],
        PipelineConfig(output_dir=tmp_path, subtitles=True, delay=0),
        download_fn=fake_download,
        transcribe_fn=fake_transcribe,
        sleep_fn=lambda _s: None,
        log=lambda _m: None,
    )
    assert [item.status for item in res.items] == ["ok"]
    srt = tmp_path / "SUB001" / "SUB001.srt"
    vtt = tmp_path / "SUB001" / "SUB001.vtt"
    assert srt.is_file() and vtt.is_file()
    md = (tmp_path / "SUB001" / "SUB001.md").read_text(encoding="utf-8")
    assert 'Gancho falado até 1.6s (first_cut): "Pare agora."' in md
    payload = json.loads((tmp_path / "SUB001" / "SUB001.json").read_text(encoding="utf-8"))
    assert len(payload["segments"]) == 2
    assert payload["analytics"]["spoken_at_first_cut"]["text"] == "Pare agora."
