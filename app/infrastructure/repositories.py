"""Repositorios SQLAlchemy: traducen entre las filas de la base y las entidades del dominio."""

from __future__ import annotations

import copy

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..domain.clock import as_utc
from ..domain.enums import ContentType, DocumentStatus
from ..domain.models import Document, Template
from .orm import DocumentRow, TemplateRow


def _to_template(row: TemplateRow) -> Template:
    return Template(
        template_id=row.template_id,
        name=row.name,
        target_type=ContentType(row.target_type),
        is_default=row.is_default,
        allow_published_edit=row.allow_published_edit,
        metadata_contract=copy.deepcopy(row.metadata_contract),
        layout_structure=copy.deepcopy(row.layout_structure),
        created_at=as_utc(row.created_at),
    )


def _fill_template(row: TemplateRow, template: Template) -> None:
    row.name = template.name
    row.target_type = template.target_type.value
    row.is_default = template.is_default
    row.allow_published_edit = template.allow_published_edit
    row.metadata_contract = copy.deepcopy(template.metadata_contract)
    row.layout_structure = copy.deepcopy(template.layout_structure)
    row.created_at = template.created_at


def _to_document(row: DocumentRow) -> Document:
    return Document(
        document_id=row.document_id,
        slug=row.slug,
        title=row.title,
        content_type=ContentType(row.content_type),
        status=DocumentStatus(row.status),
        template_id=row.template_id,
        canvas_blocks=copy.deepcopy(row.canvas_blocks),
        metadata_values=copy.deepcopy(row.metadata_values or {}),
        frozen_template=copy.deepcopy(row.frozen_template),
        latest_review=copy.deepcopy(row.latest_review),
        updated_at=as_utc(row.updated_at),
        published_at=as_utc(row.published_at) if row.published_at else None,
    )


def _fill_document(row: DocumentRow, document: Document) -> None:
    row.slug = document.slug
    row.title = document.title
    row.content_type = document.content_type.value
    row.status = document.status.value
    row.template_id = document.template_id
    row.canvas_blocks = copy.deepcopy(document.canvas_blocks)
    row.metadata_values = copy.deepcopy(document.metadata_values)
    row.frozen_template = copy.deepcopy(document.frozen_template)
    row.latest_review = copy.deepcopy(document.latest_review)
    row.updated_at = document.updated_at
    row.published_at = document.published_at


class SqlTemplateRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, template_id: str) -> Template | None:
        row = self._session.get(TemplateRow, template_id, populate_existing=True)
        return _to_template(row) if row else None

    def get_by_name(self, name: str) -> Template | None:
        stmt = select(TemplateRow).where(func.lower(TemplateRow.name) == name.lower())
        row = self._session.scalars(stmt).first()
        return _to_template(row) if row else None

    def list_page(
        self, target_type: ContentType | None, cursor: str | None, limit: int
    ) -> list[Template]:
        stmt = select(TemplateRow).order_by(TemplateRow.template_id).limit(limit)
        if target_type is not None:
            stmt = stmt.where(TemplateRow.target_type == target_type.value)
        if cursor:
            stmt = stmt.where(TemplateRow.template_id > cursor)
        return [_to_template(row) for row in self._session.scalars(stmt)]

    def count(self) -> int:
        return self._session.scalar(select(func.count()).select_from(TemplateRow)) or 0

    def most_recent(
        self, *, exclude_id: str, target_type: ContentType | None = None
    ) -> Template | None:
        # Los UUIDv7 crecen con el tiempo: el id mayor es la plantilla más reciente.
        stmt = (
            select(TemplateRow)
            .where(TemplateRow.template_id != exclude_id)
            .order_by(TemplateRow.template_id.desc())
            .limit(1)
        )
        if target_type is not None:
            stmt = stmt.where(TemplateRow.target_type == target_type.value)
        row = self._session.scalars(stmt).first()
        return _to_template(row) if row else None

    def add(self, template: Template) -> None:
        row = TemplateRow(template_id=template.template_id)
        _fill_template(row, template)
        self._session.add(row)

    def save(self, template: Template) -> None:
        row = self._session.get(TemplateRow, template.template_id)
        if row is None:
            self.add(template)
            return
        _fill_template(row, template)

    def delete(self, template_id: str) -> None:
        row = self._session.get(TemplateRow, template_id)
        if row is not None:
            self._session.delete(row)

    def clear_default(self, *, except_id: str) -> None:
        self._session.execute(
            update(TemplateRow).where(TemplateRow.template_id != except_id).values(is_default=False)
        )


class SqlDocumentRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, document_id: str) -> Document | None:
        row = self._session.get(DocumentRow, document_id, populate_existing=True)
        return _to_document(row) if row else None

    def get_by_slug(self, slug: str) -> Document | None:
        row = self._session.scalars(select(DocumentRow).where(DocumentRow.slug == slug)).first()
        return _to_document(row) if row else None

    def list_by_template(self, template_id: str, statuses: list[DocumentStatus]) -> list[Document]:
        stmt = select(DocumentRow).where(
            DocumentRow.template_id == template_id,
            DocumentRow.status.in_([status.value for status in statuses]),
        )
        return [_to_document(row) for row in self._session.scalars(stmt)]

    def add(self, document: Document) -> None:
        row = DocumentRow(document_id=document.document_id)
        _fill_document(row, document)
        self._session.add(row)

    def save(self, document: Document) -> None:
        row = self._session.get(DocumentRow, document.document_id)
        if row is None:
            self.add(document)
            return
        _fill_document(row, document)

    def delete(self, document_id: str) -> None:
        row = self._session.get(DocumentRow, document_id)
        if row is not None:
            self._session.delete(row)


class SqlUnitOfWork:
    """Agrupa los repositorios de una petición sobre una misma sesión de base de datos."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.templates = SqlTemplateRepository(session)
        self.documents = SqlDocumentRepository(session)

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()
