from reels_transcriber.cli import build_parser, parse_args


def test_help_parser_defaults():
    args = parse_args(["https://www.instagram.com/reel/ABC123xyz/"])
    assert args.provider == "auto"
    assert args.fmt == "both"
    assert args.output_dir == "output"
    assert args.delay == 3.0
    assert args.max_frames == 4
    assert args.extract_frames is False
    assert args.force is False
    assert args.limit == 12
    assert args.fetch_comments is False
    assert args.max_comments == 50
    assert args.analyze_llm is False


def test_profiles_file_and_monitoring_flags():
    args = parse_args(
        [
            "--profiles-file",
            "referencias.txt",
            "--limit",
            "8",
            "--since",
            "2026-01-01",
            "--delay",
            "1.5",
            "--extract-frames",
            "--max-frames",
            "6",
            "--provider",
            "openai",
            "--format",
            "json",
            "--force",
            "--fetch-comments",
            "--max-comments",
            "20",
            "--analyze-llm",
        ]
    )
    assert args.profiles_file == "referencias.txt"
    assert args.limit == 8
    assert args.since == "2026-01-01"
    assert args.delay == 1.5
    assert args.extract_frames is True
    assert args.max_frames == 6
    assert args.provider == "openai"
    assert args.fmt == "json"
    assert args.force is True
    assert args.fetch_comments is True
    assert args.max_comments == 20
    assert args.analyze_llm is True


def test_doctor_flag():
    args = parse_args(["--doctor"])
    assert args.doctor is True


def test_parser_prog_name():
    parser = build_parser()
    assert parser.prog == "reels-transcriber"
