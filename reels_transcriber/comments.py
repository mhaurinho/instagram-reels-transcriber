"""Fetch a bounded sample of Instagram comments for a Reel via instaloader."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable

from .cookies import Cookie
from .models import ReelComment
from .profile import apply_cookies_to_session, authenticate_instaloader, instaloader_available


class CommentsError(RuntimeError):
    """Raised when comments cannot be listed. Callers should treat this as non-fatal."""


def fetch_reel_comments(
    shortcode: str,
    *,
    max_comments: int = 50,
    cookies: Iterable[Cookie] | None = None,
    loader: Any | None = None,
) -> list[ReelComment]:
    if max_comments <= 0:
        return []
    if loader is None and not instaloader_available():
        raise CommentsError(
            "instaloader não está instalado. Rode: pip install instaloader"
        )

    import instaloader

    cookie_list = list(cookies) if cookies else None
    if loader is None:
        loader = instaloader.Instaloader(
            download_pictures=False,
            download_videos=False,
            download_video_thumbnails=False,
            download_geotags=False,
            download_comments=False,
            save_metadata=False,
            compress_json=False,
            quiet=True,
        )
        if cookie_list:
            authenticate_instaloader(loader, cookie_list)
    elif cookie_list and not getattr(loader.context, "username", None):
        apply_cookies_to_session(loader.context._session, cookie_list)
        authenticate_instaloader(loader, cookie_list)

    try:
        post = instaloader.Post.from_shortcode(loader.context, shortcode)
        collected: list[ReelComment] = []
        for raw in post.get_comments():
            comment = comment_from_instaloader(raw)
            if not comment.text:
                continue
            collected.append(comment)
            if len(collected) >= max_comments:
                break
        return collected
    except CommentsError:
        raise
    except Exception as exc:
        raise CommentsError(
            _friendly_comments_error(shortcode, exc, had_cookies=bool(cookie_list or getattr(loader.context, "username", None)))
        ) from exc


def comment_from_instaloader(raw: Any) -> ReelComment:
    owner = getattr(raw, "owner", None)
    author = getattr(owner, "username", None) if owner is not None else None
    if not author:
        author = getattr(raw, "owner_username", None) or getattr(raw, "username", None)
    likes = getattr(raw, "likes_count", None)
    if likes is None:
        likes = getattr(raw, "likes", None)
    published = _comment_date(
        getattr(raw, "created_at_utc", None) or getattr(raw, "created_at", None)
    )
    text = str(getattr(raw, "text", "") or "").strip()
    return ReelComment(
        text=text,
        author=str(author) if author else None,
        likes=_as_int(likes),
        published_at=published,
    )


def _comment_date(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        stamp = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return stamp.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    if isinstance(value, (int, float)):
        return (
            datetime.fromtimestamp(value, tz=timezone.utc)
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z")
        )
    text = str(value).strip()
    return text or None


def _as_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _friendly_comments_error(
    shortcode: str,
    error: Any,
    *,
    had_cookies: bool = False,
) -> str:
    text = str(error)
    lowered = text.lower()
    hint = (
        " Puxar comentários costuma exigir --cookies de uma conta secundária "
        "(ou IG_COOKIES_FILE)."
    )
    if had_cookies:
        hint = (
            " Verifique se os cookies não expiraram e se não há desafio de segurança "
            "(rd_challenge) pendente no navegador da conta secundária."
        )
    if any(token in lowered for token in ("login", "cookie", "401", "403", "429", "challenge", "rate")):
        return (
            f"O Instagram bloqueou ou pediu login para ler comentários de {shortcode}."
            f"{hint}"
        )
    return f"Falha ao coletar comentários de {shortcode}: {text}.{hint}"
