from pathlib import Path

from reels_transcriber.cookies import (
    cookie_safe_summary,
    cookies_to_netscape,
    load_cookies,
    parse_cookie_editor_json,
    parse_netscape_cookies,
)


def test_load_netscape_cookies(netscape_cookies: Path):
    cookies = load_cookies(netscape_cookies)
    names = {cookie.name for cookie in cookies}
    assert names == {"sessionid", "csrftoken"}
    assert cookies[0].value == "fake-session"


def test_load_cookie_editor_json(json_cookies: Path):
    cookies = load_cookies(json_cookies)
    assert len(cookies) == 2
    assert cookies[0].name == "sessionid"
    netscape = cookies_to_netscape(cookies)
    assert "sessionid" in netscape
    assert netscape.startswith("# Netscape HTTP Cookie File")


def test_parse_wrapped_json_cookies():
    cookies = parse_cookie_editor_json(
        '{"cookies":[{"name":"sessionid","value":"abc","domain":".instagram.com"}]}'
    )
    assert cookies[0].value == "abc"


def test_cookie_summary_does_not_include_values(netscape_cookies: Path):
    cookies = load_cookies(netscape_cookies)
    summary = cookie_safe_summary(cookies)
    assert "fake-session" not in summary
    assert "sessionid" in summary
    assert "2 cookie(s)" in summary


def test_parse_netscape_text():
    text = ".instagram.com\tTRUE\t/\tTRUE\t0\tsessionid\tsecret-value\n"
    cookies = parse_netscape_cookies(text)
    assert cookies[0].name == "sessionid"


def test_apply_cookies_clears_empty_domain_and_sets_username():
    from reels_transcriber.cookies import Cookie
    from reels_transcriber.profile import authenticate_instaloader

    class JarCookie:
        def __init__(self, name, value, domain, path="/", secure=False, expires=None):
            self.name = name
            self.value = value
            self.domain = domain
            self.path = path
            self.secure = secure
            self.expires = expires

    class FakeJar:
        def __init__(self):
            self._items = [JarCookie("sessionid", "", ""), JarCookie("ds_user_id", "", "")]

        def __iter__(self):
            return iter(self._items)

        def clear(self, domain, path, name):
            self._items = [
                item for item in self._items
                if not (item.domain == domain and item.path == path and item.name == name)
            ]

        def set(self, name, value, domain="", path="/", secure=False, expires=None):
            self._items.append(JarCookie(name, value, domain, path, secure, expires))

    jar = FakeJar()
    loader = type(
        "Loader",
        (),
        {
            "context": type("Ctx", (), {"_session": type("S", (), {"cookies": jar})(), "username": None})(),
            "test_login": lambda self: "conta_teste",
        },
    )()
    cookies = [
        Cookie(name="sessionid", value="real", domain=".instagram.com", secure=True, expires=1893456000),
        Cookie(name="ds_user_id", value="123", domain=".instagram.com", secure=True),
    ]
    username = authenticate_instaloader(loader, cookies)
    assert username == "conta_teste"
    assert loader.context.username == "conta_teste"
    assert all(item.domain == ".instagram.com" for item in jar)
    assert all(item.secure is True for item in jar)


def test_list_profile_reels_skips_old_pinned_post(monkeypatch):
    from datetime import date, datetime

    from reels_transcriber.profile import list_profile_reels

    class FakePost:
        def __init__(self, shortcode, dt, is_pinned=False):
            self.shortcode = shortcode
            self.is_video = True
            self.date_utc = dt
            self.owner_username = "ref"
            self.caption = shortcode
            self.video_view_count = None
            self.likes = 10
            self.comments = 2
            self.video_duration = 10.0
            self.is_pinned = is_pinned

    posts = [
        FakePost("PINNED1", datetime(2024, 1, 1), is_pinned=True),
        FakePost("RECENT1", datetime(2026, 12, 20), is_pinned=False),
        FakePost("OLDER01", datetime(2025, 1, 1), is_pinned=False),
    ]

    class FakeProfile:
        def get_posts(self):
            return posts

    class FakeLoader:
        def __init__(self, **kwargs):
            self.context = type("Ctx", (), {"_session": type("S", (), {"cookies": []})(), "username": None})()

    fake_module = type(
        "instaloader",
        (),
        {
            "Instaloader": FakeLoader,
            "Profile": type("Profile", (), {"from_username": staticmethod(lambda ctx, h: FakeProfile())}),
        },
    )
    monkeypatch.setattr("reels_transcriber.profile.instaloader_available", lambda: True)
    monkeypatch.setitem(__import__("sys").modules, "instaloader", fake_module)

    reels = list_profile_reels("ref", since=date(2026, 1, 1))
    assert [r.shortcode for r in reels] == ["RECENT1"]

