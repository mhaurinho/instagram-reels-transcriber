from __future__ import annotations

from pathlib import Path

import pytest

from reels_transcriber.models import ReelMetadata, TranscriptResult


@pytest.fixture
def sample_metadata() -> ReelMetadata:
    return ReelMetadata(
        shortcode="ABC123xyz",
        url="https://www.instagram.com/reel/ABC123xyz/",
        author="criador",
        published_at="2026-12-01",
        caption="Gancho forte no primeiro segundo",
        views=15000,
        likes=900,
        comments=40,
        duration=18.5,
        title="Reel de exemplo",
    )


@pytest.fixture
def netscape_cookies(tmp_path: Path) -> Path:
    path = tmp_path / "cookies.txt"
    path.write_text(
        "\n".join(
            [
                "# Netscape HTTP Cookie File",
                ".instagram.com\tTRUE\t/\tTRUE\t1893456000\tsessionid\tfake-session",
                ".instagram.com\tTRUE\t/\tTRUE\t1893456000\tcsrftoken\tfake-csrf",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    return path


@pytest.fixture
def json_cookies(tmp_path: Path) -> Path:
    path = tmp_path / "cookies.json"
    path.write_text(
        """
        [
          {
            "name": "sessionid",
            "value": "fake-session",
            "domain": ".instagram.com",
            "path": "/",
            "secure": true,
            "httpOnly": true,
            "expirationDate": 1893456000
          },
          {
            "name": "csrftoken",
            "value": "fake-csrf",
            "domain": ".instagram.com",
            "path": "/",
            "secure": true,
            "httpOnly": false
          }
        ]
        """,
        encoding="utf-8",
    )
    return path


class FakeTranscript:
    def __init__(self, text: str = "ola mundo da transcricao", provider: str = "openai"):
        self.text = text
        self.provider = provider
        self.model = "gpt-transcribe"
        self.language = "pt"


def fake_download(url: str, workdir: Path, cookies_file=None):
    media = workdir / "video.mp4"
    audio = workdir / "audio.mp3"
    media.write_bytes(b"fake-video")
    audio.write_bytes(b"fake-audio")
    shortcode = url.rstrip("/").split("/")[-1]
    metadata = ReelMetadata(
        shortcode=shortcode,
        url=f"https://www.instagram.com/reel/{shortcode}/",
        author="criador",
        published_at="2026-12-01",
        caption="caption de teste",
        views=1000,
        likes=50,
        comments=5,
        duration=12.0,
    )
    return audio, metadata, media
