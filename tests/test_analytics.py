import base64
from pathlib import Path

from reels_transcriber.analytics import (
    DEFAULT_OPENAI_CHAT_MODEL,
    STOPWORDS,
    _llm_prompt,
    _resolve_llm_provider,
    analyze_creative,
    detect_cta_triggers,
    encode_frame_data_urls,
    extract_audience_questions,
    mine_text,
    score_sentiment,
    summarize_with_llm,
    tokenize,
)
from reels_transcriber.comments import comment_from_instaloader, fetch_reel_comments
from reels_transcriber.models import ReelComment


def test_mine_text_extracts_keywords_bigrams_hashtags_and_filters_noise():
    text = (
        "Confira o gancho forte no primeiro segundo https://exemplo.com/x "
        "e salva esse reel #copy #Reels de conteúdo"
    )
    mined = mine_text(text)
    terms = [item["term"] for item in mined["keywords"]]
    assert "gancho" in terms
    assert "https" not in terms
    assert "de" not in terms
    assert any(item["term"] == "gancho forte" for item in mined["bigrams"])
    assert mined["hashtags"] == ["#copy", "#reels"]
    assert "salva" in mined["cta_triggers"]


def test_cta_triggers_detect_portuguese_and_english():
    found = detect_cta_triggers("Comenta aqui, link na bio e me chama no DM. Comment below.")
    assert "comenta" in found
    assert "link na bio" in found
    assert "dm" in found
    assert "comment" in found


def test_audience_questions_are_sorted_by_likes():
    comments = [
        ReelComment(text="amei demais", author="a", likes=90),
        ReelComment(text="como faz isso?", author="b", likes=3),
        ReelComment(text="quanto custa o curso", author="c", likes=12),
        ReelComment(text="where is the link?", author="d", likes=7),
    ]
    questions = extract_audience_questions(comments)
    assert [item["author"] for item in questions] == ["c", "d", "b"]
    assert questions[0]["likes"] == 12


def test_sentiment_lexicon_negation_and_emojis():
    positive = score_sentiment("Amei o conteúdo, ficou incrível 😍")
    negative = score_sentiment("Não gostei, ficou horrível 👎")
    flipped = score_sentiment("não é bom")
    assert positive["label"] == "positive"
    assert positive["score"] > 0
    assert negative["label"] == "negative"
    assert negative["score"] < 0
    assert flipped["label"] == "negative"


def test_analyze_creative_runs_on_caption_and_transcript_without_comments():
    analytics = analyze_creative(
        caption="Gancho forte. Comenta QUERO e salva. #vendas",
        transcript="Hoje eu mostro o método simples para gravar reels.",
        comments=[],
    )
    assert analytics["keywords"]
    assert "comenta" in analytics["cta_triggers"]
    assert "#vendas" in analytics["hashtags"]
    assert analytics["comment_sentiment"] is None
    assert analytics["sentiment"]["overall_label"] in {"positive", "neutral", "negative"}
    assert analytics["llm"] is None


def test_analyze_creative_scores_comments_separately():
    comments = [
        ReelComment(text="Amei, ficou perfeito!", author="fã", likes=20),
        ReelComment(text="horrível e caro", author="critico", likes=4),
        ReelComment(text="como eu acesso o link?", author="duvida", likes=11),
    ]
    analytics = analyze_creative(
        caption="Novo tutorial",
        transcript="Passo a passo rápido",
        comments=comments,
    )
    sentiment = analytics["comment_sentiment"]
    assert sentiment["sample_size"] == 3
    assert sentiment["positive"]["count"] >= 1
    assert sentiment["negative"]["count"] >= 1
    assert -1.0 <= sentiment["average_score"] <= 1.0
    assert analytics["audience_questions"][0]["author"] == "duvida"
    assert analytics["comments"]["keywords"]


def test_openai_chat_default_model_is_gpt_6_luna(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_CHAT_MODEL", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    provider, _key, _url, model = _resolve_llm_provider()
    assert DEFAULT_OPENAI_CHAT_MODEL == "gpt-6-luna"
    assert provider == "openai"
    assert model == "gpt-6-luna"


def test_openai_chat_model_override(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("OPENAI_CHAT_MODEL", "gpt-4o-mini")
    _provider, _key, _url, model = _resolve_llm_provider()
    assert model == "gpt-4o-mini"


def test_llm_prompt_asks_for_pt_br_json():
    prompt = _llm_prompt("caption", "transcript", [], {"keywords": [], "sentiment": {}})
    assert "PT-BR" in prompt
    assert "português" in prompt.lower()


def test_new_stopwords_are_filtered_from_keywords():
    noisy = (
        "she his her their your just like when what that this with from have been "
        "also very much more really about would could should into over only some "
        "them they were will here there then than make made even still back know "
        "pra pro tá tô né isso esse essa aqui muito mais como pode fazer coisa "
        "gente todo toda ainda agora sempre porque quando então assim também mesmo "
        "sobre depois antes gancho oferta"
    )
    tokens = tokenize(noisy)
    assert tokens == ["gancho", "oferta"]
    for word in (
        "she", "his", "her", "their", "your", "just", "like", "when", "what",
        "that", "this", "with", "from", "have", "been", "also", "very", "much",
        "more", "really", "about", "would", "could", "should", "into", "over",
        "only", "some", "them", "they", "were", "will", "here", "there", "then",
        "than", "make", "made", "even", "still", "back", "know", "pra", "pro",
        "tá", "tô", "né", "isso", "esse", "essa", "aqui", "muito", "mais",
        "como", "pode", "fazer", "coisa", "gente", "todo", "toda", "ainda",
        "agora", "sempre", "porque", "quando", "então", "assim", "também",
        "mesmo", "sobre", "depois", "antes",
    ):
        assert word in STOPWORDS
    mined = mine_text(noisy)
    terms = [item["term"] for item in mined["keywords"]]
    assert "gancho" in terms
    assert "oferta" in terms
    assert "she" not in terms
    assert "gente" not in terms
    assert "really" not in terms


def test_sentiment_lexicon_covers_instagram_slang_pt_br_and_en():
    positive_pt = score_sentiment("brabo, sensacional, perfeito, amei, top, parabéns")
    positive_en = score_sentiment("amazing love fire")
    negative_pt = score_sentiment("golpe fraude horrível péssimo lixo mentira")
    negative_en = score_sentiment("fake scam")
    assert positive_pt["label"] == "positive"
    assert positive_pt["score"] > 0
    assert positive_en["label"] == "positive"
    assert positive_en["score"] > 0
    assert negative_pt["label"] == "negative"
    assert negative_pt["score"] < 0
    assert negative_en["label"] == "negative"
    assert negative_en["score"] < 0


def test_summarize_with_llm_uses_gpt_6_luna_and_asks_pt_br(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_CHAT_MODEL", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    captured = {}

    def fake_post_json(url, payload, headers=None, timeout=None):
        captured["url"] = url
        captured["payload"] = payload
        return {
            "choices": [
                {
                    "message": {
                        "content": (
                            '{"hook_analysis":"gancho direto",'
                            '"audience_sentiment_summary":"positivo",'
                            '"top_objections":["preço"],'
                            '"creative_angles":["tutorial"]}'
                        )
                    }
                }
            ]
        }

    monkeypatch.setattr("reels_transcriber.analytics.post_json", fake_post_json)
    result = summarize_with_llm(
        caption="caption",
        transcript="transcript",
        comments=[],
        analytics={"keywords": [], "sentiment": {}},
    )
    system = captured["payload"]["messages"][0]["content"]
    user = captured["payload"]["messages"][1]["content"]
    assert captured["payload"]["model"] == "gpt-6-luna"
    assert "PT-BR" in system
    assert "hook_analysis" in system
    assert "PT-BR" in user
    assert result["model"] == "gpt-6-luna"
    assert result["hook_analysis"] == "gancho direto"
    assert isinstance(user, str)
    assert "visual_hook" in system
    assert "on_screen_text" in system
    assert "pacing_notes" in system


def _write_jpeg(path: Path, payload: bytes) -> Path:
    path.write_bytes(payload)
    return path


def test_summarize_with_llm_sends_up_to_four_frames_as_base64(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_CHAT_MODEL", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    frames = [
        str(_write_jpeg(tmp_path / f"frame_0{index}.jpg", f"jpeg-{index}".encode()))
        for index in range(1, 6)
    ]
    captured = {}

    def fake_post_json(url, payload, headers=None, timeout=None):
        captured["payload"] = payload
        captured["timeout"] = timeout
        return {
            "choices": [
                {
                    "message": {
                        "content": (
                            '{"hook_analysis":"gancho falado",'
                            '"audience_sentiment_summary":"positivo",'
                            '"top_objections":["preço"],'
                            '"creative_angles":["tutorial"],'
                            '"visual_hook":"close no produto",'
                            '"on_screen_text":"OFERTA HOJE",'
                            '"pacing_notes":"cortes rápidos"}'
                        )
                    }
                }
            ]
        }

    monkeypatch.setattr("reels_transcriber.analytics.post_json", fake_post_json)
    result = summarize_with_llm(
        caption="caption",
        transcript="transcript",
        comments=[],
        analytics={"keywords": [], "sentiment": {}},
        frames=frames,
    )
    user = captured["payload"]["messages"][1]["content"]
    assert isinstance(user, list)
    assert user[0]["type"] == "text"
    image_parts = [part for part in user if part.get("type") == "image_url"]
    assert len(image_parts) == 4
    for index, part in enumerate(image_parts, start=1):
        expected = base64.b64encode(f"jpeg-{index}".encode()).decode("ascii")
        assert part["image_url"]["url"] == f"data:image/jpeg;base64,{expected}"
        assert part["image_url"]["detail"] == "low"
    assert captured["timeout"] == 60
    assert result["visual_hook"] == "close no produto"
    assert result["on_screen_text"] == "OFERTA HOJE"
    assert result["pacing_notes"] == "cortes rápidos"


def test_summarize_with_llm_falls_back_to_text_without_frames(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_CHAT_MODEL", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    captured = {}

    def fake_post_json(url, payload, headers=None, timeout=None):
        captured["payload"] = payload
        captured["timeout"] = timeout
        return {
            "choices": [
                {
                    "message": {
                        "content": (
                            '{"hook_analysis":"só texto",'
                            '"audience_sentiment_summary":"neutro",'
                            '"top_objections":[],'
                            '"creative_angles":["lista"]}'
                        )
                    }
                }
            ]
        }

    monkeypatch.setattr("reels_transcriber.analytics.post_json", fake_post_json)
    result = summarize_with_llm(
        caption="caption",
        transcript="transcript",
        comments=[],
        analytics={"keywords": [], "sentiment": {}},
        frames=[],
    )
    user = captured["payload"]["messages"][1]["content"]
    assert isinstance(user, str)
    assert "image_url" not in user
    assert captured["timeout"] == 45
    assert result["hook_analysis"] == "só texto"
    assert "visual_hook" not in result
    assert "on_screen_text" not in result
    assert "pacing_notes" not in result


def test_analyze_creative_forwards_frames_to_llm(tmp_path: Path):
    frame = _write_jpeg(tmp_path / "frame_01.jpg", b"frame-bytes")
    captured = {}

    def fake_llm(**kwargs):
        captured.update(kwargs)
        return {
            "hook_analysis": "ok",
            "visual_hook": "abre no produto",
            "on_screen_text": "COMPRE",
            "pacing_notes": "ritmo alto",
        }

    analytics = analyze_creative(
        caption="caption",
        transcript="transcript suficiente",
        comments=[],
        analyze_llm=True,
        llm_fn=fake_llm,
        frames=[str(frame)],
    )
    assert captured["frames"] == [str(frame)]
    assert analytics["llm"]["visual_hook"] == "abre no produto"


def test_encode_frame_data_urls_skips_missing_and_non_jpeg(tmp_path: Path):
    jpeg = _write_jpeg(tmp_path / "ok.jpg", b"abc")
    png = tmp_path / "skip.png"
    png.write_bytes(b"png")
    urls = encode_frame_data_urls([str(tmp_path / "missing.jpg"), str(png), str(jpeg)])
    assert urls == [f"data:image/jpeg;base64,{base64.b64encode(b'abc').decode('ascii')}"]


def test_analyze_llm_failure_does_not_break_local_analytics():
    def boom(**kwargs):
        raise RuntimeError("API fora do ar")

    analytics = analyze_creative(
        caption="caption",
        transcript="transcript suficiente",
        comments=[],
        analyze_llm=True,
        llm_fn=boom,
    )
    assert analytics["keywords"]
    assert analytics["llm"] is None
    assert "API fora do ar" in analytics["llm_error"]


def test_comment_from_instaloader_maps_fields():
    class Owner:
        username = "seguidor"

    class Raw:
        text = "  qual o preço?  "
        owner = Owner()
        likes_count = 8
        created_at_utc = None

    comment = comment_from_instaloader(Raw())
    assert comment.text == "qual o preço?"
    assert comment.author == "seguidor"
    assert comment.likes == 8


def test_fetch_reel_comments_uses_instaloader(monkeypatch):
    captured = {}

    class FakeComment:
        def __init__(self, text, likes):
            self.text = text
            self.likes_count = likes
            self.owner = type("Owner", (), {"username": "user"})()
            self.created_at_utc = None

    class FakePost:
        def get_comments(self):
            yield FakeComment("primeiro", 1)
            yield FakeComment("segundo?", 5)
            yield FakeComment("terceiro", 2)

    class FakeLoader:
        def __init__(self, **kwargs):
            captured["kwargs"] = kwargs
            self.context = type("Ctx", (), {"_session": type("S", (), {"cookies": type("C", (), {"set": lambda *a, **k: None})()})()})()

    fake_module = type(
        "instaloader",
        (),
        {
            "Instaloader": FakeLoader,
            "Post": type("Post", (), {"from_shortcode": staticmethod(lambda context, shortcode: FakePost())}),
        },
    )
    monkeypatch.setattr("reels_transcriber.comments.instaloader_available", lambda: True)
    monkeypatch.setitem(__import__("sys").modules, "instaloader", fake_module)

    comments = fetch_reel_comments("ABC123", max_comments=2)
    assert [comment.text for comment in comments] == ["primeiro", "segundo?"]
    assert comments[1].likes == 5
