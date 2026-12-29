import csv
import json
import sqlite3
from pathlib import Path

from reels_transcriber.analytics import analyze_creative
from reels_transcriber.models import ReelComment, ReelMetadata, ReelRecord
from reels_transcriber.output import render_markdown
from reels_transcriber.stats import (
    compute_pmi_bigrams,
    feature_lift_report,
    mann_whitney_effect,
    sentiment_entropy,
    spearman_correlation,
    unique_commenter_ratio,
)
from reels_transcriber.store import export_datasets, save_record_to_db


def test_sentiment_entropy_distinguishes_polarized_from_apathetic():
    apathetic = sentiment_entropy(0, 10, 0)
    polarized = sentiment_entropy(5, 0, 5)
    assert apathetic["bits"] == 0.0
    assert apathetic["label"] == "consensus_neutral"
    assert polarized["bits"] > 0.9
    assert polarized["label"] == "polarized"


def test_unique_commenter_ratio_detects_concentration():
    comments = [
        ReelComment(text="a", author="spammer"),
        ReelComment(text="b", author="spammer"),
        ReelComment(text="c", author="spammer"),
        ReelComment(text="d", author="real_user"),
    ]
    res = unique_commenter_ratio(comments)
    assert res["total"] == 4
    assert res["unique_authors"] == 2
    assert res["ratio"] == 0.5
    assert res["top1_share"] == 0.75


def test_pmi_spearman_and_mann_whitney():
    pmi = compute_pmi_bigrams(
        [["arctic", "hare", "snow"], ["arctic", "hare", "cold"], ["banco", "empresa"]],
        min_count=2,
    )
    assert pmi and pmi[0]["term"] == "arctic hare"

    assert spearman_correlation([1, 2, 3, 4, 5], [10, 20, 30, 40, 50]) == 1.0
    assert spearman_correlation([1, 2, 3, 4, 5], [50, 40, 30, 20, 10]) == -1.0
    assert spearman_correlation([1, 2, 3], [1, 2, 3]) is None

    mw = mann_whitney_effect([2.0, 2.2, 2.4, 2.6, 2.8], [0.1, 0.2, 0.3, 0.4, 0.5])
    assert mw["status"] == "ok"
    assert mw["rank_biserial"] == 1.0
    assert mw["p_value"] < 0.05

    rows = [
        {"first_cut_sec": 1.0, "has_question_hook": 1, "log_lift_vs_median": 1.5},
        {"first_cut_sec": 1.2, "has_question_hook": 1, "log_lift_vs_median": 1.2},
        {"first_cut_sec": 1.5, "has_question_hook": 1, "log_lift_vs_median": 1.1},
        {"first_cut_sec": 4.0, "has_question_hook": 0, "log_lift_vs_median": 0.1},
        {"first_cut_sec": 5.0, "has_question_hook": 0, "log_lift_vs_median": 0.0},
        {"first_cut_sec": 6.0, "has_question_hook": 0, "log_lift_vs_median": -0.2},
    ]
    report = feature_lift_report(rows)
    fc = next(c for c in report["correlations"] if c["feature"] == "first_cut_sec")
    assert fc["spearman_rho"] == -1.0
    q_lift = next(b for b in report["binary_lifts"] if b["rule"] == "has_question_hook")
    assert q_lift["median_lift"] > 2.0


def test_classify_comments_with_llm_batch_and_markdown(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")

    def fake_post_json(url, payload, headers=None, timeout=None):
        assert payload["reasoning_effort"] == "none"
        return {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "items": [
                                    {"i": 0, "intent": "support_complaint", "ironic": True},
                                    {"i": 1, "intent": "praise", "ironic": False},
                                ]
                            }
                        )
                    }
                }
            ]
        }

    monkeypatch.setattr("reels_transcriber.analytics.post_json", fake_post_json)
    comments = [
        ReelComment(text="Parabéns por travar o app de novo!", author="u1"),
        ReelComment(text="Amei a edição!", author="u2"),
    ]
    analytics = analyze_creative(
        caption="Será que funciona?",
        transcript="Teste",
        comments=comments,
        classify_comments=True,
    )
    assert analytics["stats"]["has_question_hook"] is True
    assert analytics["comment_intents"]["irony_count"] == 1
    assert analytics["comment_intents"]["intent_counts"]["support_complaint"] == 1
    assert comments[0].intent == "support_complaint"
    assert comments[0].is_ironic is True

    record = ReelRecord(
        metadata=ReelMetadata(shortcode="INT1", url="https://www.instagram.com/reel/INT1/", author="marca"),
        transcript="Teste",
        provider="openai",
        model="gpt-transcribe",
        comments=comments,
        analytics=analytics,
    )
    md = render_markdown(record)
    assert "Intenções (LLM):" in md
    assert "irônicos: 1" in md


def test_sqlite_migration_and_export_datasets(tmp_path: Path):
    db_path = tmp_path / "legacy.db"
    # Simula banco criado na versão antiga (sem colunas de Feature Store nem intent/is_ironic)
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE reels (
            shortcode TEXT PRIMARY KEY,
            url TEXT NOT NULL,
            author TEXT,
            published_at TEXT,
            caption TEXT,
            transcript TEXT,
            provider TEXT,
            model TEXT,
            language TEXT,
            duration REAL,
            hashtags_json TEXT,
            mentions_json TEXT,
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL
        );
        CREATE TABLE comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            shortcode TEXT NOT NULL,
            captured_at TEXT NOT NULL,
            author TEXT,
            parent_author TEXT,
            is_reply INTEGER NOT NULL DEFAULT 0,
            text TEXT NOT NULL,
            likes INTEGER,
            published_at TEXT,
            sentiment_label TEXT,
            sentiment_score REAL,
            mentions_json TEXT
        );
        """
    )
    conn.close()

    comments = [
        ReelComment(text="App travado!", author="u1", likes=5, intent="support_complaint", is_ironic=False),
        ReelComment(text="Ótimo!", author="u2", likes=1, intent="praise", is_ironic=False),
    ]
    for sc, likes, fc in (("R1", 100, 1.1), ("R2", 400, 0.8)):
        analytics = analyze_creative(
            caption="Teste #financas",
            transcript="fala rapida aqui",
            comments=comments,
            duration=10.0,
            likes=likes,
            comment_count=20,
            media_metrics={"scene_cuts": 4, "cuts_per_min": 24.0, "first_cut_sec": fc, "leading_silence_sec": 0.0},
        )
        analytics["comment_intents"] = {"intent_counts": {"support_complaint": 1, "praise": 1}}
        record = ReelRecord(
            metadata=ReelMetadata(
                shortcode=sc,
                url=f"https://www.instagram.com/reel/{sc}/",
                author="criador_x",
                caption="Teste #financas",
                likes=likes,
                comments=20,
                duration=10.0,
            ),
            transcript="fala rapida aqui",
            provider="openai",
            model="gpt-transcribe",
            transcribed_at="2026-12-20T00:00:00Z",
            comments=comments,
            analytics=analytics,
        )
        save_record_to_db(db_path, record)

    # Garante migração segura e export tabular
    exported = export_datasets(db_path, tmp_path)
    reels_csv = Path(exported["reels_csv"])
    comments_csv = Path(exported["comments_csv"])
    report_md = Path(exported["report_md"])
    assert reels_csv.is_file() and comments_csv.is_file() and report_md.is_file()

    with reels_csv.open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 2
    assert rows[0]["first_cut_sec"] in {"1.1", "0.8"}
    assert rows[0]["log_lift_vs_median"] != ""
    assert "sentiment_entropy" in rows[0]

    with comments_csv.open(encoding="utf-8") as fh:
        crows = list(csv.DictReader(fh))
    assert len(crows) == 4
    assert {c["intent"] for c in crows} == {"support_complaint", "praise"}

    md_text = report_md.read_text(encoding="utf-8")
    assert "## Correlações de Spearman" in md_text
    assert "## Intenções de comentários (LLM)" in md_text
    assert "support_complaint" in md_text

    # Re-collecting R1 later with 1 new comment must NOT double-count R1's old comments in CSV/report.
    r1_v2 = ReelRecord(
        metadata=ReelMetadata(
            shortcode="R1",
            url="https://www.instagram.com/reel/R1/",
            author="criador_x",
            caption="Teste #financas",
            likes=180,
            comments=25,
            duration=10.0,
        ),
        transcript="fala rapida aqui",
        provider="openai",
        model="gpt-transcribe",
        transcribed_at="2026-12-21T00:00:00Z",
        comments=[ReelComment(text="Atualizado!", author="u3", likes=2, intent="praise", is_ironic=False)],
        analytics={"sentiment": {"overall_label": "positive", "average_score": 1.0}},
    )
    save_record_to_db(db_path, r1_v2)
    exported2 = export_datasets(db_path, tmp_path)
    with Path(exported2["comments_csv"]).open(encoding="utf-8") as fh:
        crows2 = list(csv.DictReader(fh))
    assert len(crows2) == 3  # 1 latest from R1 + 2 from R2
    assert {c["text"] for c in crows2 if c["shortcode"] == "R1"} == {"Atualizado!"}
