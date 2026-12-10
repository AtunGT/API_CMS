"""Endpoint 8: canal WebSocket de la vista dividida en tiempo real."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..domain import preview
from ..domain.clock import iso_ms, utcnow
from ..domain.errors import ConflictError, DomainError, NotFoundError
from ..infrastructure.repositories import SqlUnitOfWork
from .deps import api_key_is_valid

router = APIRouter()

CLOSE_UNAUTHORIZED = 4401
CLOSE_NOT_FOUND = 4404
CLOSE_CONFLICT = 4409


def _close_code(error: DomainError) -> int:
    if isinstance(error, NotFoundError):
        return CLOSE_NOT_FOUND
    if isinstance(error, ConflictError):
        return CLOSE_CONFLICT
    return 4400


class _Channel:
    """Envía mensajes JSON de uno en uno (el latido y las respuestas comparten el socket)."""

    def __init__(self, websocket: WebSocket) -> None:
        self.websocket = websocket
        self._lock = asyncio.Lock()

    async def send(self, message: dict[str, Any]) -> None:
        async with self._lock:
            await self.websocket.send_json(message)

    async def error(self, code: str, message: str, details: Any = None) -> None:
        await self.send({"type": "error", "code": code, "message": message, "details": details})

    async def fail(self, close_code: int, code: str, message: str) -> None:
        """Explica la causa y cierra el canal."""
        await self.error(code, message)
        await self.websocket.close(code=close_code)


async def _heartbeat(channel: _Channel, session_id: str, seconds: float) -> None:
    try:
        while True:
            await asyncio.sleep(seconds)
            await channel.send(
                {"type": "heartbeat", "session_id": session_id, "sync_timestamp": iso_ms(utcnow())}
            )
    except (WebSocketDisconnect, RuntimeError):
        return


@router.websocket("/api/v1/documents/{document_id}/live-preview")
async def live_preview(websocket: WebSocket, document_id: str) -> None:
    app = websocket.app
    settings = app.state.settings
    preview_server = app.state.neighbors.preview_server
    await websocket.accept()
    channel = _Channel(websocket)

    provided = websocket.headers.get("x-api-key") or websocket.query_params.get("api_key")
    if not api_key_is_valid(settings.api_key, provided):
        await channel.fail(CLOSE_UNAUTHORIZED, "UNAUTHORIZED", "Falta la X-API-Key o no es válida")
        return

    def with_uow(work: Any) -> Any:
        db = app.state.session_factory()
        try:
            return work(SqlUnitOfWork(db))
        finally:
            db.close()

    try:
        session = with_uow(lambda uow: preview.open_session(uow, document_id))
    except DomainError as exc:
        await channel.fail(_close_code(exc), exc.code, exc.message)
        return

    async def send_preview() -> None:
        try:
            payload = await preview.render(preview_server, session)
        except DomainError as exc:
            await channel.error(exc.code, exc.message, exc.details)
            return
        await channel.send(
            {
                "type": "preview",
                "session_id": session.session_id,
                "rendered_preview_payload": payload,
                "sync_timestamp": iso_ms(utcnow()),
            }
        )

    await channel.send(
        {
            "type": "session_opened",
            "session_id": session.session_id,
            "document_id": document_id,
            "status": session.status,
        }
    )
    await send_preview()
    heartbeat = asyncio.create_task(_heartbeat(channel, session.session_id, settings.heartbeat_seconds))
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                message = json.loads(raw)
            except ValueError:
                await channel.error("INVALID_MESSAGE", "El mensaje no es JSON válido")
                continue
            if not isinstance(message, dict):
                await channel.error("INVALID_MESSAGE", "El mensaje debe ser un objeto JSON")
                continue

            kind = message.get("type")
            if kind == "ping":
                await channel.send({"type": "pong", "session_id": session.session_id})
                continue
            if kind != "delta":
                await channel.error("UNKNOWN_MESSAGE_TYPE", "Tipos aceptados: delta y ping")
                continue
            if message.get("session_id") not in (None, session.session_id):
                await channel.error("SESSION_MISMATCH", "El session_id no corresponde a esta conexión")
                continue
            try:
                with_uow(lambda uow: preview.check_still_editable(uow, document_id))
            except DomainError as exc:
                await channel.fail(_close_code(exc), exc.code, exc.message)
                return
            try:
                session.apply_delta(
                    message.get("delta_canvas_blocks") or [],
                    message.get("delta_metadata_values") or {},
                )
            except DomainError as exc:
                await channel.error(exc.code, exc.message, exc.details)
                continue
            await send_preview()
    except WebSocketDisconnect:
        pass
    finally:
        heartbeat.cancel()
