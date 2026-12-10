"""Idempotency-Key: una misma operación nunca se ejecuta dos veces por un reintento de red."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse, Response

from ..domain.clock import utcnow
from ..domain.errors import DomainError
from ..infrastructure.idempotency_store import SqlIdempotencyStore
from .errors import ApiError, error_body, status_for

REPLAY_HEADER = "Idempotent-Replayed"
MAX_KEY_LENGTH = 255

Action = Callable[[], Awaitable[tuple[int, Any]]]


def _fingerprint(scope: str, body: Any) -> str:
    canonical = json.dumps({"scope": scope, "body": body}, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _respond(status_code: int, body: Any, *, replayed: bool = False) -> Response:
    headers = {REPLAY_HEADER: "true"} if replayed else None
    if status_code == 204:
        return Response(status_code=204, headers=headers)
    return JSONResponse(body, status_code=status_code, headers=headers)


async def run_idempotent(
    request: Request,
    store: SqlIdempotencyStore,
    *,
    key: str | None,
    window: timedelta,
    body: Any,
    action: Action,
) -> Response:
    """Ejecuta la acción una sola vez por clave.

    - Misma clave y mismo cuerpo dentro de la ventana: devuelve la respuesta original con la
      cabecera Idempotent-Replayed: true.
    - Misma clave con otro cuerpo u otra ruta: 422 IDEMPOTENCY_KEY_REUSED.
    - Sin clave: 400 IDEMPOTENCY_KEY_REQUIRED.
    Las respuestas 5xx no se guardan, para que el cliente pueda reintentar.
    """
    key = (key or "").strip()
    if not key:
        raise ApiError(400, "IDEMPOTENCY_KEY_REQUIRED", "Esta operación exige la cabecera Idempotency-Key")
    if len(key) > MAX_KEY_LENGTH:
        raise ApiError(422, "INVALID_IDEMPOTENCY_KEY", "La Idempotency-Key admite hasta 255 caracteres")

    scope = f"{request.method} {request.url.path}"
    fingerprint = _fingerprint(scope, body)
    stored = store.find(key)
    if stored is not None:
        if stored.request_hash != fingerprint:
            raise ApiError(
                422,
                "IDEMPOTENCY_KEY_REUSED",
                "La Idempotency-Key ya se usó con otra petición",
            )
        return _respond(stored.status_code, stored.body, replayed=True)

    try:
        status_code, payload = await action()
    except DomainError as exc:
        store.discard_pending()
        status_code = status_for(exc)
        payload = error_body(exc.code, exc.message, exc.details)
        if status_code >= 500:
            return _respond(status_code, payload)

    store.save(
        key=key,
        scope=scope,
        request_hash=fingerprint,
        status_code=status_code,
        body=payload,
        expires_at=utcnow() + window,
    )
    return _respond(status_code, payload)
