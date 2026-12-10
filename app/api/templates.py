"""Endpoints de plantillas (1 a 4)."""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import Response

from ..domain.enums import ContentType
from ..domain.template_service import TemplateService
from ..infrastructure.idempotency_store import SqlIdempotencyStore
from .deps import get_idempotency_store, get_template_service, require_api_key
from .errors import error_responses
from .idempotency import run_idempotent
from .schemas import (
    TemplateCreate,
    TemplateCreated,
    TemplateDeleted,
    TemplateItem,
    TemplatePage,
    TemplateUpdate,
    TemplateUpdated,
)

router = APIRouter(prefix="/api/v1/templates", tags=["Plantillas"], dependencies=[Depends(require_api_key)])

IdempotencyKey = Annotated[
    str | None,
    Header(alias="Idempotency-Key", description="Clave única por operación; se recuerda 24 h."),
]
Service = Annotated[TemplateService, Depends(get_template_service)]
Store = Annotated[SqlIdempotencyStore, Depends(get_idempotency_store)]


@router.post(
    "",
    status_code=201,
    response_model=TemplateCreated,
    summary="1 · Crear plantilla",
    description="La primera plantilla del sistema queda como plantilla por defecto aunque se envíe "
    "is_default = false. Si se marca is_default = true, las demás pierden la bandera.",
    responses=error_responses(400, 401, 409, 422),
)
async def create_template(
    payload: TemplateCreate,
    request: Request,
    service: Service,
    store: Store,
    idempotency_key: IdempotencyKey = None,
) -> Response:
    body = payload.model_dump(mode="json")

    async def action() -> tuple[int, dict]:
        template = service.create(**body)
        return 201, TemplateCreated.of(template).model_dump(mode="json")

    return await run_idempotent(
        request, store, key=idempotency_key, window=timedelta(hours=24), body=body, action=action
    )


@router.get(
    "",
    response_model=TemplatePage,
    summary="2 · Listar plantillas",
    description="Paginación por cursor: si next_cursor no es nulo, se envía como ?cursor= para la página siguiente.",
    responses=error_responses(401, 422),
)
async def list_templates(
    service: Service,
    target_type: ContentType | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> TemplatePage:
    items, next_cursor = service.list(target_type=target_type, cursor=cursor, limit=limit)
    return TemplatePage(items=[TemplateItem.of(item) for item in items], next_cursor=next_cursor)


@router.put(
    "/{template_id}",
    response_model=TemplateUpdated,
    summary="3 · Actualizar plantilla",
    description="target_type y allow_published_edit son inmutables: enviarlos con otro valor responde 409.",
    responses=error_responses(401, 404, 409, 422),
)
async def update_template(template_id: str, payload: TemplateUpdate, service: Service) -> TemplateUpdated:
    template = service.update(template_id, **payload.model_dump(mode="json"))
    return TemplateUpdated.of(template)


@router.delete(
    "/{template_id}",
    response_model=TemplateDeleted,
    summary="4 · Eliminar plantilla con reasignación",
    description="Los documentos en BORRADOR o EN_REVISION pasan a la plantilla de respaldo: la enviada en "
    "fallback_template_id o, si no se envía, la más reciente del mismo target_type. Si la plantilla "
    "eliminada era la de por defecto, la bandera pasa a la de respaldo. Los documentos publicados no "
    "cambian porque viven de su frozen_template.",
    responses=error_responses(401, 404, 409, 422),
)
async def delete_template(
    template_id: str, service: Service, fallback_template_id: str | None = None
) -> TemplateDeleted:
    result = service.delete(template_id, fallback_template_id)
    return TemplateDeleted(
        deleted_template_id=result.deleted_template_id,
        reassigned_drafts_count=result.reassigned_drafts_count,
        active_fallback_template_id=result.active_fallback_template_id,
    )
