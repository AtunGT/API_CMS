"""Almacén de respuestas para la cabecera Idempotency-Key."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from ..domain.clock import as_utc, utcnow
from .orm import IdempotencyRow


@dataclass
class StoredResponse:
    request_hash: str
    status_code: int
    body: Any


class SqlIdempotencyStore:
    def __init__(self, session: Session) -> None:
        self._session = session

    def find(self, key: str) -> StoredResponse | None:
        """Devuelve la respuesta guardada para la clave, o None si no existe o ya venció."""
        row = self._session.get(IdempotencyRow, key, populate_existing=True)
        if row is None:
            return None
        if as_utc(row.expires_at) <= utcnow():
            self._session.delete(row)
            self._session.commit()
            return None
        return StoredResponse(row.request_hash, row.status_code, row.response_body)

    def save(
        self,
        *,
        key: str,
        scope: str,
        request_hash: str,
        status_code: int,
        body: Any,
        expires_at: datetime,
    ) -> None:
        row = self._session.get(IdempotencyRow, key)
        if row is None:
            row = IdempotencyRow(key=key)
            self._session.add(row)
        row.scope = scope
        row.request_hash = request_hash
        row.status_code = status_code
        row.response_body = body
        row.expires_at = expires_at
        self._session.commit()

    def discard_pending(self) -> None:
        """Descarta cambios sin confirmar cuando la operación terminó en error."""
        self._session.rollback()
