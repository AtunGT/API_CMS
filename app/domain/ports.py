"""Puertos: las interfaces que la capa de Infraestructura implementa.

La capa de Negocio solo conoce estas interfaces. No sabe si detrás hay SQLite o PostgreSQL, ni si
un vecino es un servicio HTTP real o el simulador incluido en la API.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import Any, Protocol

from .enums import ContentType, DocumentStatus
from .models import Document, Template


class TemplateRepository(Protocol):
    def get(self, template_id: str) -> Template | None: ...

    def get_by_name(self, name: str) -> Template | None: ...

    def list_page(
        self, target_type: ContentType | None, cursor: str | None, limit: int
    ) -> list[Template]: ...

    def count(self) -> int: ...

    def most_recent(
        self, *, exclude_id: str, target_type: ContentType | None = None
    ) -> Template | None: ...

    def add(self, template: Template) -> None: ...

    def save(self, template: Template) -> None: ...

    def delete(self, template_id: str) -> None: ...

    def clear_default(self, *, except_id: str) -> None: ...


class DocumentRepository(Protocol):
    def get(self, document_id: str) -> Document | None: ...

    def get_by_slug(self, slug: str) -> Document | None: ...

    def list_by_template(
        self, template_id: str, statuses: list[DocumentStatus]
    ) -> list[Document]: ...

    def add(self, document: Document) -> None: ...

    def save(self, document: Document) -> None: ...

    def delete(self, document_id: str) -> None: ...


class UnitOfWork(Protocol):
    templates: TemplateRepository
    documents: DocumentRepository

    def commit(self) -> None: ...

    def rollback(self) -> None: ...


class Outcome(str, Enum):
    DONE = "DONE"  # el vecino respondió dentro del umbral
    PENDING = "PENDING"  # excedió el umbral; termina en segundo plano
    UNAVAILABLE = "UNAVAILABLE"  # no se pudo conectar o respondió fuera de contrato


@dataclass
class NeighborResult:
    outcome: Outcome
    data: dict[str, Any] | None = None
    detail: str | None = None


class ReviewAgent(Protocol):
    async def request_review(self, document: Document) -> NeighborResult: ...


class PreviewServer(Protocol):
    async def render(self, request: dict[str, Any]) -> NeighborResult: ...


class StaticPipeline(Protocol):
    async def notify(self, event: str, document: dict[str, Any]) -> NeighborResult: ...


class AnalyticsService(Protocol):
    async def fetch_metrics(
        self, document_id: str, date_from: date | None, date_to: date | None
    ) -> NeighborResult: ...
