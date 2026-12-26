"""Tiny HTTP helpers using the standard library (JSON + multipart uploads)."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class HttpError(RuntimeError):
    def __init__(self, message: str, status: int | None = None, body: str | None = None):
        super().__init__(message)
        self.status = status
        self.body = body


def post_json(
    url: str,
    payload: dict[str, Any],
    *,
    headers: dict[str, str],
    timeout: int = 60,
) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    request_headers = dict(headers)
    request_headers.setdefault("Content-Type", "application/json")
    request = Request(url, data=body, headers=request_headers, method="POST")
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except HTTPError as exc:
        error_body = exc.read().decode("utf-8", errors="replace")
        raise HttpError(
            f"HTTP {exc.code} em {url}: {_safe_error_excerpt(error_body)}",
            status=exc.code,
            body=error_body,
        ) from exc
    except URLError as exc:
        raise HttpError(f"Falha de rede em {url}: {exc.reason}") from exc

    try:
        parsed = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise HttpError(f"Resposta JSON inválida de {url}") from exc
    if not isinstance(parsed, dict):
        raise HttpError(f"Resposta JSON inesperada de {url}")
    return parsed


def post_multipart(
    url: str,
    *,
    headers: dict[str, str],
    fields: dict[str, str | list[str]],
    files: dict[str, tuple[str, bytes, str]],
    timeout: int = 180,
) -> dict[str, Any]:
    body, content_type = encode_multipart(fields, files)
    request_headers = dict(headers)
    request_headers["Content-Type"] = content_type
    request = Request(url, data=body, headers=request_headers, method="POST")
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except HTTPError as exc:
        error_body = exc.read().decode("utf-8", errors="replace")
        raise HttpError(
            f"HTTP {exc.code} em {url}: {_safe_error_excerpt(error_body)}",
            status=exc.code,
            body=error_body,
        ) from exc
    except URLError as exc:
        raise HttpError(f"Falha de rede em {url}: {exc.reason}") from exc

    try:
        return json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise HttpError(f"Resposta JSON inválida de {url}") from exc


def encode_multipart(
    fields: dict[str, str | list[str]],
    files: dict[str, tuple[str, bytes, str]],
) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    chunks: list[bytes] = []
    for name, value in fields.items():
        values = value if isinstance(value, list) else [value]
        for item in values:
            chunks.append(f"--{boundary}\r\n".encode("utf-8"))
            chunks.append(
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8")
            )
            chunks.append(str(item).encode("utf-8"))
            chunks.append(b"\r\n")
    for name, (filename, content, mime) in files.items():
        chunks.append(f"--{boundary}\r\n".encode("utf-8"))
        chunks.append(
            (
                f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                f"Content-Type: {mime}\r\n\r\n"
            ).encode("utf-8")
        )
        chunks.append(content)
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def read_file_bytes(path: str | Path) -> bytes:
    return Path(path).read_bytes()


def _safe_error_excerpt(body: str, limit: int = 400) -> str:
    compact = " ".join(body.split())
    if len(compact) > limit:
        return compact[:limit] + "…"
    return compact
