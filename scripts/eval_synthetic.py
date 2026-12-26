#!/usr/bin/env python3
"""Run reproducible synthetic quality benchmarks (no Instagram/API credentials needed)."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from reels_transcriber.analytics import _looks_like_question, mine_text, score_sentiment  # noqa: E402
from reels_transcriber.frames import (  # noqa: E402
    detect_leading_silence,
    detect_scene_cuts,
    extract_frames,
    probe_duration,
)
from reels_transcriber.models import ReelComment, ReelMetadata, ReelRecord  # noqa: E402
from reels_transcriber.sna import compute_sna_report  # noqa: E402
from reels_transcriber.stats import deduplicate_comments  # noqa: E402
from reels_transcriber.store import save_record_to_db  # noqa: E402

FIXTURE_PATH = ROOT / "tests" / "fixtures" / "synthetic_eval.json"
LABELS = ("positive", "neutral", "negative")

THRESHOLDS = {
    "sentiment_macro_f1": 0.90,
    "questions_f1": 0.90,
    "stopword_leakage_max": 0.0,
    "outlier_recall": 1.0,
    "outlier_precision": 1.0,
    "ffmpeg_cut_error_sec_max": 0.2,
    "ffmpeg_silence_error_sec_max": 0.15,
}


def _classification_metrics(pairs: list[tuple[str, str]]) -> dict[str, Any]:
    confusion: dict[str, dict[str, int]] = {
        gold: {pred: 0 for pred in LABELS} for gold in LABELS
    }
    for gold, pred in pairs:
        confusion[gold][pred] += 1
    per_class: dict[str, dict[str, float]] = {}
    f1s: list[float] = []
    for label in LABELS:
        tp = confusion[label][label]
        fp = sum(confusion[g][label] for g in LABELS if g != label)
        fn = sum(confusion[label][p] for p in LABELS if p != label)
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
        per_class[label] = {
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
        }
        f1s.append(f1)
    correct = sum(1 for g, p in pairs if g == p)
    return {
        "accuracy": round(correct / len(pairs), 4) if pairs else 0.0,
        "macro_f1": round(sum(f1s) / len(f1s), 4) if f1s else 0.0,
        "per_class": per_class,
        "confusion": confusion,
        "total": len(pairs),
        "errors": [(g, p) for g, p in pairs if g != p],
    }


def _binary_f1(pairs: list[tuple[bool, bool]]) -> dict[str, Any]:
    tp = sum(1 for g, p in pairs if g and p)
    fp = sum(1 for g, p in pairs if not g and p)
    fn = sum(1 for g, p in pairs if g and not p)
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
    return {
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "f1": round(f1, 4),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "total": len(pairs),
    }


def _run_ffmpeg_synthetic_benchmark() -> dict[str, Any]:
    if shutil.which("ffmpeg") is None:
        return {"available": False}
    with tempfile.TemporaryDirectory(prefix="reels-bench-") as tmp:
        media = Path(tmp) / "synthetic_6s.mp4"
        # Vídeo sintético: 0–2s vermelho, 2–4s verde, 4–6s azul (2 cortes exatos) + 0.5s de silêncio inicial + tom 440Hz.
        cmd = [
            "ffmpeg",
            "-nostdin",
            "-y",
            "-f", "lavfi", "-i", "color=c=black:s=320x568:r=25:d=2",
            "-f", "lavfi", "-i", "color=c=white:s=320x568:r=25:d=2",
            "-f", "lavfi", "-i", "color=c=black:s=320x568:r=25:d=2",
            "-f", "lavfi", "-i", "anullsrc=channel_layout=mono:sample_rate=16000:d=0.5",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=16000:duration=5.5",
            "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v];[3:a][4:a]concat=n=2:v=0:a=1[a]",
            "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            str(media),
        ]
        completed = subprocess.run(cmd, check=False, capture_output=True, text=True)
        if completed.returncode != 0 or not media.is_file():
            return {"available": False, "error": "falha ao gerar MP4 sintético"}

        duration = probe_duration(media)
        scenes = detect_scene_cuts(media, duration=duration, threshold=0.3) or {}
        stamps = scenes.get("cut_timestamps") or []
        expected_cuts = [2.0, 4.0]
        max_cut_error = (
            max(abs(a - b) for a, b in zip(stamps, expected_cuts))
            if len(stamps) == len(expected_cuts)
            else None
        )
        leading_silence = detect_leading_silence(media)
        silence_error = abs(leading_silence - 0.5) if leading_silence is not None else None
        frames = extract_frames(
            media,
            Path(tmp) / "frames",
            duration=duration,
            max_frames=3,
            smart_scenes=True,
            cut_timestamps=stamps,
        )
        return {
            "available": True,
            "duration": round(duration, 3) if duration else None,
            "expected_cuts": expected_cuts,
            "detected_cuts": stamps,
            "max_cut_error_sec": round(max_cut_error, 3) if max_cut_error is not None else None,
            "expected_leading_silence_sec": 0.5,
            "detected_leading_silence_sec": leading_silence,
            "silence_error_sec": round(silence_error, 3) if silence_error is not None else None,
            "smart_frames_extracted": len(frames),
        }


def run_benchmark(fixture_path: Path = FIXTURE_PATH) -> dict[str, Any]:
    data = json.loads(fixture_path.read_text(encoding="utf-8"))

    # 1. Sentimento (core + diagnóstico honesto de ironia)
    core_pairs = [(row["label"], score_sentiment(row["text"])["label"]) for row in data["sentiment_core"]]
    core_sentiment = _classification_metrics(core_pairs)

    irony_pairs = [(row["label"], score_sentiment(row["text"])["label"]) for row in data["sentiment_irony_diagnostics"]]
    irony_acc = round(sum(1 for g, p in irony_pairs if g == p) / len(irony_pairs), 4) if irony_pairs else 0.0

    # 2. Perguntas da audiência
    q_pairs = [(bool(row["is_question"]), _looks_like_question(row["text"])) for row in data["questions"]]
    questions = _binary_f1(q_pairs)

    # 3. Text mining & Unicode
    total_forbidden = 0
    leaked_forbidden = 0
    total_required = 0
    hit_required = 0
    for doc in data["mining_docs"]:
        terms = {item["term"] for item in mine_text(doc["text"])["keywords"]}
        for req in doc["must_include"]:
            total_required += 1
            if req in terms:
                hit_required += 1
        for bad in doc["must_exclude"]:
            total_forbidden += 1
            if bad in terms:
                leaked_forbidden += 1
    mining = {
        "required_recall": round(hit_required / total_required, 4) if total_required else 1.0,
        "stopword_leakage_rate": round(leaked_forbidden / total_forbidden, 4) if total_forbidden else 0.0,
    }

    # 4. Deduplicação Jaccard
    dedup_items = [ReelComment(text=c["text"], author=c["author"]) for c in data["dedup_comments"]]
    _kept, dup_count = deduplicate_comments(dedup_items)
    dedup = {
        "expected": data["dedup_expected_duplicates"],
        "detected": dup_count,
        "exact_match": dup_count == data["dedup_expected_duplicates"],
    }

    # 5. SNA + Outliers MAD + velocidade de snapshots
    scenario = data["sna_scenario"]
    with tempfile.TemporaryDirectory(prefix="reels-sna-bench-") as tmp:
        db_path = Path(tmp) / "reels.db"
        for row in scenario["records"]:
            comments = [
                ReelComment(
                    text=c["text"],
                    author=c["author"],
                    likes=c.get("likes"),
                    parent_author=c.get("parent_author"),
                    is_reply=bool(c.get("is_reply", False)),
                )
                for c in row.get("comments", [])
            ]
            tags = [w for w in row["caption"].split() if w.startswith("#")]
            record = ReelRecord(
                metadata=ReelMetadata(
                    shortcode=row["shortcode"],
                    url=f"https://www.instagram.com/reel/{row['shortcode']}/",
                    author=row["author"],
                    caption=row["caption"],
                    likes=row["likes"],
                    comments=row["comments_count"],
                ),
                transcript="texto sintetico",
                provider="synthetic",
                model="eval",
                transcribed_at=row["captured_at"],
                comments=comments,
                analytics={"hashtags": [t.lower() for t in tags], "sentiment": {"overall_label": "neutral", "average_score": 0.0}},
            )
            save_record_to_db(db_path, record)
        sna_report = compute_sna_report(db_path)

    expected_outliers = set(scenario["expected_outliers"])
    predicted_outliers = {row["shortcode"] for row in sna_report["outlier_reels"] if row["is_outlier"]}
    tp = len(expected_outliers & predicted_outliers)
    outlier_prec = tp / len(predicted_outliers) if predicted_outliers else 0.0
    outlier_rec = tp / len(expected_outliers) if expected_outliers else 0.0
    cross = {row["handle"] for row in sna_report["cross_creator_audience"]}
    reply_ok = any(
        pair["source"] == scenario["expected_reply_pair"]["source"]
        and pair["target"] == scenario["expected_reply_pair"]["target"]
        for pair in sna_report["reply_pairs"]
    )
    vel_map = {row["shortcode"]: row["likes_per_hour"] for row in sna_report["engagement_velocity"]}
    r1_vel = vel_map.get("A1")
    sna_metrics = {
        "outlier_precision": round(outlier_prec, 4),
        "outlier_recall": round(outlier_rec, 4),
        "cross_creator_ok": set(scenario["expected_cross_creator_handles"]).issubset(cross),
        "reply_edge_ok": reply_ok,
        "velocity_a1_likes_per_hour": r1_vel,
        "velocity_expected": scenario["expected_velocity_r1_likes_per_hour"],
        "velocity_ok": r1_vel == scenario["expected_velocity_r1_likes_per_hour"],
    }

    # 6. Vídeo sintético real via ffmpeg
    ffmpeg_bench = _run_ffmpeg_synthetic_benchmark()

    return {
        "sentiment_core": core_sentiment,
        "sentiment_irony_accuracy": irony_acc,
        "sentiment_irony_total": len(irony_pairs),
        "questions": questions,
        "mining": mining,
        "dedup": dedup,
        "sna": sna_metrics,
        "ffmpeg": ffmpeg_bench,
    }


def check_thresholds(report: dict[str, Any]) -> list[str]:
    failures: list[str] = []
    if report["sentiment_core"]["macro_f1"] < THRESHOLDS["sentiment_macro_f1"]:
        failures.append(
            f"sentiment_macro_f1={report['sentiment_core']['macro_f1']} < {THRESHOLDS['sentiment_macro_f1']}"
        )
    if report["questions"]["f1"] < THRESHOLDS["questions_f1"]:
        failures.append(f"questions_f1={report['questions']['f1']} < {THRESHOLDS['questions_f1']}")
    if report["mining"]["stopword_leakage_rate"] > THRESHOLDS["stopword_leakage_max"]:
        failures.append(
            f"stopword_leakage_rate={report['mining']['stopword_leakage_rate']} > {THRESHOLDS['stopword_leakage_max']}"
        )
    if report["mining"]["required_recall"] < 1.0:
        failures.append(f"mining.required_recall={report['mining']['required_recall']} < 1.0")
    if not report["dedup"]["exact_match"]:
        failures.append(f"dedup mismatch: {report['dedup']}")
    sna = report["sna"]
    if sna["outlier_recall"] < THRESHOLDS["outlier_recall"] or sna["outlier_precision"] < THRESHOLDS["outlier_precision"]:
        failures.append(f"outliers below threshold: prec={sna['outlier_precision']} rec={sna['outlier_recall']}")
    if not (sna["cross_creator_ok"] and sna["reply_edge_ok"] and sna["velocity_ok"]):
        failures.append(f"SNA ground truth mismatch: {sna}")
    ff = report["ffmpeg"]
    if ff.get("available"):
        if ff["max_cut_error_sec"] is None or ff["max_cut_error_sec"] > THRESHOLDS["ffmpeg_cut_error_sec_max"]:
            failures.append(f"ffmpeg cut error={ff['max_cut_error_sec']} > {THRESHOLDS['ffmpeg_cut_error_sec_max']}")
        if ff["silence_error_sec"] is None or ff["silence_error_sec"] > THRESHOLDS["ffmpeg_silence_error_sec_max"]:
            failures.append(f"ffmpeg silence error={ff['silence_error_sec']} > {THRESHOLDS['ffmpeg_silence_error_sec_max']}")
    return failures


def render_markdown_summary(report: dict[str, Any], failures: list[str]) -> str:
    sc = report["sentiment_core"]
    q = report["questions"]
    m = report["mining"]
    sna = report["sna"]
    ff = report["ffmpeg"]
    lines = [
        "## Benchmark Sintético de Qualidade",
        "",
        "| Dimensão | Métrica | Valor | Meta |",
        "|---|---|---|---|",
        f"| Sentimento (core, n={sc['total']}) | Macro-F1 / Accuracy | **{sc['macro_f1']:.3f}** / {sc['accuracy']:.3f} | ≥ {THRESHOLDS['sentiment_macro_f1']:.2f} |",
        f"| Sentimento (ironia, diagnóstico, n={report['sentiment_irony_total']}) | Accuracy (léxico puro) | **{report['sentiment_irony_accuracy']:.3f}** | informativo (requer LLM) |",
        f"| Perguntas (n={q['total']}) | F1 (P/R) | **{q['f1']:.3f}** ({q['precision']:.2f}/{q['recall']:.2f}) | ≥ {THRESHOLDS['questions_f1']:.2f} |",
        f"| Text mining (PT/EN/AR) | Recall / Stopword leak | **{m['required_recall']:.2f}** / **{m['stopword_leakage_rate']:.2f}** | 1.00 / 0.00 |",
        f"| Deduplicação Jaccard | Duplicados | **{report['dedup']['detected']}/{report['dedup']['expected']}** | exato |",
        f"| SNA Outliers (MAD) | Precision / Recall | **{sna['outlier_precision']:.2f}** / **{sna['outlier_recall']:.2f}** | 1.00 / 1.00 |",
        f"| SNA Velocidade (A1) | likes/h | **{sna['velocity_a1_likes_per_hour']}** | {sna['velocity_expected']} |",
    ]
    if ff.get("available"):
        cut_err_txt = f"{ff['max_cut_error_sec']}s" if ff["max_cut_error_sec"] is not None else "n/d"
        sil_err_txt = f"{ff['silence_error_sec']}s" if ff["silence_error_sec"] is not None else "n/d"
        lines.append(
            f"| ffmpeg Cortes sintéticos | detected / max err | **{ff['detected_cuts']}** / {cut_err_txt} | ±{THRESHOLDS['ffmpeg_cut_error_sec_max']}s |"
        )
        lines.append(
            f"| ffmpeg Silêncio inicial | detected / err | **{ff['detected_leading_silence_sec']}s** / {sil_err_txt} | ±{THRESHOLDS['ffmpeg_silence_error_sec_max']}s |"
        )
    else:
        lines.append("| ffmpeg Vídeo sintético | status | indisponível | instalado no CI |")
    lines.append("")
    lines.append(f"Status quality gate: **{'FAIL' if failures else 'PASS'}**")
    if failures:
        lines.append("")
        lines.extend(f"- {f}" for f in failures)
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Executa benchmark sintético do repositório.")
    parser.add_argument("--check", action="store_true", help="Retorna código 1 se algum threshold falhar.")
    parser.add_argument("--json", action="store_true", help="Imprime saída em JSON.")
    args = parser.parse_args(argv)

    report = run_benchmark()
    failures = check_thresholds(report)
    summary_md = render_markdown_summary(report, failures)

    if args.json:
        print(json.dumps({"report": report, "failures": failures}, ensure_ascii=False, indent=2))
    else:
        print(summary_md)

    gh_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if gh_summary:
        with Path(gh_summary).open("a", encoding="utf-8") as fh:
            fh.write(summary_md + "\n")

    return 1 if (args.check and failures) else 0


if __name__ == "__main__":
    raise SystemExit(main())
