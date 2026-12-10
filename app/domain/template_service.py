"""Casos de uso de plantillas (endpoints 1 a 4)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .clock import utcnow
from .enums import ContentType, DocumentStatus
from .errors import ConflictError, NotFoundError, RuleViolationError
from .ids import is_uuid, uuid7
from .metadata import normalize_contract
from .models import Template
from .ports import UnitOfWork


@dataclass
class DeletionResult:
    deleted_template_id: str
    reassigned_drafts_count: int
    active_fallback_template_id: str


class TemplateService:
    def __init__(self, uow: UnitOfWork) -> None:
        self.uow = uow

    def _get(self, template_id: str) -> Template:
        template = self.uow.templates.get(template_id)
        if template is None:
            raise NotFoundError("TEMPLATE_NOT_FOUND", "La plantilla no existe", {"template_id": template_id})
        return template

    def _ensure_name_free(self, name: str, own_id: str | None = None) -> None:
        other = self.uow.templates.get_by_name(name)
        if other is not None and other.template_id != own_id:
            raise ConflictError(
                "TEMPLATE_NAME_TAKEN", f"Ya existe una plantilla llamada '{name}'", {"name": name}
            )

    def create(
        self,
        *,
        name: str,
        target_type: str,
        is_default: bool,
        allow_published_edit: bool,
        metadata_contract: list[dict[str, Any]],
        layout_structure: dict[str, Any],
    ) -> Template:
        name = name.strip()
        self._ensure_name_free(name)
        contract = normalize_contract(metadata_contract)
        # Invariante 2: la primera plantilla del sistema siempre es la plantilla por defecto.
        first = self.uow.templates.count() == 0
        template = Template(
            template_id=uuid7(),
            name=name,
            target_type=ContentType(target_type),
            is_default=is_default or first,
            allow_published_edit=allow_published_edit,
            metadata_contract=contract,
            layout_structure=dict(layout_structure),
            created_at=utcnow(),
        )
        if template.is_default:
            self.uow.templates.clear_default(except_id=template.template_id)
        self.uow.templates.add(template)
        self.uow.commit()
        return template

    def list(
        self, *, target_type: ContentType | None, cursor: str | None, limit: int
    ) -> tuple[list[Template], str | None]:
        if cursor is not None and not is_uuid(cursor):
            raise RuleViolationError("INVALID_CURSOR", "El cursor no es un identificador válido")
        page = self.uow.templates.list_page(target_type, cursor, limit + 1)
        if len(page) > limit:
            page = page[:limit]
            return page, page[-1].template_id
        return page, None

    def update(
        self,
        template_id: str,
        *,
        name: str,
        is_default: bool,
        metadata_contract: list[dict[str, Any]],
        layout_structure: dict[str, Any],
        target_type: str | None = None,
        allow_published_edit: bool | None = None,
    ) -> Template:
        template = self._get(template_id)
        if target_type is not None and ContentType(target_type) != template.target_type:
            raise ConflictError(
                "IMMUTABLE_FIELD", "target_type es inmutable", {"field": "target_type"}
            )
        if allow_published_edit is not None and allow_published_edit != template.allow_published_edit:
            raise ConflictError(
                "IMMUTABLE_FIELD",
                "allow_published_edit es inmutable",
                {"field": "allow_published_edit"},
            )
        name = name.strip()
        self._ensure_name_free(name, own_id=template.template_id)
        if template.is_default and not is_default:
            raise RuleViolationError(
                "DEFAULT_TEMPLATE_REQUIRED",
                "Debe existir una plantilla por defecto: marca otra con is_default = true",
            )
        template.name = name
        template.metadata_contract = normalize_contract(metadata_contract)
        template.layout_structure = dict(layout_structure)
        if is_default and not template.is_default:
            template.is_default = True
            self.uow.templates.clear_default(except_id=template.template_id)
        self.uow.templates.save(template)
        self.uow.commit()
        return template

    def delete(self, template_id: str, fallback_template_id: str | None = None) -> DeletionResult:
        template = self._get(template_id)
        # Invariante 1: siempre existe al menos una plantilla.
        if self.uow.templates.count() <= 1:
            raise ConflictError("LAST_TEMPLATE", "No se puede eliminar la última plantilla del sistema")

        drafts = self.uow.documents.list_by_template(
            template_id, [DocumentStatus.BORRADOR, DocumentStatus.EN_REVISION]
        )
        if fallback_template_id:
            fallback = self.uow.templates.get(fallback_template_id)
            if fallback is None or fallback.template_id == template_id:
                raise RuleViolationError(
                    "FALLBACK_NOT_FOUND",
                    "La plantilla de respaldo no existe",
                    {"fallback_template_id": fallback_template_id},
                )
            if fallback.target_type != template.target_type:
                raise RuleViolationError(
                    "FALLBACK_TYPE_MISMATCH",
                    "La plantilla de respaldo debe tener el mismo target_type",
                    {"expected": template.target_type.value, "received": fallback.target_type.value},
                )
        else:
            fallback = self.uow.templates.most_recent(
                exclude_id=template_id, target_type=template.target_type
            )
            if fallback is None:
                if drafts:
                    raise ConflictError(
                        "NO_COMPATIBLE_FALLBACK",
                        "Hay borradores con esta plantilla y no existe otra del mismo tipo",
                        {"target_type": template.target_type.value, "drafts": len(drafts)},
                    )
                fallback = self.uow.templates.most_recent(exclude_id=template_id)
        assert fallback is not None  # count() > 1 garantiza que existe otra plantilla

        now = utcnow()
        for draft in drafts:
            draft.template_id = fallback.template_id
            draft.updated_at = now
            self.uow.documents.save(draft)
        if template.is_default:
            # Invariante 2: la bandera pasa a la plantilla de respaldo.
            fallback.is_default = True
            self.uow.templates.save(fallback)
        self.uow.templates.delete(template_id)
        self.uow.commit()
        return DeletionResult(template_id, len(drafts), fallback.template_id)
