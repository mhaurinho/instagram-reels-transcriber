"""Regression tests for PR #25 hardening fixes (BOM, Retry-After, timeouts, reply warnings, doctor)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from urllib.error import HTTPError

import pytest

from reels_transcriber.comments import fetch_reel_comments
from reels_transcriber.cookies import load_cookies
from reels_transcriber.doctor import run_doctor
from reels_transcriber.download import DownloadError, _extract_info_cli
from reels_transcriber.frames import FrameExtractionError, detect_leading_silence, extract_frames, probe_duration
from reels_transcriber.http import encode_multipart, post_json


def test_load_cookies_json_with_utf8_bom(tmp_path: Path) -> None:
    cookie_file = tmp_path / "cookies.json"
    cookie_file.write_bytes(
        b'\xef\xbb\xbf[{"name":"sessionid","value":"fake","domain":".instagram.com","path":"/","secure":true}]'
    )
    cookies = load_cookies(cookie_file)
    assert len(cookies) == 1
    assert cookies[0].name == "sessionid"


def test_http_429_respects_retry_after_header_and_caps(monkeypatch) -> None:
    sleeps: list[float] = []
    calls = {"n": 0}

    def fake_urlopen(request, timeout=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise HTTPError(request.full_url, 429, "too many", {"Retry-After": "4"}, None)
        if calls["n"] == 2:
            raise HTTPError(request.full_url, 429, "too many", {"Retry-After": "999"}, None)

        class _Ok:
            def read(self):
                return b'{"ok": true}'

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        return _Ok()

    monkeypatch.setattr("reels_transcriber.http.urlopen", fake_urlopen)
    monkeypatch.setattr("reels_transcriber.http.time.sleep", sleeps.append)
    assert post_json("https://api.example.com/v1", {}, headers={}, max_retries=2, backoff=0.5) == {"ok": True}
    assert sleeps == [4.0, 30.0]


def test_encode_multipart_sanitizes_filename() -> None:
    body, _ctype = encode_multipart({}, {"file": ('evil"\r\n.mp3', b"abc", "audio/mpeg")})
    assert b'filename="evil_.mp3"' in body
    assert b'evil"\r\n.mp3' not in body


def test_download_cli_passes_no_playlist_and_handles_timeout(monkeypatch, tmp_path: Path) -> None:
    seen = {}

    def fake_run(command, **kwargs):
        seen["cmd"] = command
        seen["timeout"] = kwargs.get("timeout")
        raise subprocess.TimeoutExpired(command, kwargs.get("timeout") or 120)

    monkeypatch.setattr("reels_transcriber.download.which_or_none", lambda name: "/usr/bin/yt-dlp")
    monkeypatch.setattr("reels_transcriber.download.subprocess.run", fake_run)
    with pytest.raises(DownloadError, match="tempo limite"):
        _extract_info_cli("https://www.instagram.com/reel/ABC/", tmp_path, cookies_file=None, download=False)
    assert "--no-playlist" in seen["cmd"]
    assert seen["timeout"] == 120


def test_frames_timeout_and_full_silence(monkeypatch, tmp_path: Path) -> None:
    media = tmp_path / "v.mp4"
    media.write_bytes(b"fake")
    monkeypatch.setattr("reels_transcriber.frames.shutil.which", lambda name: "/usr/bin/ffmpeg")

    def boom(command, **kwargs):
        raise subprocess.TimeoutExpired(command, 30)

    monkeypatch.setattr("reels_transcriber.frames.subprocess.run", boom)
    assert probe_duration(media) is None
    with pytest.raises(FrameExtractionError, match="tempo limite"):
        extract_frames(media, tmp_path / "frames", duration=10.0, max_frames=1)

    class _SilentRes:
        returncode = 0
        stderr = "[silencedetect @ 0x0] silence_start: 0.0\n"
        stdout = ""

    monkeypatch.setattr("reels_transcriber.frames.subprocess.run", lambda *a, **kw: _SilentRes())
    assert detect_leading_silence(media, duration=7.5) == 7.5


def test_fetch_comments_warns_on_reply_thread_errors(monkeypatch) -> None:
    class _BrokenAnswers:
        def __iter__(self):
            raise RuntimeError("429 on answers")

    class _RawComment:
        text = "oi"
        owner = type("O", (), {"username": "ana"})()
        likes_count = 1
        created_at_utc = None
        answers = _BrokenAnswers()

    class _Post:
        def get_comments(self):
            yield _RawComment()

    class _Loader:
        def __init__(self, **kw):
            self.context = type("Ctx", (), {"_session": type("S", (), {"cookies": []})(), "username": None})()

    fake_mod = type(
        "instaloader",
        (),
        {
            "Instaloader": _Loader,
            "Post": type("Post", (), {"from_shortcode": staticmethod(lambda ctx, sc: _Post())}),
        },
    )
    monkeypatch.setattr("reels_transcriber.comments.instaloader_available", lambda: True)
    monkeypatch.setitem(__import__("sys").modules, "instaloader", fake_mod)
    warnings: list[str] = []
    comments = fetch_reel_comments("SC99", fetch_replies=True, on_warning=warnings.append)
    assert len(comments) == 1
    assert warnings and "1 thread(s) de resposta" in warnings[0]


def test_doctor_reports_ffprobe_models_and_cookie_filename(monkeypatch, tmp_path: Path) -> None:
    secret_cookie = tmp_path / "cookies.json"
    secret_cookie.write_text('[{"name":"sessionid","value":"SUPER_SECRET_VAL"}]', encoding="utf-8")
    monkeypatch.setenv("IG_COOKIES_FILE", str(secret_cookie))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    monkeypatch.setenv("OPENAI_CHAT_MODEL", "gpt-custom-chat")
    monkeypatch.setenv("OPENAI_WHISPER_MODEL", "gpt-custom-asr")
    _code, report = run_doctor()
    assert "ffprobe" in report
    assert "gpt-custom-chat" in report
    assert "gpt-custom-asr" in report
    assert "cookies.json" in report
    assert "SUPER_SECRET_VAL" not in report
