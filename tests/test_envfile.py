"""Tests for .env parsing edge cases (UTF-8 BOM, export prefix, quotes, precedence)."""

from __future__ import annotations

from pathlib import Path

from reels_transcriber.envfile import load_dotenv


def test_load_dotenv_handles_bom_export_quotes_and_precedence(tmp_path: Path, monkeypatch) -> None:
    env_file = tmp_path / ".env"
    env_file.write_bytes(
        b"\xef\xbb\xbf"
        b"# comment\n"
        b"FIRST_KEY='val-one'\n"
        b'export SECOND_KEY="val-two=extra"\n'
        b"EXISTING_KEY=from-file\n"
        b"INVALID_LINE\n"
    )
    monkeypatch.delenv("FIRST_KEY", raising=False)
    monkeypatch.delenv("SECOND_KEY", raising=False)
    monkeypatch.setenv("EXISTING_KEY", "from-env")

    load_dotenv(env_file)

    assert __import__("os").environ["FIRST_KEY"] == "val-one"
    assert __import__("os").environ["SECOND_KEY"] == "val-two=extra"
    assert __import__("os").environ["EXISTING_KEY"] == "from-env"
