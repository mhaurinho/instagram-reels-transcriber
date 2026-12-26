"""Lightweight PT-BR/EN text mining and lexicon sentiment for creative analysis."""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from typing import Any, Iterable

from .http import HttpError, post_json
from .models import ReelComment

URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
HASHTAG_RE = re.compile(r"#([\wÀ-ÿ]+)", re.UNICODE)
TOKEN_RE = re.compile(r"[A-Za-zÀ-ÿ]{2,}", re.UNICODE)

STOPWORDS = {
    # PT-BR
    "a", "ao", "aos", "aquela", "aquele", "aquilo", "as", "até", "com", "como",
    "da", "das", "de", "dela", "dele", "depois", "do", "dos", "e", "ela", "elas",
    "ele", "eles", "em", "entre", "era", "essa", "esse", "esta", "este", "eu",
    "foi", "for", "há", "isso", "isto", "já", "lhe", "mais", "mas", "me", "mesmo",
    "meu", "minha", "muito", "na", "não", "nas", "nem", "no", "nos", "nós", "nossa",
    "nosso", "num", "numa", "o", "os", "ou", "para", "pela", "pelo", "por", "pra",
    "pro", "qual", "quando", "que", "quem", "se", "sem", "ser", "seu", "sua", "são",
    "também", "te", "tem", "tinha", "toda", "todo", "tu", "tua", "teu", "um", "uma",
    "você", "vocês", "vos", "à", "às", "é", "só", "vai", "vou", "tá", "ta", "pra",
    "porque", "porquê", "sobre", "ainda", "aqui", "ali", "lá", "muito", "muita",
    # EN
    "the", "and", "for", "are", "but", "not", "you", "your", "with", "this", "that",
    "from", "they", "them", "their", "was", "were", "have", "has", "had", "will",
    "would", "can", "could", "should", "about", "into", "than", "then", "just",
    "our", "out", "all", "any", "been", "being", "its", "it's", "i'm", "don't",
    "what", "when", "where", "who", "why", "how", "too", "very", "also", "only",
}

CTA_PATTERNS = (
    "comenta",
    "comente",
    "comentem",
    "comment",
    "link na bio",
    "link in bio",
    "link da bio",
    "dm",
    "direct",
    "chama",
    "chama no",
    "salva",
    "save",
    "compartilha",
    "share",
    "segue",
    "follow",
    "clica",
    "click",
)

QUESTION_MARKERS = (
    "como",
    "quanto",
    "quanta",
    "onde",
    "qual",
    "quais",
    "quando",
    "porque",
    "por que",
    "how",
    "what",
    "where",
    "when",
    "why",
    "price",
    "preço",
    "preco",
)

NEGATIONS = {"não", "nao", "nunca", "jamais", "nem", "not", "never", "no", "n't"}

POSITIVE_WORDS = {
    "bom", "boa", "ótimo", "otimo", "ótima", "otima", "excelente", "incrível",
    "incrivel", "amei", "amo", "amor", "top", "perfeito", "perfeita", "lindo",
    "linda", "maravilhoso", "maravilhosa", "show", "sucesso", "feliz", "melhor",
    "recomendo", "útil", "util", "obrigado", "obrigada", "parabéns", "parabens",
    "good", "great", "love", "loved", "amazing", "awesome", "perfect", "best",
    "excellent", "happy", "nice", "cool", "helpful", "thanks", "thank",
}

NEGATIVE_WORDS = {
    "ruim", "péssimo", "pessimo", "horrível", "horrivel", "odeio", "ódio", "odio",
    "lixo", "fraco", "fraca", "triste", "raiva", "caro", "golpe", "mentira",
    "fake", "pior", "nunca", "problema", "erro", "horrivel", "decepção",
    "decepcao", "bad", "worst", "hate", "terrible", "awful", "poor", "scam",
    "ugly", "boring", "disappointed", "disappointing", "expensive",
}

POSITIVE_EMOJIS = {"😍", "❤️", "❤", "🔥", "👍", "😊", "🥰", "😁", "👏", "💯", "✨", "🙌", "😘"}
NEGATIVE_EMOJIS = {"😡", "👎", "😢", "😭", "💔", "😠", "🤮", "😒", "😞", "😤"}

OPENAI_CHAT_URL = "https://api.openai.com/v1/chat/completions"
GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_OPENAI_CHAT_MODEL = "gpt-6-luna"
DEFAULT_GROQ_CHAT_MODEL = "llama-3.1-8b-instant"


def analyze_creative(
    *,
    caption: str | None,
    transcript: str | None,
    comments: Iterable[ReelComment] | None = None,
    analyze_llm: bool = False,
    llm_fn=None,
) -> dict[str, Any]:
    comment_list = list(comments or [])
    content_text = "\n".join(part for part in (caption or "", transcript or "") if part)
    comment_texts = [comment.text for comment in comment_list if comment.text]
    combined = "\n".join(part for part in (content_text, *comment_texts) if part)

    content_mining = mine_text(content_text)
    comment_mining = mine_text("\n".join(comment_texts)) if comment_texts else None
    questions = extract_audience_questions(comment_list)
    content_sentiment = score_sentiment(content_text)
    comment_items = [
        {
            "author": comment.author,
            "text": comment.text,
            "likes": comment.likes,
            **score_sentiment(comment.text),
        }
        for comment in comment_list
    ]
    comment_sentiment = aggregate_sentiment(comment_items) if comment_items else None
    overall_source = comment_items if comment_items else (
        [content_sentiment] if content_text.strip() else []
    )

    payload: dict[str, Any] = {
        "keywords": content_mining["keywords"] if not comment_mining else _merge_ranked(
            content_mining["keywords"], comment_mining["keywords"]
        ),
        "bigrams": content_mining["bigrams"] if not comment_mining else _merge_ranked(
            content_mining["bigrams"], comment_mining["bigrams"]
        ),
        "hashtags": _unique(content_mining["hashtags"] + (comment_mining["hashtags"] if comment_mining else [])),
        "cta_triggers": _unique(
            detect_cta_triggers(content_text) + detect_cta_triggers("\n".join(comment_texts))
        ),
        "content": content_mining,
        "comments": comment_mining,
        "audience_questions": questions,
        "content_sentiment": content_sentiment,
        "comment_sentiment": comment_sentiment,
        "sentiment": aggregate_sentiment(overall_source) if overall_source else empty_sentiment(),
        "llm": None,
        "llm_error": None,
    }

    if analyze_llm:
        runner = llm_fn or summarize_with_llm
        try:
            payload["llm"] = runner(
                caption=caption or "",
                transcript=transcript or "",
                comments=comment_list,
                analytics=payload,
            )
        except Exception as exc:  # LLM is optional: never fail the Reel
            payload["llm_error"] = str(exc)
    return payload


def mine_text(text: str, *, top_n: int = 10) -> dict[str, Any]:
    cleaned = URL_RE.sub(" ", text or "")
    hashtags = _unique(f"#{tag.lower()}" for tag in HASHTAG_RE.findall(cleaned))
    tokens = tokenize(cleaned)
    keywords = Counter(tokens).most_common(top_n)
    bigrams = Counter(
        f"{left} {right}" for left, right in zip(tokens, tokens[1:])
    ).most_common(top_n)
    return {
        "keywords": [{"term": term, "count": count} for term, count in keywords],
        "bigrams": [{"term": term, "count": count} for term, count in bigrams],
        "hashtags": hashtags,
        "cta_triggers": detect_cta_triggers(text or ""),
    }


def tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    for raw in TOKEN_RE.findall(URL_RE.sub(" ", text or "").lower()):
        if raw in STOPWORDS or raw.startswith("http"):
            continue
        tokens.append(raw)
    return tokens


def detect_cta_triggers(text: str) -> list[str]:
    lowered = (text or "").lower()
    found: list[str] = []
    for pattern in CTA_PATTERNS:
        if re.search(rf"(?<!\w){re.escape(pattern)}(?!\w)", lowered):
            found.append(pattern)
    return found


def extract_audience_questions(comments: Iterable[ReelComment], *, limit: int = 8) -> list[dict[str, Any]]:
    questions: list[ReelComment] = []
    for comment in comments:
        if _looks_like_question(comment.text):
            questions.append(comment)
    questions.sort(key=lambda item: item.likes or 0, reverse=True)
    return [
        {
            "text": item.text,
            "author": item.author,
            "likes": item.likes,
            "published_at": item.published_at,
        }
        for item in questions[:limit]
    ]


def score_sentiment(text: str) -> dict[str, Any]:
    raw = text or ""
    tokens = TOKEN_RE.findall(raw.lower())
    score = 0.0
    hits = 0
    previous = ""
    for token in tokens:
        polarity = 0
        if token in POSITIVE_WORDS:
            polarity = 1
        elif token in NEGATIVE_WORDS:
            polarity = -1
        if polarity:
            if previous in NEGATIONS:
                polarity *= -1
            score += polarity
            hits += 1
        previous = token

    for emoji in POSITIVE_EMOJIS:
        count = raw.count(emoji)
        if count:
            score += count
            hits += count
    for emoji in NEGATIVE_EMOJIS:
        count = raw.count(emoji)
        if count:
            score -= count
            hits += count

    normalized = 0.0 if hits == 0 else max(-1.0, min(1.0, score / hits))
    return {
        "label": label_for_score(normalized),
        "score": round(normalized, 3),
    }


def aggregate_sentiment(items: Iterable[dict[str, Any]]) -> dict[str, Any]:
    rows = list(items)
    counts = {"positive": 0, "neutral": 0, "negative": 0}
    scores: list[float] = []
    for item in rows:
        label = str(item.get("label") or "neutral")
        if label not in counts:
            label = "neutral"
        counts[label] += 1
        try:
            scores.append(float(item.get("score") or 0.0))
        except (TypeError, ValueError):
            scores.append(0.0)
    total = len(rows)
    average = round(sum(scores) / total, 3) if total else 0.0
    percents = {
        key: round((value / total) * 100, 1) if total else 0.0
        for key, value in counts.items()
    }
    return {
        "positive": {"count": counts["positive"], "percent": percents["positive"]},
        "neutral": {"count": counts["neutral"], "percent": percents["neutral"]},
        "negative": {"count": counts["negative"], "percent": percents["negative"]},
        "average_score": average,
        "overall_label": label_for_score(average) if total else "neutral",
        "sample_size": total,
    }


def empty_sentiment() -> dict[str, Any]:
    return aggregate_sentiment([])


def label_for_score(score: float) -> str:
    if score >= 0.15:
        return "positive"
    if score <= -0.15:
        return "negative"
    return "neutral"


def summarize_with_llm(
    *,
    caption: str,
    transcript: str,
    comments: list[ReelComment],
    analytics: dict[str, Any],
) -> dict[str, Any]:
    provider, api_key, url, model = _resolve_llm_provider()
    prompt = _llm_prompt(caption, transcript, comments, analytics)
    payload = {
        "model": model,
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": (
                    "Você analisa criativos de Reels. Responda só JSON em português (PT-BR) "
                    "com as chaves hook_analysis, audience_sentiment_summary, top_objections, "
                    "creative_angles. Os valores de texto devem estar em português do Brasil."
                ),
            },
            {"role": "user", "content": prompt},
        ],
    }
    try:
        response = post_json(
            url,
            payload,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=45,
        )
    except HttpError as exc:
        raise RuntimeError(str(exc)) from exc

    content = (
        ((response.get("choices") or [{}])[0].get("message") or {}).get("content")
        or ""
    )
    parsed = _parse_llm_json(content)
    parsed["provider"] = provider
    parsed["model"] = model
    return parsed


def _resolve_llm_provider() -> tuple[str, str, str, str]:
    groq = os.environ.get("GROQ_API_KEY")
    if groq:
        model = os.environ.get("GROQ_CHAT_MODEL") or DEFAULT_GROQ_CHAT_MODEL
        return "groq", groq, GROQ_CHAT_URL, model
    openai = os.environ.get("OPENAI_API_KEY")
    if openai:
        model = os.environ.get("OPENAI_CHAT_MODEL") or DEFAULT_OPENAI_CHAT_MODEL
        return "openai", openai, OPENAI_CHAT_URL, model
    raise RuntimeError(
        " --analyze-llm exige GROQ_API_KEY ou OPENAI_API_KEY.".strip()
    )


def _llm_prompt(
    caption: str,
    transcript: str,
    comments: list[ReelComment],
    analytics: dict[str, Any],
) -> str:
    sample = [
        f"- @{comment.author or 'anon'} ({comment.likes or 0} likes): {comment.text}"
        for comment in comments[:12]
    ]
    keywords = ", ".join(item["term"] for item in (analytics.get("keywords") or [])[:8])
    sentiment = analytics.get("sentiment") or {}
    return (
        f"Caption:\n{caption[:800]}\n\n"
        f"Transcript:\n{transcript[:1200]}\n\n"
        f"Comentários:\n{chr(10).join(sample) or '(nenhum)'}\n\n"
        f"Palavras-chave: {keywords or 'n/d'}\n"
        f"Sentimento local: {sentiment.get('overall_label')} "
        f"(score {sentiment.get('average_score')})\n"
        "Gere um resumo curto e acionável para replicar o criativo. "
        "Responda o JSON de análise em português (PT-BR)."
    )


def _parse_llm_json(content: str) -> dict[str, Any]:
    text = (content or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?", "", text).strip()
        text = re.sub(r"```$", "", text).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError("A API devolveu um resumo que não é JSON válido.") from exc
    if not isinstance(parsed, dict):
        raise RuntimeError("A API devolveu um resumo em formato inesperado.")
    return {
        "hook_analysis": str(parsed.get("hook_analysis") or "").strip(),
        "audience_sentiment_summary": str(parsed.get("audience_sentiment_summary") or "").strip(),
        "top_objections": _as_str_list(parsed.get("top_objections")),
        "creative_angles": _as_str_list(parsed.get("creative_angles")),
    }


def _looks_like_question(text: str) -> bool:
    lowered = (text or "").strip().lower()
    if not lowered:
        return False
    if "?" in lowered:
        return True
    return any(re.search(rf"(?<!\w){re.escape(marker)}(?!\w)", lowered) for marker in QUESTION_MARKERS)


def _merge_ranked(left: list[dict[str, Any]], right: list[dict[str, Any]], *, top_n: int = 10) -> list[dict[str, Any]]:
    counts: Counter[str] = Counter()
    for item in list(left) + list(right):
        counts[str(item.get("term"))] += int(item.get("count") or 0)
    return [{"term": term, "count": count} for term, count in counts.most_common(top_n)]


def _unique(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        ordered.append(value)
    return ordered


def _as_str_list(value: Any) -> list[str]:
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]
