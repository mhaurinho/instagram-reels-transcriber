from pathlib import Path

import pytest

from reels_transcriber.urls import (
    classify_target,
    extract_profile_username,
    extract_shortcode,
    load_profiles_file,
    load_targets_file,
)


def test_extract_shortcode_from_reel_and_post_urls():
    assert extract_shortcode("https://www.instagram.com/reel/ABC123xyz/") == "ABC123xyz"
    assert extract_shortcode("https://instagram.com/p/XYZ987abc/?igsh=1") == "XYZ987abc"
    assert extract_shortcode("https://www.instagram.com/reels/Short_Code-1/") == "Short_Code-1"
    assert extract_shortcode("https://example.com/reel/ABC123xyz/") is None


def test_profile_detection():
    assert extract_profile_username("@natgeo") == "natgeo"
    assert extract_profile_username("https://www.instagram.com/natgeo/") == "natgeo"
    assert extract_profile_username("https://www.instagram.com/natgeo/reels/") == "natgeo"
    assert extract_profile_username("https://www.instagram.com/reel/ABC123xyz/") is None


def test_classify_target_reel_and_profile():
    reel = classify_target("https://www.instagram.com/reel/ABC123xyz/")
    assert reel.kind == "reel"
    assert reel.value == "ABC123xyz"
    profile = classify_target("@natgeo")
    assert profile.kind == "profile"
    assert profile.value == "natgeo"


def test_classify_rejects_unknown():
    with pytest.raises(ValueError):
        classify_target("https://example.com/video")


def test_load_targets_file_ignores_comments(tmp_path: Path):
    path = tmp_path / "urls.txt"
    path.write_text(
        "# comentario\n\nhttps://www.instagram.com/reel/ABC123xyz/\n@natgeo\n",
        encoding="utf-8",
    )
    assert load_targets_file(path) == [
        "https://www.instagram.com/reel/ABC123xyz/",
        "@natgeo",
    ]


def test_load_profiles_file(tmp_path: Path):
    path = tmp_path / "referencias.txt"
    path.write_text(
        "# refs\n@natgeo\nhttps://www.instagram.com/natgeo/\n@outro.perfil\n\n",
        encoding="utf-8",
    )
    assert load_profiles_file(path) == ["natgeo", "outro.perfil"]
