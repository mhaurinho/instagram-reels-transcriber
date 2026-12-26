import json
from pathlib import Path

import pytest

from reels_transcriber.transcribe import (
    DEFAULT_OPENAI_MODEL,
    TranscriptionError,
    default_model_for,
    resolve_provider,
    transcribe_groq,
    transcribe_local,
    transcribe_openai,
)


class FakeResponse:
    def __init__(self, payload: dict):
        self._payload = payload
        self.status = 200

    def read(self):
        return json.dumps(self._payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_auto_prefers_groq_then_openai_then_local(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr("reels_transcriber.transcribe.faster_whisper_available", lambda: False)
    with pytest.raises(TranscriptionError):
        resolve_provider("auto")

    monkeypatch.setattr("reels_transcriber.transcribe.faster_whisper_available", lambda: True)
    assert resolve_provider("auto") == "local"

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    assert resolve_provider("auto") == "openai"

    monkeypatch.setenv("GROQ_API_KEY", "gsk-test")
    assert resolve_provider("auto") == "groq"


def test_openai_mocked_http(monkeypatch, tmp_path: Path):
    audio = tmp_path / "audio.mp3"
    audio.write_bytes(b"ID3fake")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")

    def fake_urlopen(request, timeout=None):
        assert "api.openai.com" in request.full_url
        assert request.get_header("Authorization") == "Bearer sk-test"
        return FakeResponse({"text": "transcricao openai", "language": "pt"})

    monkeypatch.setattr("reels_transcriber.http.urlopen", fake_urlopen)
    result = transcribe_openai(audio, model="gpt-transcribe", language="pt")
    assert result.text == "transcricao openai"
    assert result.provider == "openai"
    assert result.model == "gpt-transcribe"


def test_openai_default_model_is_gpt_transcribe(monkeypatch):
    monkeypatch.delenv("OPENAI_WHISPER_MODEL", raising=False)
    assert DEFAULT_OPENAI_MODEL == "gpt-transcribe"
    assert default_model_for("openai") == "gpt-transcribe"


def test_openai_model_override_via_env_and_flag(monkeypatch):
    monkeypatch.setenv("OPENAI_WHISPER_MODEL", "whisper-1")
    assert default_model_for("openai") == "whisper-1"
    assert default_model_for("openai", override="gpt-4o-mini-transcribe") == "gpt-4o-mini-transcribe"


def test_openai_gpt_transcribe_sends_languages_array(monkeypatch, tmp_path: Path):
    audio = tmp_path / "audio.mp3"
    audio.write_bytes(b"ID3fake")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    captured = {}

    def fake_urlopen(request, timeout=None):
        captured["body"] = request.data.decode("utf-8", errors="replace")
        return FakeResponse({"text": "ola", "languages": [{"code": "pt"}]})

    monkeypatch.setattr("reels_transcriber.http.urlopen", fake_urlopen)
    result = transcribe_openai(audio, model="gpt-transcribe", language="pt")
    assert 'name="languages[]"' in captured["body"]
    assert 'name="language"' not in captured["body"]
    assert result.language == "pt"


def test_openai_gpt_transcribe_reads_detected_languages(monkeypatch, tmp_path: Path):
    audio = tmp_path / "audio.mp3"
    audio.write_bytes(b"ID3fake")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")

    def fake_urlopen(request, timeout=None):
        return FakeResponse({"text": "ola", "languages": [{"code": "pt"}]})

    monkeypatch.setattr("reels_transcriber.http.urlopen", fake_urlopen)
    result = transcribe_openai(audio, model="gpt-transcribe")
    assert result.language == "pt"


def test_openai_legacy_whisper_keeps_language_field(monkeypatch, tmp_path: Path):
    audio = tmp_path / "audio.mp3"
    audio.write_bytes(b"ID3fake")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    captured = {}

    def fake_urlopen(request, timeout=None):
        captured["body"] = request.data.decode("utf-8", errors="replace")
        return FakeResponse({"text": "ola", "language": "pt"})

    monkeypatch.setattr("reels_transcriber.http.urlopen", fake_urlopen)
    result = transcribe_openai(audio, model="whisper-1", language="pt")
    assert 'name="language"' in captured["body"]
    assert 'name="languages[]"' not in captured["body"]
    assert result.model == "whisper-1"


def test_groq_mocked_http(monkeypatch, tmp_path: Path):
    audio = tmp_path / "audio.mp3"
    audio.write_bytes(b"ID3fake")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test")

    def fake_urlopen(request, timeout=None):
        assert "api.groq.com" in request.full_url
        assert request.get_header("Authorization") == "Bearer gsk-test"
        return FakeResponse({"text": "transcricao groq"})

    monkeypatch.setattr("reels_transcriber.http.urlopen", fake_urlopen)
    result = transcribe_groq(audio, model="whisper-large-v3")
    assert result.text == "transcricao groq"
    assert result.provider == "groq"


def test_local_mocked_faster_whisper(monkeypatch, tmp_path: Path):
    audio = tmp_path / "audio.mp3"
    audio.write_bytes(b"ID3fake")

    class Segment:
        def __init__(self, text):
            self.text = text

    class Info:
        language = "pt"

    init_calls = []
    transcribe_kwargs = []

    class FakeModel:
        def __init__(self, model, device=None, compute_type=None):
            init_calls.append((model, device, compute_type))
            self.model = model

        def transcribe(self, path, **kwargs):
            transcribe_kwargs.append(kwargs)
            return [Segment(" ola "), Segment("local ")], Info()

    fake_module = type("faster_whisper", (), {"WhisperModel": FakeModel})
    monkeypatch.setitem(__import__("sys").modules, "faster_whisper", fake_module)
    result = transcribe_local(audio, model="base")
    result2 = transcribe_local(audio, model="base")
    assert result.text == "ola local"
    assert result2.text == "ola local"
    assert result.provider == "local"
    assert result.language == "pt"
    assert len(init_calls) == 1
    assert transcribe_kwargs[0]["vad_filter"] is True
    assert transcribe_kwargs[0]["condition_on_previous_text"] is False


def test_author_prefers_handle_over_numeric_id():
    from reels_transcriber.download import metadata_from_ytdlp

    meta = metadata_from_ytdlp(
        {"id": "ABC", "uploader_id": "1375376475", "channel": "whynotstitching", "uploader": "Anastasia"},
        fallback_url="https://www.instagram.com/reel/ABC/",
    )
    assert meta.author == "whynotstitching"
