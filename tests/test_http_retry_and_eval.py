import json
import shutil
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest

from reels_transcriber.http import HttpError, post_json
from reels_transcriber.output import write_index
from reels_transcriber.pipeline import PipelineConfig, run_pipeline
from reels_transcriber.urls import classify_target
from tests.conftest import FakeTranscript, fake_download


class _FakeResp:
    def __init__(self, payload: dict):
        self._payload = payload

    def read(self):
        return json.dumps(self._payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_http_retries_on_transient_network_and_502(monkeypatch):
    calls = {"n": 0}

    def fake_urlopen(request, timeout=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionResetError("reset by peer")
        if calls["n"] == 2:
            raise HTTPError(request.full_url, 502, "bad gateway", {}, None)
        return _FakeResp({"ok": True})

    monkeypatch.setattr("reels_transcriber.http.urlopen", fake_urlopen)
    monkeypatch.setattr("reels_transcriber.http.time.sleep", lambda s: None)
    data = post_json("https://api.example.com/v1", {"a": 1}, headers={}, max_retries=2, backoff=0)
    assert data == {"ok": True}
    assert calls["n"] == 3


def test_http_does_not_retry_on_400(monkeypatch):
    calls = {"n": 0}

    def fake_urlopen(request, timeout=None):
        calls["n"] += 1
        raise HTTPError(request.full_url, 400, "bad request", {}, None)

    monkeypatch.setattr("reels_transcriber.http.urlopen", fake_urlopen)
    monkeypatch.setattr("reels_transcriber.http.time.sleep", lambda s: None)
    with pytest.raises(HttpError) as exc_info:
        post_json("https://api.example.com/v1", {"a": 1}, headers={}, max_retries=2, backoff=0)
    assert exc_info.value.status == 400
    assert calls["n"] == 1


def test_pipeline_writes_run_metrics_to_index(tmp_path: Path):
    def transcribe(audio_path, provider, model, language):
        return FakeTranscript(text="conteudo de teste")

    config = PipelineConfig(output_dir=tmp_path, fmt="both", provider="openai", delay=0)
    result = run_pipeline(
        [classify_target("https://www.instagram.com/reel/METR01/")],
        config,
        download_fn=fake_download,
        transcribe_fn=transcribe,
        sleep_fn=lambda s: None,
        log=lambda *_: None,
    )
    index_data = json.loads(Path(result.index_path).read_text(encoding="utf-8"))
    assert "run_metrics" in index_data
    assert index_data["run_metrics"]["reels_ok"] == 1
    assert index_data["run_metrics"]["reels_attempted"] == 1
    assert index_data["run_metrics"]["stage_success_rates"]["pipeline_ok"] == 1.0


def test_synthetic_benchmark_passes_quality_gate():
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import eval_synthetic

    report = eval_synthetic.run_benchmark()
    failures = eval_synthetic.check_thresholds(report)
    assert failures == [], f"Quality gate failures: {failures}"
    if shutil.which("ffmpeg"):
        assert report["ffmpeg"]["available"] is True
        assert report["ffmpeg"]["detected_cuts"]
