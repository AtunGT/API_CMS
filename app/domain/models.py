"""Entidades del dominio: Template y Document."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .clock import iso
from .enums import ContentType, DocumentStatus


@dataclass
class Template:
    """Estructura base reutilizable: diseño, contrato de metadatos y política de edición."""

    template_id: str
    name: str
    target_type: ContentType
    is_default: bool
    allow_published_edit: bool
    metadata_contract: list[dict[str, Any]]
    layout_structure: dict[str, Any]
    created_at: datetime


@dataclass
class Document:
    """Unidad de contenido (blog técnico, landing o CV) con un lienzo de bloques."""

    document_id: str
    slug: str
    title: str
    content_type: ContentType
    status: DocumentStatus
    template_id: str
    canvas_blocks: list[dict[str, Any]]
    updated_at: datetime
    metadata_values: dict[str, Any] = field(default_factory=dict)
    frozen_template: dict[str, Any] | None = None
    latest_review: dict[str, Any] | None = None
    published_at: datetime | None = None

    def clone(self) -> Document:
        return copy.deepcopy(self)

    def to_dict(self) -> dict[str, Any]:
        """Vista completa del documento: la misma que devuelve el endpoint 6."""
        return {
            "document_id": self.document_id,
            "title": self.title,
            "slug": self.slug,
            "content_type": self.content_type.value,
            "status": self.status.value,
            "template_id": self.template_id,
            "frozen_template": copy.deepcopy(self.frozen_template),
            "metadata_values": copy.deepcopy(self.metadata_values),
            "canvas_blocks": copy.deepcopy(self.canvas_blocks),
            "latest_review": copy.deepcopy(self.latest_review),
            "updated_at": iso(self.updated_at),
            "published_at": iso(self.published_at),
        }
