"""Dependencias de FastAPI: sesión de base de datos, servicios y autenticación."""

from __future__ import annotations

import hmac
from collections.abc import AsyncIterator

from fastapi import Depends, Request, Security
from fastapi.security import APIKeyHeader
from sqlalchemy.orm import Session

from ..domain.document_service import DocumentService
from ..domain.template_service import TemplateService
from ..infrastructure.idempotency_store import SqlIdempotencyStore
from ..infrastructure.repositories import SqlUnitOfWork
from .errors import ApiError

api_key_header = APIKeyHeader(
    name="X-API-Key",
    auto_error=False,
    description="Obligatoria solo cuando la variable de entorno API_KEY tiene valor.",
)


def api_key_is_valid(expected: str, provided: str | None) -> bool:
    if not expected:
        return True
    if not provided:
        return False
    return hmac.compare_digest(provided.encode(), expected.encode())


async def require_api_key(request: Request, provided: str | None = Security(api_key_header)) -> None:
    if not api_key_is_valid(request.app.state.settings.api_key, provided):
        raise ApiError(401, "UNAUTHORIZED", "Falta la cabecera X-API-Key o no es válida")


async def get_session(request: Request) -> AsyncIterator[Session]:
    session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()


async def get_uow(session: Session = Depends(get_session)) -> SqlUnitOfWork:
    return SqlUnitOfWork(session)


async def get_idempotency_store(session: Session = Depends(get_session)) -> SqlIdempotencyStore:
    return SqlIdempotencyStore(session)


async def get_template_service(uow: SqlUnitOfWork = Depends(get_uow)) -> TemplateService:
    return TemplateService(uow)


async def get_document_service(
    request: Request, uow: SqlUnitOfWork = Depends(get_uow)
) -> DocumentService:
    neighbors = request.app.state.neighbors
    return DocumentService(
        uow,
        review_agent=neighbors.review_agent,
        pipeline=neighbors.static_pipeline,
        analytics=neighbors.analytics,
    )
