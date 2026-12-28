from pathlib import Path

from reels_transcriber.analytics import (
    _llm_prompt,
    _select_llm_comment_sample,
    extract_mentions,
    mine_text,
)
from reels_transcriber.comments import comment_from_instaloader, fetch_reel_comments
from reels_transcriber.models import ReelComment, ReelMetadata, ReelRecord
from reels_transcriber.sna import compute_sna_report, export_sna
from reels_transcriber.store import open_db, save_record_to_db


def test_unicode_mining_handles_arabic_and_skips_elongated_noise():
    text = "إلى جميلتي النائمة الآن أنا مغرمٌ بكِ emmmmm waaaa ah iw #حب @abuzaid__h"
    mined = mine_text(text)
    terms = [item["term"] for item in mined["keywords"]]
    assert "جميلتي" in terms
    assert "النائمة" in terms
    assert "مغرم" in terms
    assert "emmmmm" not in terms
    assert "waaaa" not in terms
    assert "ah" not in terms
    assert "iw" not in terms
    assert "إلى" not in terms
    assert "أنا" not in terms
    assert mined["hashtags"] == ["#حب"]


def test_extract_mentions_ignores_emails_and_trailing_dots():
    text = "Collab com @olazaroramos. e @DisneyPlus, contato teste@exemplo.com"
    assert extract_mentions(text) == ["olazaroramos", "disneyplus"]


def test_select_llm_comment_sample_includes_negative_complaints_beyond_first_12():
    comments = [ReelComment(text=f"top aplauso {i}", author=f"fan{i}", likes=1) for i in range(15)]
    comments.extend(
        [
            ReelComment(text="App travado e golpe horrível!", author="critico1", likes=0),
            ReelComment(text="Pior experiência, péssimo suporte", author="critico2", likes=2),
            ReelComment(text="Quanto custa o plano?", author="duvida1", likes=1),
        ]
    )
    sample = _select_llm_comment_sample(comments, limit=16)
    authors = [c.author for c, _ in sample]
    assert "critico1" in authors
    assert "critico2" in authors
    assert "duvida1" in authors
    prompt = _llm_prompt(
        "cap",
        "tr",
        comments,
        {"keywords": [], "sentiment": {"positive": {"count": 0}, "neutral": {"count": 15}, "negative": {"count": 2}, "overall_label": "neutral", "average_score": -0.1}},
    )
    assert "Total coletado: 18 comentários" in prompt
    assert "critico1" in prompt


def test_fetch_reel_comments_collects_replies(monkeypatch):
    class FakeReply:
        def __init__(self, text, author, likes):
            self.text = text
            self.owner = type("Owner", (), {"username": author})()
            self.likes_count = likes
            self.created_at_utc = None

    class FakeComment:
        def __init__(self, text, author, likes, answers=()):
            self.text = text
            self.owner = type("Owner", (), {"username": author})()
            self.likes_count = likes
            self.created_at_utc = None
            self.answers = iter(answers)

    class FakePost:
        def get_comments(self):
            yield FakeComment(
                "olha isso @amigo",
                "ana",
                5,
                answers=[FakeReply("concordo @ana", "bia", 2)],
            )

    class FakeLoader:
        def __init__(self, **kwargs):
            self.context = type("Ctx", (), {"_session": type("S", (), {"cookies": []})(), "username": None})()

    fake_module = type(
        "instaloader",
        (),
        {
            "Instaloader": FakeLoader,
            "Post": type("Post", (), {"from_shortcode": staticmethod(lambda ctx, sc: FakePost())}),
        },
    )
    monkeypatch.setattr("reels_transcriber.comments.instaloader_available", lambda: True)
    monkeypatch.setitem(__import__("sys").modules, "instaloader", fake_module)

    comments = fetch_reel_comments("SC1", max_comments=5, fetch_replies=True, max_replies_per_comment=3)
    assert len(comments) == 2
    assert comments[0].mentions == ["amigo"]
    assert comments[1].is_reply is True
    assert comments[1].parent_author == "ana"
    assert comments[1].mentions == ["ana"]


def test_sqlite_snapshots_velocity_and_sna_export(tmp_path: Path):
    db_path = tmp_path / "reels.db"
    r1_t1 = ReelRecord(
        metadata=ReelMetadata(
            shortcode="R1",
            url="https://www.instagram.com/reel/R1/",
            author="creator_a",
            caption="Collab com @partner_x #marketing #reels",
            likes=100,
            comments=10,
        ),
        transcript="olá",
        provider="openai",
        model="gpt-transcribe",
        transcribed_at="2026-12-26T10:00:00Z",
        comments=[
            ReelComment(text="Amei @partner_x", author="superfan", likes=5, mentions=["partner_x"]),
            ReelComment(text="concordo!", author="replier", likes=1, parent_author="superfan", is_reply=True),
        ],
        analytics={"hashtags": ["#marketing", "#reels"], "content_mentions": ["partner_x"], "sentiment": {"overall_label": "positive", "average_score": 0.5}},
    )
    r1_t2 = ReelRecord(
        metadata=ReelMetadata(
            shortcode="R1",
            url="https://www.instagram.com/reel/R1/",
            author="creator_a",
            caption="Collab com @partner_x #marketing #reels",
            likes=160,
            comments=16,
        ),
        transcript="olá",
        provider="openai",
        model="gpt-transcribe",
        transcribed_at="2026-12-26T12:00:00Z",
        comments=[],
        analytics={"hashtags": ["#marketing", "#reels"], "content_mentions": ["partner_x"], "sentiment": {"overall_label": "positive", "average_score": 0.5}},
    )
    r2 = ReelRecord(
        metadata=ReelMetadata(
            shortcode="R2",
            url="https://www.instagram.com/reel/R2/",
            author="creator_b",
            caption="Outro post #reels #copy",
            likes=50,
            comments=5,
        ),
        transcript="teste",
        provider="openai",
        model="gpt-transcribe",
        transcribed_at="2026-12-26T12:00:00Z",
        comments=[ReelComment(text="Muito bom!", author="superfan", likes=2)],
        analytics={"hashtags": ["#reels", "#copy"], "content_mentions": [], "sentiment": {"overall_label": "positive", "average_score": 1.0}},
    )
    save_record_to_db(db_path, r1_t1)
    save_record_to_db(db_path, r1_t2)
    save_record_to_db(db_path, r2)

    report = compute_sna_report(db_path)
    assert report["summary"]["reels_count"] == 2
    assert report["summary"]["snapshots_count"] == 3
    # Deduplicated: latest mention_in_caption (r1_t2) + latest comments (r1_t1, since r1_t2 had none)
    assert report["summary"]["comments_count"] == 3
    assert report["top_mentioned_accounts"][0] == {"handle": "partner_x", "mentions": 2}
    assert report["reply_pairs"][0] == {"source": "replier", "target": "superfan", "weight": 1}
    assert report["cross_creator_audience"][0]["handle"] == "superfan"
    assert report["cross_creator_audience"][0]["distinct_creators"] == 2
    assert report["engagement_velocity"][0]["shortcode"] == "R1"
    assert report["engagement_velocity"][0]["likes_per_hour"] == 30.0

    files = export_sna(db_path, tmp_path)
    assert Path(files["json"]).is_file()
    assert Path(files["markdown"]).is_file()
    assert Path(files["csv"]).is_file()
    csv_text = Path(files["csv"]).read_text(encoding="utf-8")
    assert "reply_to" in csv_text
    assert "mention_in_caption" in csv_text
    assert csv_text.count("mention_in_caption") == 1
    md_text = Path(files["markdown"]).read_text(encoding="utf-8")
    assert "@superfan" in md_text
    assert "30.0 likes/h" in md_text

    with open_db(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM comments").fetchone()[0] == 3
