"""Construcción de la aplicación FastAPI: une las tres capas."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import __version__
from .api import documents, preview, templates
from .api.errors import install_error_handlers
from .api.idempotency import REPLAY_HEADER
from .config import Settings
from .infrastructure import orm  # noqa: F401  (registra las tablas en Base.metadata)
from .infrastructure.db import Base, build_engine, build_session_factory
from .infrastructure.neighbors import build_neighbors

DESCRIPTION = """
API de Gestión de Contenido y Orquestación Editorial. Administra plantillas y documentos armados con
bloques, y coordina la vista previa en tiempo real, la revisión por un agente externo, la compilación
del sitio estático y la consulta de métricas.

**Convenciones**

- Formato JSON en UTF-8; fechas ISO 8601 en UTC con sufijo `Z`.
- Identificadores UUIDv7 generados por el sistema.
- `X-API-Key` obligatoria cuando la variable `API_KEY` tiene valor.
- `Idempotency-Key` obligatoria en los endpoints 1, 5, 9, 10, 11 y 12.
- Todos los errores tienen la forma `{"error": {"code", "message", "details"}}`.

**Endpoint 8 (WebSocket):** `ws://<host>/api/v1/documents/{document_id}/live-preview`.
Swagger UI no puede probar WebSockets; el protocolo está en el README.
"""

TAGS = [
    {"name": "Plantillas", "description": "Estructura base, contrato de metadatos y política de edición."},
    {"name": "Documentos", "description": "Ciclo de vida BORRADOR → EN_REVISION → PUBLICADO → ARCHIVADO."},
    {"name": "Sistema", "description": "Estado del servicio."},
]


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    engine = build_engine(settings.database_url)
    Base.metadata.create_all(engine)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        await app.state.neighbors.aclose()
        engine.dispose()

    app = FastAPI(
        title="cms-core-api",
        version=__version__,
        summary="API de Gestión de Contenido y Orquestación Editorial",
        description=DESCRIPTION,
        openapi_tags=TAGS,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.session_factory = build_session_factory(engine)
    # Fábrica de clientes HTTP hacia los vecinos. Las pruebas la reemplazan por un transporte simulado.
    app.state.client_factory = httpx.AsyncClient
    app.state.neighbors = build_neighbors(settings, client_factory=lambda: app.state.client_factory())

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(settings.cors_origins),
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=[REPLAY_HEADER],
        )

    install_error_handlers(app)
    app.include_router(templates.router)
    app.include_router(documents.router)
    app.include_router(preview.router)

    @app.get("/health", tags=["Sistema"], summary="Estado del servicio")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    return app
