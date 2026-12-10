"""Esquemas Pydantic: el contrato de entrada y salida de cada endpoint."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..domain.clock import iso
from ..domain.enums import BlockType, ContentType, DocumentStatus, LifecycleStage, MetadataType
from ..domain.models import Document, Template

UUID_PATTERN = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
NAME_PATTERN = r"^[\w][\w .\-]*$"
FIELD_KEY_PATTERN = r"^[a-z][a-z0-9_]*$"

EXAMPLE_TEMPLATE = {
    "name": "Plantilla Blog Técnico",
    "target_type": "DEV_BLOG",
    "is_default": True,
    "allow_published_edit": False,
    "metadata_contract": [
        {"field_key": "reading_time", "expected_type": "INT", "is_required": True},
        {"field_key": "canonical_tag", "expected_type": "STRING", "is_required": False},
    ],
    "layout_structure": {"regions": ["header", "main_canvas", "footer"]},
}

EXAMPLE_DOCUMENT = {
    "title": "Arquitectura de sistemas distribuidos",
    "slug": "arquitectura-sistemas-distribuidos",
    "content_type": "DEV_BLOG",
    "template_id": "0193a3b4-c5d6-7e8f-9a0b-1c2d3e4f5a6b",
    "metadata_values": {"reading_time": 8, "canonical_tag": "arquitectura"},
    "canvas_blocks": [
        {"block_type": "HEADING", "order_index": 1, "content_payload": {"text": "Introducción"}},
        {
            "block_type": "PARAGRAPH",
            "order_index": 2,
            "content_payload": {"text": "Un sistema distribuido reparte el trabajo entre varios nodos."},
        },
    ],
}


# -- errores ---------------------------------------------------------------------------------


class ErrorDetail(BaseModel):
    code: str = Field(examples=["SLUG_TAKEN"])
    message: str = Field(examples=["El slug ya está registrado"])
    details: Any = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


# -- plantillas ------------------------------------------------------------------------------


class MetadataRule(BaseModel):
    field_key: str = Field(min_length=1, max_length=64, pattern=FIELD_KEY_PATTERN, examples=["reading_time"])
    expected_type: MetadataType
    is_required: bool


class TemplateCreate(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [EXAMPLE_TEMPLATE]})

    name: str = Field(min_length=3, max_length=80, pattern=NAME_PATTERN)
    target_type: ContentType
    is_default: bool
    allow_published_edit: bool
    metadata_contract: list[MetadataRule] = Field(json_schema_extra={"minItems": 1})
    layout_structure: dict[str, Any]


class TemplateUpdate(BaseModel):
    name: str = Field(min_length=3, max_length=80, pattern=NAME_PATTERN)
    is_default: bool
    metadata_contract: list[MetadataRule] = Field(json_schema_extra={"minItems": 1})
    layout_structure: dict[str, Any]
    target_type: ContentType | None = Field(
        default=None, description="Inmutable: si se envía debe ser igual al actual; si cambia, 409."
    )
    allow_published_edit: bool | None = Field(
        default=None, description="Inmutable: si se envía debe ser igual al actual; si cambia, 409."
    )


class TemplateCreated(BaseModel):
    template_id: str
    name: str
    target_type: ContentType
    is_default: bool
    allow_published_edit: bool
    created_at: str

    @classmethod
    def of(cls, template: Template) -> TemplateCreated:
        return cls(
            template_id=template.template_id,
            name=template.name,
            target_type=template.target_type,
            is_default=template.is_default,
            allow_published_edit=template.allow_published_edit,
            created_at=iso(template.created_at) or "",
        )


class TemplateItem(BaseModel):
    template_id: str
    name: str
    target_type: ContentType
    is_default: bool
    allow_published_edit: bool
    metadata_contract: list[MetadataRule]
    layout_structure: dict[str, Any]

    @classmethod
    def of(cls, template: Template) -> TemplateItem:
        return cls(
            template_id=template.template_id,
            name=template.name,
            target_type=template.target_type,
            is_default=template.is_default,
            allow_published_edit=template.allow_published_edit,
            metadata_contract=template.metadata_contract,  # type: ignore[arg-type]
            layout_structure=template.layout_structure,
        )


class TemplatePage(BaseModel):
    items: list[TemplateItem]
    next_cursor: str | None = Field(description="Se envía como ?cursor= para pedir la página siguiente.")


class TemplateUpdated(BaseModel):
    template_id: str
    name: str
    is_default: bool
    metadata_contract: list[MetadataRule]
    layout_structure: dict[str, Any]

    @classmethod
    def of(cls, template: Template) -> TemplateUpdated:
        return cls(
            template_id=template.template_id,
            name=template.name,
            is_default=template.is_default,
            metadata_contract=template.metadata_contract,  # type: ignore[arg-type]
            layout_structure=template.layout_structure,
        )


class TemplateDeleted(BaseModel):
    deleted_template_id: str
    reassigned_drafts_count: int
    active_fallback_template_id: str


# -- documentos ------------------------------------------------------------------------------


class CanvasBlockIn(BaseModel):
    block_id: str | None = Field(
        default=None, description="Solo al editar (PUT): conserva un bloque existente. Sin id = bloque nuevo."
    )
    block_type: BlockType
    order_index: int = Field(ge=1, description="Secuencia 1..N sin huecos ni repetidos.")
    content_payload: dict[str, Any]
    style_config: dict[str, Any] | None = None


class CanvasBlockOut(BaseModel):
    block_id: str
    block_type: BlockType
    order_index: int
    content_payload: dict[str, Any]
    style_config: dict[str, Any] | None = None


class DocumentCreate(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [EXAMPLE_DOCUMENT]})

    title: str = Field(min_length=5, max_length=150)
    slug: str = Field(min_length=1, max_length=160, pattern=SLUG_PATTERN)
    content_type: ContentType
    template_id: str
    metadata_values: dict[str, Any] | None = None
    canvas_blocks: list[CanvasBlockIn] = Field(min_length=1)


class DocumentUpdate(BaseModel):
    title: str = Field(min_length=5, max_length=150)
    slug: str = Field(min_length=1, max_length=160, pattern=SLUG_PATTERN)
    template_id: str | None = Field(default=None, description="Solo en BORRADOR o EN_REVISION.")
    metadata_values: dict[str, Any] | None = Field(
        default=None, description="Si se omite se conservan los valores actuales."
    )
    canvas_blocks: list[CanvasBlockIn] = Field(min_length=1)


class Finding(BaseModel):
    issue: str = Field(min_length=1)
    line: int | None = Field(default=None, ge=1)
    block_id: str | None = None
    category: str | None = None


class Review(BaseModel):
    report_id: str
    findings: list[Finding]
    audited_at: str


class FrozenTemplate(BaseModel):
    source_template_id: str
    layout_structure: dict[str, Any]
    metadata_contract: list[MetadataRule]
    allow_published_edit: bool


class DocumentOut(BaseModel):
    document_id: str
    title: str
    slug: str
    content_type: ContentType
    status: DocumentStatus
    template_id: str
    frozen_template: FrozenTemplate | None = None
    metadata_values: dict[str, Any]
    canvas_blocks: list[CanvasBlockOut]
    latest_review: Review | None = None
    updated_at: str
    published_at: str | None = None

    @classmethod
    def of(cls, document: Document) -> DocumentOut:
        return cls.model_validate(document.to_dict())


class DocumentCreated(BaseModel):
    document_id: str
    status: DocumentStatus
    slug: str
    template_id: str
    updated_at: str

    @classmethod
    def of(cls, document: Document) -> DocumentCreated:
        return cls(
            document_id=document.document_id,
            status=document.status,
            slug=document.slug,
            template_id=document.template_id,
            updated_at=iso(document.updated_at) or "",
        )


class DocumentUpdated(BaseModel):
    document_id: str
    status: DocumentStatus
    updated_at: str
    recompilation_triggered: bool


class ReviewSubmitted(BaseModel):
    document_id: str
    status: DocumentStatus
    latest_review: Review | None = None


class ReviewReportIn(BaseModel):
    report_id: str = Field(pattern=UUID_PATTERN)
    findings: list[Finding]
    audited_at: datetime


class ReviewReportAck(BaseModel):
    document_id: str
    status: DocumentStatus
    report_id: str
    updated_at: str


class PublishIn(BaseModel):
    override_review_warnings: bool = Field(
        default=False,
        description="true confirma la publicación aunque el dictamen tenga observaciones.",
    )


class Published(BaseModel):
    document_id: str
    status: DocumentStatus
    frozen_template: FrozenTemplate
    published_at: str


class Archived(BaseModel):
    document_id: str
    status: DocumentStatus
    updated_at: str


class Metrics(BaseModel):
    document_id: str
    metric_reference_id: str
    views_total: int = Field(ge=0)
    unique_visitors: int = Field(ge=0)
    avg_dwell_time_sec: int = Field(ge=0)
    bounce_rate_bp: int = Field(ge=0, description="Puntos base: 3450 = 34.50 %")
    conversion_rate_bp: int = Field(ge=0, description="Puntos base: 420 = 4.20 %")
    ad_impressions: int = Field(ge=0)
    post_lifecycle_stage: LifecycleStage
