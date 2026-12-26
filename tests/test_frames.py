from pathlib import Path

from reels_transcriber.frames import extract_frames, frame_timestamps


def test_frame_timestamps_spread_across_duration():
    stamps = frame_timestamps(20.0, 4)
    assert len(stamps) == 4
    assert stamps[0] > 0
    assert stamps[-1] < 20.0
    assert stamps == sorted(stamps)


def test_extract_frames_invokes_ffmpeg(monkeypatch, tmp_path: Path):
    media = tmp_path / "video.mp4"
    media.write_bytes(b"fake")
    dest = tmp_path / "frames"
    calls = []

    def fake_run(command, check=False, capture_output=True, text=True):
        calls.append(command)
        output = Path(command[-1])
        output.write_bytes(b"jpg")

        class Result:
            returncode = 0
            stderr = ""
            stdout = ""

        return Result()

    monkeypatch.setattr("reels_transcriber.frames.shutil.which", lambda name: "/usr/bin/ffmpeg")
    monkeypatch.setattr("reels_transcriber.frames.subprocess.run", fake_run)
    frames = extract_frames(media, dest, duration=12.0, max_frames=3)
    assert len(frames) == 3
    assert all(path.is_file() for path in frames)
    assert len(calls) == 3
    assert calls[0][0] == "ffmpeg"
