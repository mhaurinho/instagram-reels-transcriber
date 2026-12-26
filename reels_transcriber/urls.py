"""Detect and normalize Instagram Reel, post, and profile targets."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

INSTAGRAM_HOSTS = {
    "instagram.com",
    "www.instagram.com",
    "m.instagram.com",
    "instagr.am",
    "www.instagr.am",
}

RESERVED_PATHS = {
    "reel",
    "reels",
    "p",
    "tv",
    "stories",
    "explore",
    "accounts",
    "direct",
    "about",
    "legal",
    "developer",
    "directory",
    "nametag",
    "emails",
    "session",
    "challenge",
}

SHORTCODE_RE = re.compile(r"^[A-Za-z0-9_-]{5,}$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9._]{1,30}$")
REEL_PATH_RE = re.compile(r"^/(?:reel|reels|p|tv)/([A-Za-z0-9_-]+)/?", re.IGNORECASE)
PROFILE_PATH_RE = re.compile(r"^/([A-Za-z0-9._]+)/?(?:reels/?)?$", re.IGNORECASE)


@dataclass(frozen=True)
class Target:
    kind: str  # "reel" | "profile"
    value: str
    original: str

    @property
    def url(self) -> str:
        if self.kind == "reel":
            return canonical_reel_url(self.value)
        return canonical_profile_url(self.value)


def canonical_reel_url(shortcode: str) -> str:
    return f"https://www.instagram.com/reel/{shortcode}/"


def canonical_profile_url(username: str) -> str:
    return f"https://www.instagram.com/{username}/"


def normalize_username(value: str) -> str:
    username = value.strip().lstrip("@").strip("/")
    if not USERNAME_RE.match(username):
        raise ValueError(f"Nome de perfil inválido: {value}")
    if username.lower() in RESERVED_PATHS:
        raise ValueError(f"Nome de perfil inválido: {value}")
    return username


def extract_shortcode(url: str) -> str | None:
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    if host not in INSTAGRAM_HOSTS:
        return None
    match = REEL_PATH_RE.match(parsed.path or "")
    if not match:
        return None
    shortcode = match.group(1)
    if not SHORTCODE_RE.match(shortcode):
        return None
    return shortcode


def extract_profile_username(value: str) -> str | None:
    raw = value.strip()
    if not raw:
        return None
    if raw.startswith("@"):
        try:
            return normalize_username(raw)
        except ValueError:
            return None

    parsed = urlparse(raw if "://" in raw else f"https://{raw}")
    host = (parsed.hostname or "").lower()
    if host not in INSTAGRAM_HOSTS:
        return None
    candidate = raw if "://" in raw else f"https://{raw}"
    if extract_shortcode(candidate):
        return None
    match = PROFILE_PATH_RE.match(parsed.path or "")
    if not match:
        return None
    username = match.group(1)
    if username.lower() in RESERVED_PATHS:
        return None
    if not USERNAME_RE.match(username):
        return None
    return username


def classify_target(value: str) -> Target:
    raw = value.strip()
    if not raw:
        raise ValueError("Alvo vazio.")

    candidate = raw if "://" in raw or raw.startswith("@") else raw
    shortcode = extract_shortcode(candidate)
    if shortcode is None and "instagram.com" in raw.lower() and "://" not in raw:
        shortcode = extract_shortcode(f"https://{raw}")
    if shortcode:
        return Target(kind="reel", value=shortcode, original=raw)

    username = extract_profile_username(raw)
    if username:
        return Target(kind="profile", value=username, original=raw)

    raise ValueError(
        f"Não reconheci '{value}' como URL de Reel/Post ou perfil do Instagram."
    )


def load_list_file(path: str | Path) -> list[str]:
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"Arquivo não encontrado: {file_path}")
    items: list[str] = []
    for line in file_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        items.append(stripped)
    return items


def load_targets_file(path: str | Path) -> list[str]:
    return load_list_file(path)


def load_profiles_file(path: str | Path) -> list[str]:
    usernames: list[str] = []
    seen: set[str] = set()
    for item in load_list_file(path):
        username = extract_profile_username(item)
        if username is None:
            try:
                username = normalize_username(item)
            except ValueError as exc:
                raise ValueError(
                    f"Linha inválida em {path}: '{item}'. Use @username ou URL de perfil."
                ) from exc
        if username not in seen:
            seen.add(username)
            usernames.append(username)
    return usernames
