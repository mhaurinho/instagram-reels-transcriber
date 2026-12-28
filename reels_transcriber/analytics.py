"""Lightweight PT-BR/EN text mining, lexicon sentiment, and optional multimodal LLM summary."""

from __future__ import annotations

import base64
import json
import os
import re
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

from .http import HttpError, post_json
from .models import ReelComment, utc_now_iso
from .stats import (
    age_adjusted_velocity,
    compute_pmi_bigrams,
    controversy_index,
    deduplicate_comments,
    sentiment_entropy,
    speech_wpm,
    unique_commenter_ratio,
    wilson_interval,
)

URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
HASHTAG_RE = re.compile(r"#([\wÀ-ÿ]+)", re.UNICODE)
MENTION_EXTRACT_RE = re.compile(r"(?<![A-Za-z0-9._%+-])@([A-Za-z0-9._]{1,30})", re.UNICODE)
MENTION_RE = re.compile(r"@[A-Za-z0-9._]+", re.UNICODE)
SEGMENT_SPLIT_RE = re.compile(r"[.,!?;:\n\r()\[\]{}\"“”؟،؛।]+")
TOKEN_RE = re.compile(r"[^\W\d_]{2,}", re.UNICODE)
ARABIC_DIACRITICS_RE = re.compile(r"[\u064b-\u065f\u0670\u0640]")
ELONGATED_NOISE_RE = re.compile(r"(.)\1{3,}")
SENTIMENT_TOKEN_RE = re.compile(r"[A-Za-zÀ-ÿ]+(?:'[A-Za-zÀ-ÿ]+)?", re.UNICODE)
CLAUSE_SPLIT_RE = re.compile(r"[.!?;:\n\r؟]+")
GREETING_RE = re.compile(
    r"\b(?:bom\s+dia|boa\s+tarde|boa\s+noite|good\s+morning|good\s+afternoon|good\s+evening)\b",
    re.IGNORECASE,
)

STOPWORDS = {
    # PT-BR
    "a", "ao", "aos", "aquela", "aquele", "aquilo", "as", "até", "ate", "agora",
    "ai", "aí", "ainda", "ali", "antes", "aqui", "assim", "bem", "cada", "coisa",
    "com", "como", "da", "das", "de", "dela", "dele", "depois", "dessa", "desse",
    "desta", "deste", "dia", "disso", "do", "dos", "e", "eh", "ela", "elas",
    "ele", "eles", "em", "então", "entao", "entre", "era", "essa", "esse", "esta",
    "está", "estão", "estao", "estou", "este", "eu", "faz", "fazer", "foi",
    "for", "gente", "ha", "há", "hoje", "isso", "isto", "ja", "já", "kk", "kkk",
    "kkkk", "la", "lá", "lhe", "mais", "mas", "me", "mesma", "mesmo", "meu",
    "minha", "muita", "muitas", "muito", "muitos", "na", "nada", "nao", "não",
    "nas", "ne", "né", "nem", "nessa", "nesse", "nesta", "neste", "nisso",
    "no", "nos", "nossa", "nosso", "nós", "num", "numa", "o", "oi", "ola",
    "olá", "onde", "os", "ou", "outra", "outras", "outro", "outros", "para",
    "pela", "pelas", "pelo", "pelos", "pode", "por", "porque", "porquê", "pq",
    "pra", "pro", "quais", "qual", "quando", "quanta", "quantas", "quanto",
    "quantos", "que", "quem", "quer", "quero", "rs", "rsrs", "sao", "são",
    "se", "sem", "sempre", "ser", "seu", "sim", "sobre", "so", "só", "sua",
    "tá", "ta", "tambem", "também", "tão", "tao", "tb", "tbm", "te", "tem",
    "tenho", "ter", "teu", "tinha", "tipo", "to", "tô", "toda", "todas", "todo",
    "todos", "tu", "tua", "tudo", "um", "uma", "vai", "vc", "vcs", "vez", "você",
    "vocês", "voce", "voces", "vos", "vou", "à", "às", "é", "haha", "hahaha",
    # EN
    "the", "and", "for", "are", "but", "not", "you", "your", "with", "this",
    "that", "from", "they", "them", "their", "was", "were", "have", "has",
    "had", "will", "would", "can", "could", "should", "about", "into", "than",
    "then", "just", "our", "out", "all", "any", "been", "being", "its", "it",
    "is", "am", "be", "in", "on", "at", "to", "of", "as", "by", "or", "an",
    "if", "so", "do", "does", "did", "no", "up", "my", "me", "we", "he",
    "she", "his", "her", "us", "go", "got", "get", "now", "here", "there",
    "some", "like", "one", "more", "much", "really", "over", "make", "made",
    "even", "still", "back", "know", "what", "when", "where", "who", "why",
    "how", "too", "very", "also", "only", "don", "doesn", "didn", "isn",
    "wasn", "aren", "won", "cant", "dont", "doesnt", "didnt", "isnt", "wasnt",
    "arent", "wont", "re", "ll", "ve", "im", "thats", "youre", "theyre",
    "it's", "i'm", "don't", "can't", "won't", "doesn't", "didn't", "isn't",
    "aren't", "wasn't", "weren't", "you're", "they're", "we're", "that's",
    "there's", "she's", "he's",
    # Filler / interjeições curtas comuns
    "ah", "eh", "oh", "uh", "hm", "hmm", "um", "iw",
    # AR (básico)
    "في", "من", "على", "إلى", "الى", "عن", "مع", "هذا", "هذه", "التي", "الذي",
    "كان", "كانت", "ما", "لا", "يا", "أن", "ان", "أو", "او", "هل", "كل", "قد",
    "لم", "لن", "حتى", "بس", "اللي", "ده", "دي", "مش", "أنا", "انا", "أنت",
    "انت", "هو", "هي", "هم", "نحن", "لك", "لها", "له", "فيها", "فيه", "عليه",
    "عليك", "ولو", "لو", "إذا", "اذا", "ثم", "لكن", "بين", "عند", "غير", "بعد",
    "قبل", "فوق", "تحت", "وأن", "وأنا", "سوى", "أيضا", "أيضاً",
    # RU (básico)
    "и", "в", "на", "с", "не", "что", "это", "как", "а", "но", "по", "из",
    "за", "от", "к", "у", "о", "же", "то", "я", "ты", "он", "она", "мы",
    "они", "бы", "для", "его", "ее", "их",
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
    "salve",
    "save",
    "compartilha",
    "compartilhe",
    "share",
    "segue",
    "follow",
    "clica",
    "clique",
    "click",
)

QUESTION_START_RE = re.compile(
    r"^(?:quanto|quanta|quantos|quantas|onde|aonde|qual|quais|por\s+que|"
    r"como\s+(?:faz|faço|faco|funciona|posso|eu|usar|acesso|acessar|conseguir|comprar|instalar|começo|comeco|saber|que\s+faz)|"
    r"quando\s+(?:vai|sai|abre|chega|posso|começa|comeca|termina|volta)|"
    r"how\s+(?:much|many|do|does|did|can|could|to|is|are|was|were)|"
    r"what\s+(?:is|are|was|were|do|does|did|will|can|should|price|cost|about|time)|"
    r"where\s+(?:is|are|can|do|does|did|to)|"
    r"when\s+(?:is|are|was|were|do|does|did|will|can|should)|"
    r"why\s+(?:is|are|was|were|do|does|did|can|not|don't|doesn't)|"
    r"which\s+(?:is|are|one|do|does|did)|"
    r"is\s+there|are\s+there|do\s+you|does\s+it|can\s+i|can\s+you|are\s+they)\b",
    re.IGNORECASE,
)

EXCLAMATION_FALSE_QUESTION_RE = re.compile(
    r"^(?:what\s+a\b|how\s+(?:cute|sweet|cool|nice|amazing|awesome|adorable|lovely|great|good|bad)\b|"
    r"como\s+(?:sempre|eu\s+amo|eu\s+gosto|é\s+bom|e\s+bom|ficou)\b)",
    re.IGNORECASE,
)

NEGATIONS = {
    "não", "nao", "nunca", "jamais", "nem", "sem", "nenhum", "nenhuma", "tampouco",
    "not", "never", "no", "none", "without", "n't",
    "don't", "dont", "doesn't", "doesnt", "didn't", "didnt",
    "can't", "cant", "won't", "wont", "isn't", "isnt",
    "aren't", "arent", "wasn't", "wasnt", "weren't", "werent",
}

NEGATION_WINDOW = 3

POSITIVE_WORDS = {
    "bom", "boa", "ótimo", "otimo", "ótima", "otima", "ótimos", "otimos", "ótimas",
    "otimas", "excelente", "excelentes", "incrível", "incrivel", "amei", "amo",
    "amor", "adorei", "adoro", "gostei", "curti", "salvei", "top", "perfeito",
    "perfeita", "lindo", "linda", "maravilhoso", "maravilhosa", "show", "sucesso",
    "feliz", "melhor", "recomendo", "útil", "util", "obrigado", "obrigada",
    "parabéns", "parabens", "brabo", "braba", "fera", "genial", "sensacional",
    "fantástico", "fantastico", "massa", "maneiro", "funciona", "funcionou",
    "entendeu",
    "good", "great", "love", "loved", "adore", "amazing", "awesome", "perfect",
    "best", "excellent", "happy", "nice", "cool", "helpful", "thanks", "thank",
    "cute", "cuter", "cutest", "adorable", "delightful", "beautiful", "sweet",
    "lovely", "wonderful", "work", "works", "fire",
}

NEGATIVE_WORDS = {
    "ruim", "péssimo", "pessimo", "péssima", "pessima", "horrível", "horrivel",
    "odeio", "ódio", "odio", "lixo", "fraco", "fraca", "triste", "raiva", "caro",
    "golpe", "fraude", "enganacao", "enganação", "mentira", "fake", "pior",
    "problema", "problemas", "erro", "decepção", "decepcao", "travado", "travando",
    "excluída", "excluida", "cancelou", "cancelar", "loucura", "desgraça",
    "desgraca", "atrasado",
    "bug", "crash", "broken", "bad", "worst", "hate", "terrible", "awful", "poor",
    "scam", "ugly", "boring", "disappointed", "disappointing", "expensive",
}

NEGATIVE_PHRASES = (
    "não abre",
    "nao abre",
    "não carrega",
    "nao carrega",
    "não deixam",
    "nao deixam",
    "não vale a pena",
    "nao vale a pena",
    "sem minha permissão",
    "sem minha permissao",
)

POSITIVE_EMOJIS = {"😍", "❤", "🔥", "👍", "😊", "🥰", "😁", "👏", "💯", "✨", "🙌", "😘"}
NEGATIVE_EMOJIS = {"😡", "👎", "😢", "😭", "💔", "😠", "🤮", "😒", "😞", "😤"}

OPENAI_CHAT_URL = "https://api.openai.com/v1/chat/completions"
GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_OPENAI_CHAT_MODEL = "gpt-6-luna"
DEFAULT_GROQ_CHAT_MODEL = "llama-3.1-8b-instant"
MAX_VISION_FRAMES = 4
VISION_FRAME_SUFFIXES = {".jpg", ".jpeg"}
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_LLM_COMMENTS = 24
INTENT_LABELS = (
    "praise",
    "question",
    "objection",
    "support_complaint",
    "cta_request",
    "tag_friend",
    "spam",
    "neutral",
)
MAX_CLASSIFY_COMMENTS = 50


def analyze_creative(
    *,
    caption: str | None,
    transcript: str | None,
    comments: Iterable[ReelComment] | None = None,
    analyze_llm: bool = False,
    classify_comments: bool = False,
    llm_fn=None,
    classify_fn=None,
    frames: Iterable[str | Path] | None = None,
    duration: float | None = None,
    likes: int | None = None,
    comment_count: int | None = None,
    published_at: str | None = None,
    captured_at: str | None = None,
    media_metrics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    comment_list = list(comments or [])
    unique_comments, duplicate_comments_filtered = deduplicate_comments(comment_list)
    frame_list = [Path(frame) for frame in (frames or [])]
    content_parts = [part for part in (caption or "", transcript or "") if part]
    content_text = "\n".join(content_parts)
    comment_texts = [comment.text for comment in unique_comments if comment.text]

    content_mining = mine_segments(content_parts)
    comment_mining = mine_segments(comment_texts) if comment_texts else None
    all_mining = (
        mine_segments(content_parts + comment_texts) if comment_texts else content_mining
    )
    all_segments = [
        seg
        for text in (content_parts + comment_texts)
        for seg in _tokenize_segments(text)
    ]
    pmi_bigrams = compute_pmi_bigrams(all_segments, min_count=2, top_n=10)
    questions = extract_audience_questions(unique_comments)
    content_sentiment = score_sentiment(content_text)
    comment_items = [
        {
            "author": comment.author,
            "text": comment.text,
            "likes": comment.likes,
            **score_sentiment(comment.text),
        }
        for comment in unique_comments
    ]
    comment_sentiment = aggregate_sentiment(comment_items) if comment_items else None
    overall_source = comment_items if comment_items else (
        [content_sentiment] if content_text.strip() else []
    )
    sentiment_summary = aggregate_sentiment(overall_source) if overall_source else empty_sentiment()
    comment_ctas = detect_cta_triggers("\n".join(comment_texts)) if comment_texts else []
    content_mentions = extract_mentions(content_text)
    all_mentions = _unique(content_mentions + extract_mentions("\n".join(comment_texts)))

    sample_n = int(sentiment_summary.get("sample_size") or 0)
    pos_count = int((sentiment_summary.get("positive") or {}).get("count") or 0)
    neu_count = int((sentiment_summary.get("neutral") or {}).get("count") or 0)
    neg_count = int((sentiment_summary.get("negative") or {}).get("count") or 0)
    neg_pct = float((sentiment_summary.get("negative") or {}).get("percent") or 0.0)
    reply_count = sum(1 for comment in unique_comments if comment.is_reply)
    reply_ratio = (reply_count / len(unique_comments)) if unique_comments else 0.0
    effective_comment_count = comment_count if comment_count is not None else (
        len(comment_list) if comment_list else None
    )
    hook_text = " ".join(part.splitlines()[0] for part in content_parts if part.strip()).strip()
    wpm = speech_wpm(transcript, duration)
    media_info = dict(media_metrics or {})
    if wpm is not None:
        media_info["wpm"] = wpm
    stats_payload: dict[str, Any] = {
        "duplicate_comments_filtered": duplicate_comments_filtered,
        "positive_wilson_95": wilson_interval(pos_count, sample_n),
        "negative_wilson_95": wilson_interval(neg_count, sample_n),
        "sentiment_entropy": sentiment_entropy(pos_count, neu_count, neg_count),
        "unique_commenters": unique_commenter_ratio(comment_list),
        "has_question_hook": _looks_like_question(hook_text),
        "controversy": controversy_index(
            comment_count=effective_comment_count,
            likes=likes,
            negative_percent=neg_pct if comment_sentiment else 0.0,
            reply_ratio=reply_ratio,
        ),
        "age_velocity": age_adjusted_velocity(
            likes=likes,
            comment_count=effective_comment_count,
            published_at=published_at,
            captured_at=captured_at or utc_now_iso(),
        ),
        "wpm": wpm,
    }

    payload: dict[str, Any] = {
        "keywords": all_mining["keywords"],
        "bigrams": all_mining["bigrams"],
        "pmi_bigrams": pmi_bigrams,
        "hashtags": all_mining["hashtags"],
        "mentions": all_mentions,
        "content_mentions": content_mentions,
        # CTAs do criativo vêm só de caption + transcript; menções em comentários ficam separadas.
        "cta_triggers": content_mining["cta_triggers"],
        "comment_cta_mentions": comment_ctas,
        "content": content_mining,
        "comments": comment_mining,
        "audience_questions": questions,
        "content_sentiment": content_sentiment,
        "comment_sentiment": comment_sentiment,
        "sentiment": sentiment_summary,
        "media": media_info,
        "stats": stats_payload,
        "comment_intents": None,
        "intent_error": None,
        "llm": None,
        "llm_error": None,
    }

    if classify_comments and comment_list:
        classifier = classify_fn or classify_comments_with_llm
        try:
            intent_result = classifier(
                caption=caption or "",
                comments=comment_list[:MAX_CLASSIFY_COMMENTS],
            )
            payload["comment_intents"] = intent_result
            for item in intent_result.get("items") or []:
                idx = item.get("index")
                if isinstance(idx, int) and 0 <= idx < len(comment_list):
                    comment_list[idx].intent = item.get("intent")
                    comment_list[idx].is_ironic = bool(item.get("is_ironic", False))
        except Exception as exc:
            payload["intent_error"] = str(exc)

    if analyze_llm:
        runner = llm_fn or summarize_with_llm
        try:
            payload["llm"] = runner(
                caption=caption or "",
                transcript=transcript or "",
                comments=comment_list,
                analytics=payload,
                frames=[str(frame) for frame in frame_list],
            )
        except Exception as exc:  # LLM is optional: never fail the Reel
            payload["llm_error"] = str(exc)
    return payload


def mine_text(text: str, *, top_n: int = 10) -> dict[str, Any]:
    return mine_segments([text or ""], top_n=top_n)


def mine_segments(texts: Iterable[str], *, top_n: int = 10) -> dict[str, Any]:
    raw_list = [str(text or "") for text in texts if str(text or "").strip()]
    hashtags = _unique(
        f"#{tag.lower()}" for text in raw_list for tag in HASHTAG_RE.findall(URL_RE.sub(" ", text))
    )
    token_counter: Counter[str] = Counter()
    bigram_counter: Counter[str] = Counter()
    for text in raw_list:
        for segment_tokens in _tokenize_segments(text):
            token_counter.update(segment_tokens)
            for left, right in zip(segment_tokens, segment_tokens[1:]):
                bigram_counter[f"{left} {right}"] += 1
    return {
        "keywords": [{"term": term, "count": count} for term, count in token_counter.most_common(top_n)],
        "bigrams": [{"term": term, "count": count} for term, count in bigram_counter.most_common(top_n)],
        "hashtags": hashtags,
        "cta_triggers": detect_cta_triggers("\n".join(raw_list)),
    }


def tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    for segment_tokens in _tokenize_segments(text):
        tokens.extend(segment_tokens)
    return tokens


def _tokenize_segments(text: str) -> list[list[str]]:
    normalized = _normalize_text(text)
    cleaned = URL_RE.sub(" . ", normalized)
    cleaned = HASHTAG_RE.sub(" . ", cleaned)
    cleaned = MENTION_RE.sub(" . ", cleaned)
    segments: list[list[str]] = []
    for segment in SEGMENT_SPLIT_RE.split(cleaned.lower()):
        seg_tokens = [
            raw
            for raw in TOKEN_RE.findall(segment)
            if raw not in STOPWORDS
            and not raw.startswith("http")
            and not ELONGATED_NOISE_RE.search(raw)
        ]
        if seg_tokens:
            segments.append(seg_tokens)
    return segments


def _normalize_text(text: str) -> str:
    cleaned = (text or "").replace("\u2019", "'").replace("\u2018", "'")
    return ARABIC_DIACRITICS_RE.sub("", cleaned)


def extract_mentions(text: str) -> list[str]:
    """Extrai @handles únicos em lowercase sem capturar e-mails."""
    cleaned = URL_RE.sub(" ", text or "")
    handles: list[str] = []
    for raw in MENTION_EXTRACT_RE.findall(cleaned):
        handle = raw.rstrip(".").lower()
        if handle:
            handles.append(handle)
    return _unique(handles)


def _strip_emoji_selectors(text: str) -> str:
    return (text or "").replace("\ufe0f", "").replace("\ufe0e", "")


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
    raw = _normalize_text(text or "")
    raw_lower = GREETING_RE.sub(" ", raw.lower())
    score = 0.0
    hits = 0

    for phrase in NEGATIVE_PHRASES:
        if phrase in raw_lower:
            score -= 1.0
            hits += 1
            raw_lower = raw_lower.replace(phrase, " ")

    for clause in CLAUSE_SPLIT_RE.split(raw_lower):
        tokens = SENTIMENT_TOKEN_RE.findall(clause)
        negation_ttl = 0
        for token in tokens:
            if token in NEGATIONS or token.endswith("n't"):
                negation_ttl = NEGATION_WINDOW
                continue

            polarity = 0
            if token in POSITIVE_WORDS:
                polarity = 1
            elif token in NEGATIVE_WORDS:
                polarity = -1

            if polarity:
                if negation_ttl > 0:
                    polarity *= -1
                    negation_ttl = 0
                score += polarity
                hits += 1
            elif negation_ttl > 0:
                negation_ttl -= 1

    emoji_text = _strip_emoji_selectors(raw)
    for emoji in POSITIVE_EMOJIS:
        count = emoji_text.count(emoji)
        if count:
            score += count
            hits += count
    for emoji in NEGATIVE_EMOJIS:
        count = emoji_text.count(emoji)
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
    frames: Iterable[str | Path] | None = None,
) -> dict[str, Any]:
    frame_paths = _existing_image_paths(frames)
    provider, api_key, url, model = _resolve_llm_provider(has_images=bool(frame_paths))
    use_vision = bool(frame_paths) and _model_supports_vision(provider, model)
    image_urls = encode_frame_data_urls(frame_paths) if use_vision else []
    prompt = _llm_prompt(
        caption,
        transcript,
        comments,
        analytics,
        has_frames=bool(image_urls),
    )
    system_content = (
        "Você analisa criativos de Reels. Responda só JSON em português (PT-BR) "
        "com as chaves hook_analysis, audience_sentiment_summary, top_objections, "
        "creative_angles, visual_hook, on_screen_text, pacing_notes. "
        "Os valores de texto devem estar em português do Brasil. "
        "Se houver frames, use-os para o gancho visual, o texto na tela e o ritmo."
    )
    payload = _build_chat_payload(
        provider=provider,
        model=model,
        system_content=system_content,
        user_content=_user_message_content(prompt, image_urls),
    )
    try:
        response = post_json(
            url,
            payload,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=60 if image_urls else 45,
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
    parsed["frames_sent"] = len(image_urls)
    return parsed


def _openai_is_reasoning_model(model: str) -> bool:
    normalized = (model or "").strip().lower()
    return normalized.startswith(("gpt-6", "gpt-5", "o1", "o3", "o4"))


def _openai_supports_reasoning_none(model: str) -> bool:
    normalized = (model or "").strip().lower()
    return normalized.startswith("gpt-6")


def _model_supports_vision(provider: str, model: str) -> bool:
    if provider != "openai":
        return False
    normalized = (model or "").strip().lower()
    return normalized.startswith(("gpt-6", "gpt-5", "gpt-4o", "gpt-4.1"))


def _build_chat_payload(
    *,
    provider: str,
    model: str,
    system_content: str,
    user_content: str | list[dict[str, Any]],
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_content},
            {"role": "user", "content": user_content},
        ],
    }
    if provider == "openai" and _openai_is_reasoning_model(model):
        # gpt-6-luna rejeita temperature != 1 quando reasoning_effort está ativo (padrão: medium).
        if _openai_supports_reasoning_none(model):
            payload["reasoning_effort"] = "none"
            payload["temperature"] = 0.2
    else:
        payload["temperature"] = 0.2
    return payload


def _existing_image_paths(frames: Iterable[str | Path] | None) -> list[Path]:
    valid: list[Path] = []
    for item in frames or []:
        path = Path(item)
        if not path.is_file():
            continue
        if path.suffix.lower() not in VISION_FRAME_SUFFIXES:
            continue
        try:
            if path.stat().st_size > MAX_IMAGE_BYTES:
                continue
        except OSError:
            continue
        valid.append(path)
    return valid


def _resolve_llm_provider(*, has_images: bool = False) -> tuple[str, str, str, str]:
    groq = os.environ.get("GROQ_API_KEY")
    openai = os.environ.get("OPENAI_API_KEY")
    if has_images and openai:
        model = os.environ.get("OPENAI_CHAT_MODEL") or DEFAULT_OPENAI_CHAT_MODEL
        if _model_supports_vision("openai", model):
            return "openai", openai, OPENAI_CHAT_URL, model
    if groq:
        model = os.environ.get("GROQ_CHAT_MODEL") or DEFAULT_GROQ_CHAT_MODEL
        return "groq", groq, GROQ_CHAT_URL, model
    if openai:
        model = os.environ.get("OPENAI_CHAT_MODEL") or DEFAULT_OPENAI_CHAT_MODEL
        return "openai", openai, OPENAI_CHAT_URL, model
    raise RuntimeError("--analyze-llm exige GROQ_API_KEY ou OPENAI_API_KEY.")


def _select_llm_comment_sample(
    comments: list[ReelComment],
    *,
    limit: int = MAX_LLM_COMMENTS,
) -> list[tuple[ReelComment, dict[str, Any]]]:
    """Seleciona amostra balanceada (top likes, negativos, positivos e perguntas) para o LLM."""
    if not comments or limit <= 0:
        return []
    scored = [(comment, score_sentiment(comment.text)) for comment in comments]
    selected: list[tuple[ReelComment, dict[str, Any]]] = []
    seen_indices: set[int] = set()

    def _add_indices(indices: list[int], quota: int) -> None:
        added = 0
        for idx in indices:
            if idx in seen_indices or len(selected) >= limit:
                continue
            seen_indices.add(idx)
            selected.append(scored[idx])
            added += 1
            if added >= quota:
                break

    by_likes = sorted(range(len(scored)), key=lambda i: scored[i][0].likes or 0, reverse=True)
    negatives = sorted(
        [i for i in range(len(scored)) if scored[i][1]["label"] == "negative"],
        key=lambda i: (scored[i][1]["score"], -(scored[i][0].likes or 0)),
    )
    positives = sorted(
        [i for i in range(len(scored)) if scored[i][1]["label"] == "positive"],
        key=lambda i: (-(scored[i][0].likes or 0), -scored[i][1]["score"]),
    )
    questions = sorted(
        [i for i in range(len(scored)) if _looks_like_question(scored[i][0].text)],
        key=lambda i: scored[i][0].likes or 0,
        reverse=True,
    )

    _add_indices(by_likes, quota=6)
    _add_indices(negatives, quota=6)
    _add_indices(positives, quota=4)
    _add_indices(questions, quota=4)
    _add_indices(by_likes, quota=limit)
    return selected


def _llm_prompt(
    caption: str,
    transcript: str,
    comments: list[ReelComment],
    analytics: dict[str, Any],
    *,
    has_frames: bool = False,
) -> str:
    sampled = _select_llm_comment_sample(comments)
    sample = []
    for comment, sent in sampled:
        reply_tag = f" [resposta a @{comment.parent_author}]" if comment.is_reply and comment.parent_author else ""
        sample.append(
            f"- @{comment.author or 'anon'} ({comment.likes or 0} likes, {sent['label']} {sent['score']:+.2f}){reply_tag}: {comment.text}"
        )
    keywords = ", ".join(item["term"] for item in (analytics.get("keywords") or [])[:8])
    sentiment = analytics.get("sentiment") or {}
    dist_note = ""
    if comments:
        pos = (sentiment.get("positive") or {}).get("count", 0)
        neu = (sentiment.get("neutral") or {}).get("count", 0)
        neg = (sentiment.get("negative") or {}).get("count", 0)
        dist_note = (
            f"Total coletado: {len(comments)} comentários "
            f"({pos} positivos / {neu} neutros / {neg} negativos); "
            f"amostra abaixo: {len(sample)} (prioriza likes, negativos, positivos e perguntas).\n"
        )
    media_info = analytics.get("media") or {}
    stats_info = analytics.get("stats") or {}
    measured_bits: list[str] = []
    if media_info.get("scene_cuts") is not None:
        measured_bits.append(
            f"cortes={media_info['scene_cuts']} ({media_info.get('cuts_per_min')} cortes/min, "
            f"1º corte={media_info.get('first_cut_sec')}s, ritmo={media_info.get('pacing_label')})"
        )
    if media_info.get("leading_silence_sec") is not None:
        measured_bits.append(f"silêncio_inicial={media_info['leading_silence_sec']}s")
    if stats_info.get("wpm") is not None:
        measured_bits.append(f"fala={stats_info['wpm']} WPM")
    controversy = stats_info.get("controversy") or {}
    if controversy.get("score") is not None:
        measured_bits.append(
            f"controvérsia={controversy['score']}/100 ({controversy.get('level')}, "
            f"comments/likes={controversy.get('comment_to_like_ratio')})"
        )
    metrics_note = (
        f"Métricas objetivas medidas: {'; '.join(measured_bits)}.\n"
        if measured_bits
        else ""
    )
    vision_note = (
        "Há frames do Reel anexados. Descreva o gancho visual, o texto na tela e o ritmo.\n"
        if has_frames
        else "Não há frames. Preencha visual_hook, on_screen_text e pacing_notes só com o que o texto permitir.\n"
    )
    return (
        f"Caption:\n{caption[:800]}\n\n"
        f"Transcript:\n{transcript[:1200]}\n\n"
        f"{dist_note}"
        f"Comentários:\n{chr(10).join(sample) or '(nenhum)'}\n\n"
        f"Palavras-chave: {keywords or 'n/d'}\n"
        f"Sentimento local: {sentiment.get('overall_label')} "
        f"(score {sentiment.get('average_score')})\n"
        f"{metrics_note}"
        f"{vision_note}"
        "Gere um resumo curto e acionável para replicar o criativo. "
        "Responda o JSON de análise em português (PT-BR)."
    )


def encode_frame_data_urls(
    frames: Iterable[str | Path] | None,
    *,
    limit: int = MAX_VISION_FRAMES,
) -> list[str]:
    """Lê até `limit` frames e devolve data URLs base64 para o payload de visão."""
    urls: list[str] = []
    for path in _existing_image_paths(frames):
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        if not raw:
            continue
        ext = path.suffix.lower()
        mime = "image/jpeg" if ext in {".jpg", ".jpeg"} else f"image/{ext.lstrip('.')}"
        encoded = base64.b64encode(raw).decode("ascii")
        urls.append(f"data:{mime};base64,{encoded}")
        if len(urls) >= limit:
            break
    return urls


def _user_message_content(prompt: str, image_urls: list[str]) -> str | list[dict[str, Any]]:
    if not image_urls:
        return prompt
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for url in image_urls:
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": url, "detail": "low"},
            }
        )
    return content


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
    result: dict[str, Any] = {
        "hook_analysis": str(parsed.get("hook_analysis") or "").strip(),
        "audience_sentiment_summary": str(parsed.get("audience_sentiment_summary") or "").strip(),
        "top_objections": _as_str_list(parsed.get("top_objections")),
        "creative_angles": _as_str_list(parsed.get("creative_angles")),
    }
    for key in ("visual_hook", "on_screen_text", "pacing_notes"):
        value = _llm_text_field(parsed.get(key))
        if value:
            result[key] = value
    return result


def _llm_text_field(value: Any) -> str:
    if isinstance(value, list):
        return "; ".join(_as_str_list(value))
    return str(value or "").strip()


def _looks_like_question(text: str) -> bool:
    raw = _normalize_text(text).strip()
    if not raw:
        return False
    if "?" in raw:
        return True
    for clause in CLAUSE_SPLIT_RE.split(raw):
        cleaned = clause.strip()
        if not cleaned:
            continue
        if EXCLAMATION_FALSE_QUESTION_RE.search(cleaned):
            continue
        if QUESTION_START_RE.search(cleaned):
            return True
    return False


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


def classify_comments_with_llm(
    *,
    caption: str,
    comments: list[ReelComment],
) -> dict[str, Any]:
    """Classifica intenção e ironia dos comentários em lote (1 chamada LLM por Reel)."""
    batch = list(comments[:MAX_CLASSIFY_COMMENTS])
    if not batch:
        return {
            "sample_size": 0,
            "intent_counts": {},
            "intent_percents": {},
            "irony_count": 0,
            "items": [],
        }
    provider, api_key, url, model = _resolve_llm_provider(has_images=False)
    lines = [
        f"[{idx}] {comment.text.replace(chr(10), ' ')[:220]}"
        for idx, comment in enumerate(batch)
    ]
    allowed = ", ".join(INTENT_LABELS)
    system_content = (
        "Classifique cada comentário de Instagram em exatamente uma intenção entre: "
        f"{allowed}. Indique também se há ironia/sarcasmo (`ironic`: true/false). "
        'Responda apenas JSON válido no formato {"items":[{"i":0,"intent":"praise","ironic":false}]}.'
    )
    user_content = (
        f"Caption do Reel:\n{(caption or '')[:400]}\n\n"
        f"Comentários:\n{chr(10).join(lines)}"
    )
    payload = _build_chat_payload(
        provider=provider,
        model=model,
        system_content=system_content,
        user_content=user_content,
    )
    try:
        response = post_json(
            url,
            payload,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=60,
        )
    except HttpError as exc:
        raise RuntimeError(str(exc)) from exc

    raw_content = (
        ((response.get("choices") or [{}])[0].get("message") or {}).get("content")
        or ""
    )
    parsed = _parse_intent_json(raw_content, max_index=len(batch))
    counts: Counter[str] = Counter()
    irony_count = 0
    for item in parsed:
        counts[item["intent"]] += 1
        if item["is_ironic"]:
            irony_count += 1
    total = len(parsed) or len(batch)
    return {
        "provider": provider,
        "model": model,
        "sample_size": len(batch),
        "intent_counts": dict(counts.most_common()),
        "intent_percents": {
            key: round((val / total) * 100.0, 1) for key, val in counts.most_common()
        },
        "irony_count": irony_count,
        "items": parsed,
    }


def _parse_intent_json(content: str, *, max_index: int) -> list[dict[str, Any]]:
    text = (content or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?", "", text).strip()
        text = re.sub(r"```$", "", text).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError("A API devolveu classificação de intenções em JSON inválido.") from exc
    raw_items = parsed.get("items") if isinstance(parsed, dict) else parsed
    if not isinstance(raw_items, list):
        raise RuntimeError("A API devolveu classificação de intenções em formato inesperado.")
    cleaned: list[dict[str, Any]] = []
    seen: set[int] = set()
    for row in raw_items:
        if not isinstance(row, dict):
            continue
        idx = row.get("i", row.get("index"))
        try:
            idx_int = int(idx)
        except (TypeError, ValueError):
            continue
        if idx_int < 0 or idx_int >= max_index or idx_int in seen:
            continue
        seen.add(idx_int)
        intent = str(row.get("intent") or "neutral").strip().lower()
        if intent not in INTENT_LABELS:
            intent = "neutral"
        cleaned.append(
            {
                "index": idx_int,
                "intent": intent,
                "is_ironic": bool(row.get("ironic", row.get("is_ironic", False))),
            }
        )
    return cleaned
