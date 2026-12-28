#!/usr/bin/env python3
"""Compare local lexicon vs. LLM batch classification (`classify_comments_with_llm`).

Works on the zero-PII synthetic fixture by default, or on any user-provided
CSV/JSONL file with columns/keys:
  - text (required)
  - expected_sentiment (optional: positive|neutral|negative)
  - expected_intent (optional: praise|question|objection|support_complaint|cta_request|tag_friend|spam|neutral)
  - expected_ironic (optional: true|false / 1|0)

Usage:
  python3 scripts/eval_comments_compare.py
  python3 scripts/eval_comments_compare.py --with-llm
  python3 scripts/eval_comments_compare.py --input labels.csv --with-llm --out-md compare.md
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from reels_transcriber.analytics import (  # noqa: E402
    MAX_CLASSIFY_COMMENTS,
    classify_comments_with_llm,
    score_sentiment,
)
from reels_transcriber.envfile import load_dotenv  # noqa: E402
from reels_transcriber.models import ReelComment  # noqa: E402

DEFAULT_FIXTURE = ROOT / "tests" / "fixtures" / "synthetic_eval.json"


def _parse_bool(val: Any) -> bool | None:
    if val is None or val == "":
        return None
    if isinstance(val, bool):
        return val
    text = str(val).strip().lower()
    if text in {"1", "true", "yes", "sim"}:
        return True
    if text in {"0", "false", "no", "nao", "não"}:
        return False
    return None


def load_rows(input_path: Path | None) -> list[dict[str, Any]]:
    path = input_path or DEFAULT_FIXTURE
    if path.suffix.lower() == ".csv":
        rows: list[dict[str, Any]] = []
        with path.open(encoding="utf-8-sig", newline="") as fh:
            for item in csv.DictReader(fh):
                text = (item.get("text") or "").strip()
                if not text:
                    continue
                rows.append(
                    {
                        "text": text,
                        "expected_sentiment": (item.get("expected_sentiment") or "").strip().lower() or None,
                        "expected_intent": (item.get("expected_intent") or "").strip().lower() or None,
                        "expected_ironic": _parse_bool(item.get("expected_ironic")),
                        "bucket": (item.get("bucket") or "custom").strip(),
                    }
                )
        return rows

    if path.suffix.lower() == ".jsonl":
        rows = []
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            rows.append(
                {
                    "text": str(item["text"]).strip(),
                    "expected_sentiment": (item.get("expected_sentiment") or None),
                    "expected_intent": (item.get("expected_intent") or None),
                    "expected_ironic": _parse_bool(item.get("expected_ironic")),
                    "bucket": str(item.get("bucket") or "custom"),
                }
            )
        return rows

    data = json.loads(path.read_text(encoding="utf-8-sig"))
    rows = []
    for item in data.get("sentiment_core", []):
        rows.append(
            {
                "text": str(item["text"]),
                "expected_sentiment": str(item["label"]),
                "expected_intent": None,
                "expected_ironic": False,
                "bucket": "core",
            }
        )
    for item in data.get("sentiment_irony_diagnostics", []):
        rows.append(
            {
                "text": str(item["text"]),
                "expected_sentiment": str(item["label"]),
                "expected_intent": None,
                "expected_ironic": True,
                "bucket": "irony",
            }
        )
    return rows


def intent_to_sentiment(intent: str | None, is_ironic: bool | None) -> str:
    if is_ironic and intent in {None, "praise", "neutral"}:
        return "negative"
    if intent in {"support_complaint", "objection"}:
        return "negative"
    if intent == "praise":
        return "positive"
    return "neutral"


def classification_metrics(y_true: list[str], y_pred: list[str]) -> dict[str, Any]:
    if not y_true:
        return {"n": 0, "accuracy": 0.0, "macro_f1": 0.0, "correct": 0}
    correct = sum(1 for t, p in zip(y_true, y_pred) if t == p)
    labels = sorted(set(y_true))
    f1s: list[float] = []
    for lbl in labels:
        tp = sum(1 for t, p in zip(y_true, y_pred) if t == lbl and p == lbl)
        fp = sum(1 for t, p in zip(y_true, y_pred) if t != lbl and p == lbl)
        fn = sum(1 for t, p in zip(y_true, y_pred) if t == lbl and p != lbl)
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1s.append((2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0)
    return {
        "n": len(y_true),
        "correct": correct,
        "accuracy": round(correct / len(y_true), 4),
        "macro_f1": round(sum(f1s) / len(f1s), 4) if f1s else 0.0,
    }


def binary_metrics(y_true: list[bool], y_pred: list[bool]) -> dict[str, Any]:
    if not y_true:
        return {"n": 0, "accuracy": 0.0, "recall": 0.0, "precision": 0.0, "f1": 0.0}
    tp = sum(1 for t, p in zip(y_true, y_pred) if t and p)
    fp = sum(1 for t, p in zip(y_true, y_pred) if (not t) and p)
    fn = sum(1 for t, p in zip(y_true, y_pred) if t and (not p))
    tn = sum(1 for t, p in zip(y_true, y_pred) if (not t) and (not p))
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
    return {
        "n": len(y_true),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "accuracy": round((tp + tn) / len(y_true), 4),
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "f1": round(f1, 4),
    }


def run_comparison(
    rows: list[dict[str, Any]],
    *,
    with_llm: bool = False,
    classifier_fn=classify_comments_with_llm,
) -> dict[str, Any]:
    lex_preds = [score_sentiment(r["text"])["label"] for r in rows]

    core_idx = [i for i, r in enumerate(rows) if r["expected_sentiment"] and r.get("bucket") != "irony"]
    irony_idx = [i for i, r in enumerate(rows) if r["expected_sentiment"] and r.get("bucket") == "irony"]

    result: dict[str, Any] = {
        "total_rows": len(rows),
        "lexicon": {
            "core_sentiment": classification_metrics(
                [rows[i]["expected_sentiment"] for i in core_idx],
                [lex_preds[i] for i in core_idx],
            ),
            "irony_sentiment": classification_metrics(
                [rows[i]["expected_sentiment"] for i in irony_idx],
                [lex_preds[i] for i in irony_idx],
            ),
        },
        "llm": None,
    }

    if with_llm and rows:
        comments = [ReelComment(text=r["text"], author=f"u{i}") for i, r in enumerate(rows)]
        for start in range(0, len(comments), MAX_CLASSIFY_COMMENTS):
            chunk = comments[start : start + MAX_CLASSIFY_COMMENTS]
            classifier_fn(caption="", comments=chunk)
        llm_sent = [intent_to_sentiment(c.intent, c.is_ironic) for c in comments]
        llm_out: dict[str, Any] = {
            "core_sentiment": classification_metrics(
                [rows[i]["expected_sentiment"] for i in core_idx],
                [llm_sent[i] for i in core_idx],
            ),
            "irony_sentiment": classification_metrics(
                [rows[i]["expected_sentiment"] for i in irony_idx],
                [llm_sent[i] for i in irony_idx],
            ),
        }
        irony_labeled = [i for i, r in enumerate(rows) if r.get("expected_ironic") is not None]
        if irony_labeled:
            llm_out["irony_detection"] = binary_metrics(
                [bool(rows[i]["expected_ironic"]) for i in irony_labeled],
                [bool(comments[i].is_ironic) for i in irony_labeled],
            )
        intent_labeled = [i for i, r in enumerate(rows) if r.get("expected_intent")]
        if intent_labeled:
            llm_out["intent"] = classification_metrics(
                [str(rows[i]["expected_intent"]) for i in intent_labeled],
                [str(comments[i].intent or "neutral") for i in intent_labeled],
            )
        result["llm"] = llm_out

    return result


def render_markdown(report: dict[str, Any]) -> str:
    def _pct(v: float) -> str:
        return f"{v * 100:.1f}%"

    lex = report["lexicon"]
    llm = report.get("llm")
    lines = [
        f"## Comparativo Léxico Local vs. LLM (n={report['total_rows']})",
        "",
        "| Subconjunto | Métrica | Léxico local | LLM (batch) |",
        "|---|---|---|---|",
    ]
    c_lex = lex["core_sentiment"]
    c_llm = llm["core_sentiment"] if llm else None
    lines.append(
        f"| Core (n={c_lex['n']}) | Accuracy / Macro-F1 | "
        f"**{_pct(c_lex['accuracy'])}** / {c_lex['macro_f1']:.3f} | "
        + (f"**{_pct(c_llm['accuracy'])}** / {c_llm['macro_f1']:.3f} |" if c_llm else "n/d (`--with-llm`) |")
    )
    i_lex = lex["irony_sentiment"]
    if i_lex["n"]:
        i_llm = llm["irony_sentiment"] if llm else None
        lines.append(
            f"| Ironia (n={i_lex['n']}) | Accuracy | "
            f"**{_pct(i_lex['accuracy'])}** ({i_lex['correct']}/{i_lex['n']}) | "
            + (f"**{_pct(i_llm['accuracy'])}** ({i_llm['correct']}/{i_llm['n']}) |" if i_llm else "n/d (`--with-llm`) |")
        )
    if llm and llm.get("irony_detection"):
        id_m = llm["irony_detection"]
        lines.append(
            f"| Detecção de ironia (n={id_m['n']}) | F1 (P/R) | n/d | "
            f"**{id_m['f1']:.3f}** ({_pct(id_m['precision'])} / {_pct(id_m['recall'])}) |"
        )
    if llm and llm.get("intent"):
        in_m = llm["intent"]
        lines.append(
            f"| Intenções (n={in_m['n']}) | Accuracy / Macro-F1 | n/d | "
            f"**{_pct(in_m['accuracy'])}** / {in_m['macro_f1']:.3f} |"
        )
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Compara léxico local vs. LLM em comentários rotulados.")
    parser.add_argument("--input", type=Path, help="CSV ou JSONL rotulado (padrão: synthetic_eval.json).")
    parser.add_argument("--with-llm", action="store_true", help="Chama classify_comments_with_llm (usa chave do .env).")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Imprime JSON.")
    parser.add_argument("--out-md", type=Path, help="Salva tabela Markdown neste caminho.")
    parser.add_argument("--check-min-f1", type=float, help="Sai com código 1 se Macro-F1 core cair abaixo do limite.")
    args = parser.parse_args(argv)

    rows = load_rows(args.input)
    report = run_comparison(rows, with_llm=args.with_llm)
    md = render_markdown(report)
    if args.out_md:
        args.out_md.write_text(md, encoding="utf-8")
    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(md)
    if args.check_min_f1 is not None:
        target = report["llm"]["core_sentiment"]["macro_f1"] if report.get("llm") else report["lexicon"]["core_sentiment"]["macro_f1"]
        if target < args.check_min_f1:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
