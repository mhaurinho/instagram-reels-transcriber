"""Tests for the comparative lexicon vs. LLM evaluation harness."""

from __future__ import annotations

from pathlib import Path

from scripts.eval_comments_compare import (
    intent_to_sentiment,
    load_rows,
    render_markdown,
    run_comparison,
)


def test_intent_to_sentiment_flips_ironic_praise() -> None:
    assert intent_to_sentiment("praise", False) == "positive"
    assert intent_to_sentiment("praise", True) == "negative"
    assert intent_to_sentiment("support_complaint", False) == "negative"
    assert intent_to_sentiment("question", False) == "neutral"


def test_load_rows_csv_and_run_comparison_with_mocked_llm(tmp_path: Path) -> None:
    csv_file = tmp_path / "labels.csv"
    csv_file.write_text(
        "text,expected_sentiment,expected_intent,expected_ironic,bucket\n"
        "Amei muito!,positive,praise,false,core\n"
        "App travado horrível,negative,support_complaint,false,core\n"
        "Parabéns por atrasar tudo de novo!,negative,support_complaint,true,irony\n",
        encoding="utf-8-sig",
    )
    rows = load_rows(csv_file)
    assert len(rows) == 3

    def fake_classifier(*, caption, comments):
        mapping = [
            ("praise", False),
            ("support_complaint", False),
            ("praise", True),
        ]
        for c, (intent, ironic) in zip(comments, mapping):
            c.intent = intent
            c.is_ironic = ironic
        return {}

    report = run_comparison(rows, with_llm=True, classifier_fn=fake_classifier)
    assert report["lexicon"]["core_sentiment"]["accuracy"] == 1.0
    assert report["lexicon"]["irony_sentiment"]["accuracy"] == 0.0
    assert report["llm"]["core_sentiment"]["accuracy"] == 1.0
    assert report["llm"]["irony_sentiment"]["accuracy"] == 1.0
    assert report["llm"]["irony_detection"]["f1"] == 1.0
    md = render_markdown(report)
    assert "Comparativo Léxico Local vs. LLM" in md
    assert "100.0%" in md


def test_load_default_synthetic_fixture_runs_offline() -> None:
    rows = load_rows(None)
    assert len(rows) == 54
    report = run_comparison(rows, with_llm=False)
    assert report["lexicon"]["core_sentiment"]["macro_f1"] == 1.0
    assert report["lexicon"]["irony_sentiment"]["accuracy"] == 0.0
