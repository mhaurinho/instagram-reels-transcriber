"""Tiny HTTP helpers using the standard library (JSON + multipart uploads + retries)."""

from __future__ import annotations

import http.client
import json
import time
import uuid
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

RETRYABLE_STATUS_CODES = {429, 502, 503, 504}
DEFAULT_MAX_RETRIES = 2
DEFAULT_RETRY_BACKOFF = 0.5
MAX_RETRY_AFTER_SEC = 30.0


class HttpError(RuntimeError):
    def __init__(self, message: str, status: int | None = None, body: str | None = None):
        super().__init__(message)
        self.status = status
        self.body = body


def _retry_delay_seconds(exc: HTTPError, default_delay: float) -> float:
    headers = getattr(exc, "headers", None)
    if headers is not None and hasattr(headers, "get"):
        raw = headers.get("Retry-After")
        if raw is not None:
            try:
                parsed = float(str(raw).strip())
                if parsed >= 0:
                    return min(parsed, MAX_RETRY_AFTER_SEC)
            except ValueError:
                pass
    return default_delay


def _open_with_retry(
    request: Request,
    *,
    url: str,
    timeout: int,
    max_retries: int = DEFAULT_MAX_RETRIES,
    backoff: float = DEFAULT_RETRY_BACKOFF,
    sleep_fn: Callable[[float], None] | None = None,
) -> bytes:
    sleep = sleep_fn if sleep_fn is not None else time.sleep
    attempts = max(1, int(max_retries) + 1)
    last_exc: HttpError | None = None
    for attempt in range(attempts):
        try:
            with urlopen(request, timeout=timeout) as response:
                return response.read()
        except HTTPError as exc:
            error_body = exc.read().decode("utf-8", errors="replace")
            err = HttpError(
                f"HTTP {exc.code} em {url}: {_safe_error_excerpt(error_body)}",
                status=exc.code,
                body=error_body,
            )
            last_exc = err
            if exc.code in RETRYABLE_STATUS_CODES and attempt < attempts - 1:
                sleep(_retry_delay_seconds(exc, backoff * (2**attempt)))
                continue
            raise err from exc
        except (URLError, TimeoutError, ConnectionResetError, http.client.HTTPException, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            err = HttpError(f"Falha de rede em {url}: {reason}")
            last_exc = err
            if attempt < attempts - 1:
                sleep(backoff * (2**attempt))
                continue
            raise err from exc
    assert last_exc is not None
    raise last_exc


def post_json(
    url: str,
    payload: dict[str, Any],
    *,
    headers: dict[str, str],
    timeout: int = 60,
    max_retries: int = DEFAULT_MAX_RETRIES,
    backoff: float = DEFAULT_RETRY_BACKOFF,
) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    request_headers = dict(headers)
    request_headers.setdefault("Content-Type", "application/json")
    request = Request(url, data=body, headers=request_headers, method="POST")
    raw = _open_with_retry(
        request,
        url=url,
        timeout=timeout,
        max_retries=max_retries,
        backoff=backoff,
    )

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
    max_retries: int = DEFAULT_MAX_RETRIES,
    backoff: float = DEFAULT_RETRY_BACKOFF,
) -> dict[str, Any]:
    body, content_type = encode_multipart(fields, files)
    request_headers = dict(headers)
    request_headers["Content-Type"] = content_type
    request = Request(url, data=body, headers=request_headers, method="POST")
    raw = _open_with_retry(
        request,
        url=url,
        timeout=timeout,
        max_retries=max_retries,
        backoff=backoff,
    )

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
        safe_name = str(filename).replace("\r", "").replace("\n", "").replace('"', "_")
        chunks.append(f"--{boundary}\r\n".encode("utf-8"))
        chunks.append(
            (
                f'Content-Disposition: form-data; name="{name}"; filename="{safe_name}"\r\n'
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
