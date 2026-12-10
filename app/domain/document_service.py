"""Casos de uso de documentos (endpoints 5 a 7 y 9 a 14)."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from .blocks import build_canvas, has_text_content
from .clock import as_utc, iso, utcnow
from .enums import ContentType, DocumentStatus, LifecycleStage
from .errors import (
    ConflictError,
    NeighborTimeoutError,
    NeighborUnavailableError,
    NotFoundError,
    RuleViolationError,
)
from .ids import uuid7
from .metadata import validate_values
from .models import Document, Template
from .ports import AnalyticsService, Outcome, ReviewAgent, StaticPipeline, UnitOfWork

METRIC_COUNTERS = (
    "views_total",
    "unique_visitors",
    "avg_dwell_time_sec",
    "bounce_rate_bp",
    "conversion_rate_bp",
    "ad_impressions",
)


@dataclass
class UpdateResult:
    document: Document
    recompilation_triggered: bool
    pending: bool


def ensure_editable(document: Document) -> None:
    """Invariantes 2 y 5: lo archivado no se edita; lo publicado solo si la plantilla congelada lo permite."""
    if document.status is DocumentStatus.ARCHIVADO:
        raise ConflictError("DOCUMENT_ARCHIVED", "El documento está archivado y ya no se puede editar")
    if document.status is DocumentStatus.PUBLICADO and not (document.frozen_template or {}).get(
        "allow_published_edit", False
    ):
        raise ConflictError(
            "PUBLISHED_EDIT_NOT_ALLOWED",
            "La plantilla congelada no permite editar este documento publicado",
        )


def normalize_review(data: dict[str, Any]) -> dict[str, Any]:
    """Da forma uniforme al dictamen, venga de la respuesta del agente o de su callback."""
    findings = []
    for item in data.get("findings") or []:
        if not isinstance(item, dict) or not isinstance(item.get("issue"), str):
            continue
        findings.append(
            {
                "block_id": item.get("block_id") if isinstance(item.get("block_id"), str) else None,
                "line": item.get("line") if isinstance(item.get("line"), int) else None,
                "category": item.get("category") if isinstance(item.get("category"), str) else None,
                "issue": item["issue"],
            }
        )
    audited = data.get("audited_at")
    audited_at = utcnow()
    if isinstance(audited, datetime):
        audited_at = as_utc(audited)
    elif isinstance(audited, str):
        try:
            audited_at = as_utc(datetime.fromisoformat(audited.replace("Z", "+00:00")))
        except ValueError:
            pass
    report_id = data.get("report_id")
    return {
        "report_id": report_id if isinstance(report_id, str) and report_id else uuid7(),
        "findings": findings,
        "audited_at": iso(audited_at),
    }


def _check_metrics(data: dict[str, Any] | None) -> dict[str, Any]:
    try:
        assert data is not None
        result: dict[str, Any] = {"metric_reference_id": str(data["metric_reference_id"])}
        for name in METRIC_COUNTERS:
            value = data[name]
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"{name} debe ser un entero mayor o igual a cero")
            result[name] = value
        result["post_lifecycle_stage"] = LifecycleStage(data["post_lifecycle_stage"]).value
    except (AssertionError, KeyError, TypeError, ValueError) as exc:
        raise NeighborUnavailableError(
            "ANALYTICS_INVALID_RESPONSE",
            "El servicio analítico respondió fuera de contrato",
            {"detail": str(exc)},
        ) from exc
    return result


class DocumentService:
    def __init__(
        self,
        uow: UnitOfWork,
        *,
        review_agent: ReviewAgent,
        pipeline: StaticPipeline,
        analytics: AnalyticsService,
    ) -> None:
        self.uow = uow
        self.review_agent = review_agent
        self.pipeline = pipeline
        self.analytics = analytics

    # -- apoyo -------------------------------------------------------------------------------

    def get(self, document_id: str) -> Document:
        document = self.uow.documents.get(document_id)
        if document is None:
            raise NotFoundError(
                "DOCUMENT_NOT_FOUND", "El documento no existe", {"document_id": document_id}
            )
        return document

    def _template_for(self, template_id: str, content_type: ContentType) -> Template:
        template = self.uow.templates.get(template_id)
        if template is None:
            raise RuleViolationError(
                "TEMPLATE_NOT_FOUND", "La plantilla no existe", {"template_id": template_id}
            )
        if template.target_type != content_type:
            raise RuleViolationError(
                "TEMPLATE_TYPE_MISMATCH",
                "El target_type de la plantilla no coincide con el content_type del documento",
                {"target_type": template.target_type.value, "content_type": content_type.value},
            )
        return template

    def _ensure_slug_free(self, slug: str, own_id: str | None = None) -> None:
        other = self.uow.documents.get_by_slug(slug)
        if other is not None and other.document_id != own_id:
            raise ConflictError("SLUG_TAKEN", "El slug ya está registrado", {"slug": slug})

    def _restore(self, snapshot: Document) -> None:
        """Deshace un cambio ya guardado cuando el vecino que debía confirmarlo no está disponible."""
        self.uow.documents.save(snapshot)
        self.uow.commit()

    # -- endpoint 5 --------------------------------------------------------------------------

    def create(
        self,
        *,
        title: str,
        slug: str,
        content_type: str,
        template_id: str,
        metadata_values: dict[str, Any] | None,
        canvas_blocks: list[dict[str, Any]],
    ) -> Document:
        self._ensure_slug_free(slug)
        kind = ContentType(content_type)
        template = self._template_for(template_id, kind)
        blocks = build_canvas(canvas_blocks)
        values = validate_values(template.metadata_contract, metadata_values or {}, require_all=False)
        document = Document(
            document_id=uuid7(),
            slug=slug,
            title=title.strip(),
            content_type=kind,
            status=DocumentStatus.BORRADOR,
            template_id=template.template_id,
            canvas_blocks=blocks,
            metadata_values=values,
            updated_at=utcnow(),
        )
        self.uow.documents.add(document)
        self.uow.commit()
        return document

    # -- endpoint 7 --------------------------------------------------------------------------

    async def update(
        self,
        document_id: str,
        *,
        title: str,
        slug: str,
        canvas_blocks: list[dict[str, Any]],
        template_id: str | None = None,
        metadata_values: dict[str, Any] | None = None,
    ) -> UpdateResult:
        document = self.get(document_id)
        ensure_editable(document)
        published = document.status is DocumentStatus.PUBLICADO
        self._ensure_slug_free(slug, own_id=document.document_id)

        if published:
            if template_id is not None and template_id != document.template_id:
                raise ConflictError(
                    "TEMPLATE_CHANGE_NOT_ALLOWED",
                    "Un documento publicado vive de su plantilla congelada; no puede cambiar de plantilla",
                )
            new_template_id = document.template_id
            contract = document.frozen_template["metadata_contract"]  # type: ignore[index]
        else:
            new_template_id = template_id or document.template_id
            contract = self._template_for(new_template_id, document.content_type).metadata_contract

        blocks = build_canvas(canvas_blocks, existing=document.canvas_blocks)
        values = document.metadata_values if metadata_values is None else metadata_values
        # Invariante 5: lo publicado debe cumplir el 100 % del contrato congelado.
        values = validate_values(contract, values, require_all=published)

        snapshot = document.clone()
        document.title = title.strip()
        document.slug = slug
        document.template_id = new_template_id
        document.canvas_blocks = blocks
        document.metadata_values = values
        document.updated_at = utcnow()
        if document.status is DocumentStatus.EN_REVISION:
            # Invariante 6: corregir los hallazgos regresa el documento a BORRADOR.
            document.status = DocumentStatus.BORRADOR
        self.uow.documents.save(document)
        self.uow.commit()

        if not published:
            return UpdateResult(document, recompilation_triggered=False, pending=False)
        result = await self.pipeline.notify("DOCUMENT_UPDATED", document.to_dict())
        if result.outcome is Outcome.UNAVAILABLE:
            self._restore(snapshot)
            raise NeighborUnavailableError(
                "STATIC_PIPELINE_UNAVAILABLE",
                "El pipeline de compilación no está disponible; el cambio no se guardó",
                {"detail": result.detail},
            )
        return UpdateResult(document, recompilation_triggered=True, pending=result.outcome is Outcome.PENDING)

    # -- endpoints 9 y 10 --------------------------------------------------------------------

    async def submit_review(self, document_id: str) -> tuple[Document, bool]:
        """Pasa el documento a EN_REVISION y lo envía al agente. Devuelve (documento, pendiente)."""
        document = self.get(document_id)
        if document.status is not DocumentStatus.BORRADOR:
            raise ConflictError(
                "INVALID_STATUS_FOR_REVIEW",
                "Solo un documento en BORRADOR se puede enviar a revisión",
                {"status": document.status.value},
            )
        if not has_text_content(document.canvas_blocks):
            raise RuleViolationError("NO_TEXT_CONTENT", "El lienzo no tiene texto que revisar")

        snapshot = document.clone()
        document.status = DocumentStatus.EN_REVISION
        document.latest_review = None
        document.updated_at = utcnow()
        self.uow.documents.save(document)
        self.uow.commit()

        result = await self.review_agent.request_review(document.clone())
        current = self.get(document_id)  # otra petición pudo cambiarlo mientras se esperaba al agente
        if result.outcome is Outcome.UNAVAILABLE:
            if current.status is DocumentStatus.EN_REVISION:
                self._restore(snapshot)
            raise NeighborUnavailableError(
                "REVIEW_AGENT_UNAVAILABLE",
                "El agente de revisión no está disponible; el documento sigue en BORRADOR",
                {"detail": result.detail},
            )
        if result.outcome is Outcome.DONE and current.status is DocumentStatus.EN_REVISION:
            current.latest_review = normalize_review(result.data or {})
            current.updated_at = utcnow()
            self.uow.documents.save(current)
            self.uow.commit()
            return current, False
        return current, result.outcome is Outcome.PENDING

    def receive_review(self, document_id: str, report: dict[str, Any]) -> Document:
        document = self.get(document_id)
        if document.status is not DocumentStatus.EN_REVISION:
            raise ConflictError(
                "NOT_IN_REVIEW",
                "El documento no está EN_REVISION",
                {"status": document.status.value},
            )
        document.latest_review = normalize_review(report)
        document.updated_at = utcnow()
        self.uow.documents.save(document)
        self.uow.commit()
        return document

    # -- endpoint 11 -------------------------------------------------------------------------

    async def publish(self, document_id: str, *, override_review_warnings: bool) -> tuple[Document, bool]:
        """Publica, congela la plantilla y avisa al pipeline. Devuelve (documento, pendiente)."""
        document = self.get(document_id)
        if document.status not in (DocumentStatus.BORRADOR, DocumentStatus.EN_REVISION):
            raise ConflictError(
                "INVALID_STATUS_FOR_PUBLISH",
                "Solo se publica desde BORRADOR o EN_REVISION",
                {"status": document.status.value},
            )
        template = self._template_for(document.template_id, document.content_type)
        # Invariante 6: se exige el 100 % de los campos obligatorios.
        validate_values(template.metadata_contract, document.metadata_values, require_all=True)
        findings = (document.latest_review or {}).get("findings") or []
        if document.status is DocumentStatus.EN_REVISION and findings and not override_review_warnings:
            raise ConflictError(
                "REVIEW_WARNINGS_NOT_CONFIRMED",
                "El dictamen tiene observaciones: envía override_review_warnings = true para publicar",
                {"findings": len(findings)},
            )

        snapshot = document.clone()
        now = utcnow()
        # Invariante 4: la plantilla se congela dentro del documento.
        document.frozen_template = {
            "source_template_id": template.template_id,
            "layout_structure": copy.deepcopy(template.layout_structure),
            "metadata_contract": copy.deepcopy(template.metadata_contract),
            "allow_published_edit": template.allow_published_edit,
        }
        document.status = DocumentStatus.PUBLICADO
        document.published_at = now
        document.updated_at = now
        self.uow.documents.save(document)
        self.uow.commit()

        result = await self.pipeline.notify("DOCUMENT_PUBLISHED", document.to_dict())
        if result.outcome is Outcome.UNAVAILABLE:
            self._restore(snapshot)
            raise NeighborUnavailableError(
                "STATIC_PIPELINE_UNAVAILABLE",
                "El pipeline de compilación no está disponible; el documento no se publicó",
                {"detail": result.detail},
            )
        return document, result.outcome is Outcome.PENDING

    # -- endpoints 12 y 13 -------------------------------------------------------------------

    def archive(self, document_id: str) -> Document:
        document = self.get(document_id)
        if document.status is not DocumentStatus.PUBLICADO:
            raise ConflictError(
                "INVALID_STATUS_FOR_ARCHIVE",
                "Solo se archiva un documento PUBLICADO",
                {"status": document.status.value},
            )
        document.status = DocumentStatus.ARCHIVADO
        document.updated_at = utcnow()
        self.uow.documents.save(document)
        self.uow.commit()
        return document

    def delete(self, document_id: str) -> None:
        document = self.get(document_id)
        # Invariante 3: lo publicado o archivado nunca se borra físicamente.
        if document.status in (DocumentStatus.PUBLICADO, DocumentStatus.ARCHIVADO):
            raise ConflictError(
                "DELETE_FORBIDDEN",
                "Un documento publicado o archivado no se puede borrar; solo se archiva",
                {"status": document.status.value},
            )
        self.uow.documents.delete(document_id)
        self.uow.commit()

    # -- endpoint 14 -------------------------------------------------------------------------

    async def metrics(
        self, document_id: str, *, date_from: date | None, date_to: date | None
    ) -> dict[str, Any]:
        document = self.get(document_id)
        if document.status in (DocumentStatus.BORRADOR, DocumentStatus.EN_REVISION):
            raise ConflictError(
                "NOT_PUBLISHED",
                "Solo los documentos que ya se publicaron tienen métricas",
                {"status": document.status.value},
            )
        if date_from and date_to and date_from > date_to:
            raise RuleViolationError("INVALID_RANGE", "date_from es posterior a date_to")
        result = await self.analytics.fetch_metrics(document_id, date_from, date_to)
        if result.outcome is Outcome.PENDING:
            raise NeighborTimeoutError(
                "ANALYTICS_TIMEOUT", "El servicio analítico no respondió a tiempo"
            )
        if result.outcome is Outcome.UNAVAILABLE:
            raise NeighborUnavailableError(
                "ANALYTICS_UNAVAILABLE",
                "El servicio analítico no está disponible",
                {"detail": result.detail},
            )
        return {"document_id": document_id, **_check_metrics(result.data)}
