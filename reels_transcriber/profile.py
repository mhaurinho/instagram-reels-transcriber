"""List recent video/Reel posts from a public Instagram profile via instaloader."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Iterable

from .cookies import Cookie
from .models import ReelMetadata
from .urls import canonical_reel_url, normalize_username


class ProfileError(RuntimeError):
    """Raised when a profile cannot be listed."""


@dataclass
class ProfileReel:
    metadata: ReelMetadata


def instaloader_available() -> bool:
    try:
        import instaloader  # noqa: F401
    except ImportError:
        return False
    return True


def list_profile_reels(
    username: str,
    *,
    limit: int | None = None,
    since: date | None = None,
    cookies: Iterable[Cookie] | None = None,
) -> list[ReelMetadata]:
    if not instaloader_available():
        raise ProfileError(
            "instaloader não está instalado. Rode: pip install instaloader"
        )

    import instaloader

    handle = normalize_username(username)
    loader = create_instaloader(cookies)

    try:
        profile = instaloader.Profile.from_username(loader.context, handle)
    except Exception as exc:
        raise ProfileError(_friendly_profile_error(handle, exc)) from exc

    collected: list[ReelMetadata] = []
    try:
        posts = profile.get_posts()
        for post in posts:
            if not getattr(post, "is_video", False):
                continue
            published = _post_date(post)
            if since and published and published < since:
                # Posts fixados antigos aparecem primeiro no feed e não devem encerrar a varredura.
                if bool(getattr(post, "is_pinned", False)):
                    continue
                break
            collected.append(metadata_from_post(post, fallback_author=handle))
            if limit is not None and len(collected) >= limit:
                break
    except Exception as exc:
        raise ProfileError(_friendly_profile_error(handle, exc)) from exc
    return collected


def metadata_from_post(post: Any, fallback_author: str | None = None) -> ReelMetadata:
    shortcode = str(getattr(post, "shortcode", "") or "")
    owner = getattr(post, "owner_username", None) or fallback_author
    published = _post_date(post)
    caption = getattr(post, "caption", None)
    duration = getattr(post, "video_duration", None)
    try:
        duration_value = float(duration) if duration is not None else None
    except (TypeError, ValueError):
        duration_value = None
    return ReelMetadata(
        shortcode=shortcode,
        url=canonical_reel_url(shortcode) if shortcode else "",
        author=str(owner) if owner else None,
        published_at=published.isoformat() if published else None,
        caption=str(caption) if caption else None,
        views=_as_int(getattr(post, "video_view_count", None)),
        likes=_as_int(getattr(post, "likes", None)),
        comments=_as_int(getattr(post, "comments", None)),
        duration=duration_value,
        title=None,
    )


def create_instaloader(cookies: Iterable[Cookie] | None = None) -> Any:
    import instaloader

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
    if cookies:
        authenticate_instaloader(loader, cookies)
    return loader


def authenticate_instaloader(
    loader: Any,
    cookies: Iterable[Cookie] | None,
    *,
    cached_username: str | None = None,
) -> str | None:
    if not cookies:
        return getattr(loader.context, "username", None)
    apply_cookies_to_session(loader.context._session, cookies)
    if cached_username:
        loader.context.username = cached_username
        return cached_username
    if getattr(loader.context, "username", None):
        return loader.context.username
    test_login = getattr(loader, "test_login", None)
    if not callable(test_login):
        return None
    try:
        username = test_login()
    except Exception:
        return None
    if username:
        loader.context.username = username
        return str(username)
    return None


def apply_cookies_to_session(session: Any, cookies: Iterable[Cookie]) -> None:
    cookie_jar = session.cookies
    # Instaloader pré-popula cookies vazios com domain="" (ex.: sessionid, csrftoken,
    # ds_user_id) que mascaram os cookies reais de .instagram.com e fazem test_login() falhar.
    try:
        existing = list(cookie_jar)
    except TypeError:
        existing = []
    if hasattr(cookie_jar, "clear"):
        for item in existing:
            if getattr(item, "domain", None) == "":
                try:
                    cookie_jar.clear(item.domain, item.path, item.name)
                except (KeyError, ValueError):
                    pass

    for cookie in cookies:
        kwargs: dict[str, Any] = {
            "domain": cookie.domain,
            "path": cookie.path or "/",
            "secure": bool(cookie.secure),
        }
        if cookie.expires and cookie.expires > 0:
            kwargs["expires"] = int(cookie.expires)
        try:
            cookie_jar.set(cookie.name, cookie.value, **kwargs)
        except TypeError:
            # Mantém compatibilidade com mocks simples de cookie jar nos testes.
            cookie_jar.set(
                cookie.name,
                cookie.value,
                domain=cookie.domain,
                path=cookie.path or "/",
            )


def parse_since(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValueError(f"Data inválida em --since: {value}. Use YYYY-MM-DD.") from exc


def _post_date(post: Any) -> date | None:
    raw = getattr(post, "date_utc", None) or getattr(post, "date_local", None)
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    return None


def _as_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _friendly_profile_error(username: str, error: Any) -> str:
    text = str(error)
    lowered = text.lower()
    hint = ""
    if "private" in lowered or "privad" in lowered:
        return (
            f"O perfil @{username} é privado. Só dá para ler com cookies de uma conta "
            "que siga esse perfil (--cookies ou IG_COOKIES_FILE)."
        )
    if any(token in lowered for token in ("login", "cookie", "401", "403", "429", "challenge")):
        return (
            f"O Instagram pediu login para listar o perfil @{username} "
            "(perfil privado ou bloqueio para acesso anônimo). "
            "Use cookies de uma conta secundária com --cookies ou IG_COOKIES_FILE, "
            "ou passe as URLs dos Reels diretamente."
        )
    return f"Falha ao ler o perfil @{username}: {text}.{hint}"
