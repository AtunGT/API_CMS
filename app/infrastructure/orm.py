"""Tablas de la base de datos: templates, documents e idempotency_keys."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class TemplateRow(Base):
    __tablename__ = "templates"

    template_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    target_type: Mapped[str] = mapped_column(String(20), index=True)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    allow_published_edit: Mapped[bool] = mapped_column(Boolean)
    metadata_contract: Mapped[list[Any]] = mapped_column(JSON)
    layout_structure: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DocumentRow(Base):
    __tablename__ = "documents"

    document_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    slug: Mapped[str] = mapped_column(String(160), unique=True)
    title: Mapped[str] = mapped_column(String(150))
    content_type: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), index=True)
    # Sin llave foránea a templates: un documento publicado sobrevive al borrado de su
    # plantilla porque vive de su frozen_template (Invariante 4).
    template_id: Mapped[str] = mapped_column(String(36), index=True)
    canvas_blocks: Mapped[list[Any]] = mapped_column(JSON)
    metadata_values: Mapped[dict[str, Any]] = mapped_column(JSON)
    frozen_template: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    latest_review: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class IdempotencyRow(Base):
    __tablename__ = "idempotency_keys"

    key: Mapped[str] = mapped_column(String(255), primary_key=True)
    scope: Mapped[str] = mapped_column(String(255))
    request_hash: Mapped[str] = mapped_column(String(64))
    status_code: Mapped[int] = mapped_column(Integer)
    response_body: Mapped[Any] = mapped_column(JSON, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
