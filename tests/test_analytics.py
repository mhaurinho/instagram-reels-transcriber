from reels_transcriber.analytics import (
    analyze_creative,
    detect_cta_triggers,
    extract_audience_questions,
    mine_text,
    score_sentiment,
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
