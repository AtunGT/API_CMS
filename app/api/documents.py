"""Endpoints de documentos (5 a 7 y 9 a 14)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Header, Request
from fastapi.responses import JSONResponse, Response

from ..domain.clock import iso
from ..domain.document_service import DocumentService
from ..infrastructure.idempotency_store import SqlIdempotencyStore
from .deps import get_document_service, get_idempotency_store, require_api_key
from .errors import error_responses
from .idempotency import run_idempotent
from .schemas import (
    Archived,
    DocumentCreate,
    DocumentCreated,
    DocumentOut,
    DocumentUpdate,
    DocumentUpdated,
    Metrics,
    PublishIn,
    Published,
    ReviewReportAck,
    ReviewReportIn,
    ReviewSubmitted,
)

router = APIRouter(prefix="/api/v1/documents", tags=["Documentos"], dependencies=[Depends(require_api_key)])

IdempotencyKey = Annotated[
    str | None,
    Header(alias="Idempotency-Key", description="Clave única por operación (1 h en submit-review, 24 h en el resto)."),
]
Service = Annotated[DocumentService, Depends(get_document_service)]
Store = Annotated[SqlIdempotencyStore, Depends(get_idempotency_store)]

DAY = timedelta(hours=24)
HOUR = timedelta(hours=1)


@router.post(
    "",
    status_code=201,
    response_model=DocumentCreated,
    summary="5 · Crear documento en borrador",
    description="El block_id de cada bloque lo genera el sistema.",
    responses=error_responses(400, 401, 409, 422),
)
async def create_document(
    payload: DocumentCreate,
    request: Request,
    service: Service,
    store: Store,
    idempotency_key: IdempotencyKey = None,
) -> Response:
    body = payload.model_dump(mode="json")

    async def action() -> tuple[int, dict]:
        document = service.create(**body)
        return 201, DocumentCreated.of(document).model_dump(mode="json")

    return await run_idempotent(request, store, key=idempotency_key, window=DAY, body=body, action=action)


@router.get(
    "/{document_id}",
    response_model=DocumentOut,
    summary="6 · Obtener documento",
    responses=error_responses(401, 404),
)
async def get_document(document_id: str, service: Service) -> DocumentOut:
    return DocumentOut.of(service.get(document_id))


@router.put(
    "/{document_id}",
    response_model=DocumentUpdated,
    summary="7 · Editar lienzo y metadatos",
    description="Para conservar un bloque se envía su block_id; un bloque sin id es nuevo. Editar un documento "
    "EN_REVISION lo regresa a BORRADOR. Si está PUBLICADO y su plantilla congelada lo permite, se guarda y se "
    "vuelve a compilar el sitio (202 si el pipeline excede su umbral).",
    responses={
        202: {"model": DocumentUpdated, "description": "Guardado; el pipeline sigue compilando en segundo plano"},
        **error_responses(401, 404, 409, 422, 503),
    },
)
async def update_document(document_id: str, payload: DocumentUpdate, service: Service) -> JSONResponse:
    result = await service.update(document_id, **payload.model_dump(mode="json"))
    body = DocumentUpdated(
        document_id=result.document.document_id,
        status=result.document.status,
        updated_at=iso(result.document.updated_at) or "",
        recompilation_triggered=result.recompilation_triggered,
    )
    return JSONResponse(body.model_dump(mode="json"), status_code=202 if result.pending else 200)


@router.post(
    "/{document_id}/submit-review",
    response_model=ReviewSubmitted,
    summary="9 · Solicitar auditoría al agente experto",
    description="El documento pasa a EN_REVISION. Si el agente responde a tiempo, el dictamen viene en la "
    "respuesta (200); si tarda más de 8 s, la respuesta es 202 y el dictamen llega por el endpoint 10.",
    responses={
        202: {"model": ReviewSubmitted, "description": "En revisión; el dictamen llegará por el callback"},
        **error_responses(400, 401, 404, 409, 422, 503),
    },
)
async def submit_review(
    document_id: str,
    request: Request,
    service: Service,
    store: Store,
    idempotency_key: IdempotencyKey = None,
) -> Response:
    async def action() -> tuple[int, dict]:
        document, pending = await service.submit_review(document_id)
        body = ReviewSubmitted(
            document_id=document.document_id, status=document.status, latest_review=document.latest_review
        )
        return (202 if pending else 200), body.model_dump(mode="json")

    return await run_idempotent(request, store, key=idempotency_key, window=HOUR, body={}, action=action)


@router.post(
    "/{document_id}/review-report",
    response_model=ReviewReportAck,
    summary="10 · Recibir dictamen del agente experto (callback)",
    responses=error_responses(400, 401, 404, 409, 422),
)
async def receive_review_report(
    document_id: str,
    payload: ReviewReportIn,
    request: Request,
    service: Service,
    store: Store,
    idempotency_key: IdempotencyKey = None,
) -> Response:
    body = payload.model_dump(mode="json")

    async def action() -> tuple[int, dict]:
        document = service.receive_review(document_id, body)
        ack = ReviewReportAck(
            document_id=document.document_id,
            status=document.status,
            report_id=document.latest_review["report_id"],  # type: ignore[index]
            updated_at=iso(document.updated_at) or "",
        )
        return 200, ack.model_dump(mode="json")

    return await run_idempotent(request, store, key=idempotency_key, window=DAY, body=body, action=action)


@router.post(
    "/{document_id}/publish",
    response_model=Published,
    summary="11 · Publicar y avisar al pipeline estático",
    description="Copia layout_structure, metadata_contract y allow_published_edit de la plantilla en "
    "frozen_template. Exige el 100 % de los metadatos obligatorios. Si el dictamen tiene observaciones, "
    "hay que enviar override_review_warnings = true.",
    responses={
        202: {"model": Published, "description": "Publicado; el pipeline sigue compilando en segundo plano"},
        **error_responses(400, 401, 404, 409, 422, 503),
    },
)
async def publish_document(
    document_id: str,
    request: Request,
    service: Service,
    store: Store,
    payload: Annotated[PublishIn | None, Body()] = None,
    idempotency_key: IdempotencyKey = None,
) -> Response:
    options = payload or PublishIn()
    body = options.model_dump(mode="json")

    async def action() -> tuple[int, dict]:
        document, pending = await service.publish(
            document_id, override_review_warnings=options.override_review_warnings
        )
        published = Published(
            document_id=document.document_id,
            status=document.status,
            frozen_template=document.frozen_template,  # type: ignore[arg-type]
            published_at=iso(document.published_at) or "",
        )
        return (202 if pending else 200), published.model_dump(mode="json")

    return await run_idempotent(request, store, key=idempotency_key, window=DAY, body=body, action=action)


@router.post(
    "/{document_id}/archive",
    response_model=Archived,
    summary="12 · Archivar publicación",
    description="Solo desde PUBLICADO. ARCHIVADO es terminal: ya no se edita, publica ni borra.",
    responses=error_responses(400, 401, 404, 409),
)
async def archive_document(
    document_id: str,
    request: Request,
    service: Service,
    store: Store,
    idempotency_key: IdempotencyKey = None,
) -> Response:
    async def action() -> tuple[int, dict]:
        document = service.archive(document_id)
        archived = Archived(
            document_id=document.document_id,
            status=document.status,
            updated_at=iso(document.updated_at) or "",
        )
        return 200, archived.model_dump(mode="json")

    return await run_idempotent(request, store, key=idempotency_key, window=DAY, body={}, action=action)


@router.delete(
    "/{document_id}",
    status_code=204,
    summary="13 · Eliminar borrador",
    description="Las publicaciones nunca se borran físicamente: un documento PUBLICADO o ARCHIVADO responde 409.",
    responses=error_responses(401, 404, 409),
)
async def delete_document(document_id: str, service: Service) -> Response:
    service.delete(document_id)
    return Response(status_code=204)


@router.get(
    "/{document_id}/metrics",
    response_model=Metrics,
    summary="14 · Métricas en tiempo real",
    description="La API es un pasamanos: no guarda caché y cada consulta va al servicio analítico. "
    "Las tasas vienen en puntos base (3450 = 34.50 %).",
    responses=error_responses(401, 404, 409, 422, 503, 504),
)
async def get_metrics(
    document_id: str,
    service: Service,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Metrics:
    data = await service.metrics(document_id, date_from=date_from, date_to=date_to)
    return Metrics(**data)
