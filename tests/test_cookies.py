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
