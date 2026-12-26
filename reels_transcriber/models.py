"""Shared data models for Reels metadata, transcripts, and run results."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def today_stamp() -> str:
    return datetime.now(timezone.utc).date().isoformat()


@dataclass
class ReelMetadata:
    shortcode: str
    url: str
    author: str | None = None
    published_at: str | None = None
    caption: str | None = None
    views: int | None = None
    likes: int | None = None
    comments: int | None = None
    duration: float | None = None
    title: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def engagement_score(self) -> tuple[int, int, int]:
        return (self.views or 0, self.likes or 0, self.comments or 0)


@dataclass
class TranscriptResult:
    text: str
    provider: str
    model: str
    language: str | None = None


@dataclass
class ReelRecord:
    metadata: ReelMetadata
    transcript: str
    provider: str
    model: str
    language: str | None = None
    transcribed_at: str = field(default_factory=utc_now_iso)
    frames: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data = self.metadata.to_dict()
        data.update(
            {
                "transcript": self.transcript,
                "provider": self.provider,
                "model": self.model,
                "language": self.language,
                "transcribed_at": self.transcribed_at,
                "frames": list(self.frames),
                "transcript_is_short": is_short_transcript(self.transcript),
            }
        )
        return data


@dataclass
class RunItem:
    shortcode: str | None
    url: str
    status: str
    files: dict[str, str] = field(default_factory=dict)
    error: str | None = None
    author: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def is_short_transcript(text: str | None, threshold: int = 40) -> bool:
    cleaned = " ".join((text or "").split())
    return len(cleaned) < threshold
