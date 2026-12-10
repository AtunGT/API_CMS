"""Vista dividida en tiempo real (endpoint 8).

La sesión trabaja sobre una copia en memoria del documento: aplica los cambios que envía la consola
y pide al servidor de previsualización la vista renderizada. Nada se guarda; guardar es tarea del
endpoint 7.
"""

from __future__ import annotations

import copy
from typing import Any

from .blocks import validate_block
from .document_service import ensure_editable
from .enums import BlockType, DocumentStatus
from .errors import (
    NeighborTimeoutError,
    NeighborUnavailableError,
    NotFoundError,
    RuleViolationError,
)
from .ids import uuid7
from .metadata import validate_values
from .models import Document
from .ports import Outcome, PreviewServer, UnitOfWork

BLOCK_FIELDS = ("block_type", "order_index", "content_payload", "style_config")


class PreviewSession:
    def __init__(
        self, document: Document, layout_structure: dict[str, Any], contract: list[dict[str, Any]]
    ) -> None:
        self.session_id = uuid7()
        self.document_id = document.document_id
        self.status = document.status.value
        self.title = document.title
        self.content_type = document.content_type.value
        self.layout_structure = copy.deepcopy(layout_structure)
        self.contract = copy.deepcopy(contract)
        self.blocks = copy.deepcopy(document.canvas_blocks)
        self.metadata_values = dict(document.metadata_values)

    def apply_delta(self, delta_blocks: Any, delta_metadata: Any) -> None:
        """Aplica un cambio a la copia de trabajo. Si algo es inválido no cambia nada.

        Un bloque con block_id existente se actualiza con los campos enviados, uno sin block_id se
        agrega y uno con "deleted": true se elimina. En los metadatos, un valor null borra el campo.
        """
        if not isinstance(delta_blocks, list) or not isinstance(delta_metadata, dict):
            raise RuleViolationError(
                "INVALID_DELTA",
                "delta_canvas_blocks debe ser una lista y delta_metadata_values un objeto",
            )
        blocks = {block["block_id"]: copy.deepcopy(block) for block in self.blocks}
        order = [block["block_id"] for block in self.blocks]
        for position, item in enumerate(delta_blocks, start=1):
            if not isinstance(item, dict):
                raise RuleViolationError("INVALID_DELTA", "Cada cambio debe ser un objeto", {"position": position})
            block_id = item.get("block_id")
            if block_id is not None and block_id not in blocks:
                raise RuleViolationError(
                    "UNKNOWN_BLOCK_ID", "El block_id no existe en la copia de trabajo", {"block_id": block_id}
                )
            if item.get("deleted") is True:
                if block_id is None:
                    raise RuleViolationError(
                        "INVALID_DELTA", "Para eliminar un bloque hace falta su block_id", {"position": position}
                    )
                del blocks[block_id]
                order.remove(block_id)
                continue
            if block_id is None:
                block: dict[str, Any] = {"block_id": uuid7(), "style_config": None}
                order.append(block["block_id"])
                block["order_index"] = len(order)
            else:
                block = blocks[block_id]
            for name in BLOCK_FIELDS:
                if name in item:
                    block[name] = copy.deepcopy(item[name])
            try:
                block_type = BlockType(block.get("block_type"))
            except ValueError as exc:
                raise RuleViolationError(
                    "INVALID_DELTA", "block_type no es válido", {"position": position}
                ) from exc
            order_index = block.get("order_index")
            if not isinstance(order_index, int) or isinstance(order_index, bool) or order_index < 1:
                raise RuleViolationError(
                    "INVALID_DELTA", "order_index debe ser un entero positivo", {"position": position}
                )
            validate_block(block_type, block.get("content_payload"), order_index)
            blocks[block["block_id"]] = block

        values = dict(self.metadata_values)
        for key, value in delta_metadata.items():
            if value is None:
                values.pop(key, None)
            else:
                values[key] = value
        validate_values(self.contract, values, require_all=False)

        sequence = [blocks[block_id] for block_id in order]
        sequence.sort(key=lambda block: block["order_index"])
        self.blocks = sequence
        self.metadata_values = values

    def render_request(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "document_id": self.document_id,
            "title": self.title,
            "content_type": self.content_type,
            "layout_structure": copy.deepcopy(self.layout_structure),
            "canvas_blocks": copy.deepcopy(self.blocks),
            "metadata_values": dict(self.metadata_values),
        }


def _load(uow: UnitOfWork, document_id: str) -> Document:
    document = uow.documents.get(document_id)
    if document is None:
        raise NotFoundError("DOCUMENT_NOT_FOUND", "El documento no existe", {"document_id": document_id})
    return document


def open_session(uow: UnitOfWork, document_id: str) -> PreviewSession:
    document = _load(uow, document_id)
    ensure_editable(document)
    if document.status is DocumentStatus.PUBLICADO and document.frozen_template:
        layout = document.frozen_template.get("layout_structure", {})
        contract = document.frozen_template.get("metadata_contract", [])
    else:
        template = uow.templates.get(document.template_id)
        layout = template.layout_structure if template else {}
        contract = template.metadata_contract if template else []
    return PreviewSession(document, layout, contract)


def check_still_editable(uow: UnitOfWork, document_id: str) -> None:
    """El documento pudo archivarse o publicarse mientras la sesión estaba abierta."""
    ensure_editable(_load(uow, document_id))


async def render(preview_server: PreviewServer, session: PreviewSession) -> dict[str, Any]:
    result = await preview_server.render(session.render_request())
    if result.outcome is Outcome.PENDING:
        raise NeighborTimeoutError("PREVIEW_TIMEOUT", "El servidor de previsualización no respondió a tiempo")
    if result.outcome is Outcome.UNAVAILABLE:
        raise NeighborUnavailableError(
            "PREVIEW_UNAVAILABLE",
            "El servidor de previsualización no está disponible",
            {"detail": result.detail},
        )
    return result.data or {}
