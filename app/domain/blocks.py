"""Lienzo por bloques: validación, orden y texto revisable."""

from __future__ import annotations

import copy
from typing import Any

from .enums import BlockType
from .errors import RuleViolationError
from .ids import uuid7

# Claves de content_payload que cuentan como texto revisable.
TEXT_KEYS = ("text", "code", "items", "title", "caption")

# Campo obligatorio de content_payload según el tipo de bloque. SECTION es libre.
REQUIRED_PAYLOAD: dict[BlockType, tuple[str, type]] = {
    BlockType.HEADING: ("text", str),
    BlockType.PARAGRAPH: ("text", str),
    BlockType.QUOTE: ("text", str),
    BlockType.CODE: ("code", str),
    BlockType.LIST: ("items", list),
    BlockType.IMAGE: ("url", str),
}


def validate_block(block_type: BlockType, payload: Any, order_index: Any) -> None:
    if not isinstance(payload, dict):
        raise RuleViolationError(
            "INVALID_BLOCK_PAYLOAD",
            "content_payload debe ser un objeto JSON",
            {"order_index": order_index},
        )
    required = REQUIRED_PAYLOAD.get(block_type)
    if required is None:
        return
    key, kind = required
    value = payload.get(key)
    valid = isinstance(value, kind)
    if valid and kind is list:
        valid = all(isinstance(item, str) for item in value)
    if not valid:
        raise RuleViolationError(
            "INVALID_BLOCK_PAYLOAD",
            f"Un bloque {block_type.value} necesita '{key}' de tipo {kind.__name__} en content_payload",
            {"order_index": order_index, "block_type": block_type.value, "field": key},
        )


def build_canvas(
    raw_blocks: list[dict[str, Any]], existing: list[dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    """Valida el lienzo recibido y lo devuelve ordenado, con un block_id en cada bloque.

    Al crear (existing=None) todos los bloques son nuevos y se ignora cualquier block_id enviado.
    Al editar, un bloque con block_id conserva su id y uno sin block_id es nuevo.
    """
    known_ids = {block["block_id"] for block in existing} if existing is not None else set()
    seen: set[str] = set()
    blocks: list[dict[str, Any]] = []
    for raw in raw_blocks:
        block_id = raw.get("block_id") if existing is not None else None
        if block_id is not None:
            if block_id not in known_ids:
                raise RuleViolationError(
                    "UNKNOWN_BLOCK_ID",
                    "El block_id no pertenece a este documento",
                    {"block_id": block_id},
                )
            if block_id in seen:
                raise RuleViolationError(
                    "DUPLICATE_BLOCK_ID", "El block_id aparece dos veces", {"block_id": block_id}
                )
            seen.add(block_id)
        block_type = BlockType(raw["block_type"])
        order_index = int(raw["order_index"])
        validate_block(block_type, raw.get("content_payload"), order_index)
        blocks.append(
            {
                "block_id": block_id or uuid7(),
                "block_type": block_type.value,
                "order_index": order_index,
                "content_payload": copy.deepcopy(raw["content_payload"]),
                "style_config": copy.deepcopy(raw.get("style_config")),
            }
        )
    received = sorted(block["order_index"] for block in blocks)
    if received != list(range(1, len(blocks) + 1)):
        raise RuleViolationError(
            "INVALID_BLOCK_ORDER",
            "order_index debe formar la secuencia 1..N, sin huecos ni repetidos",
            {"received": received},
        )
    blocks.sort(key=lambda block: block["order_index"])
    return blocks


def block_text(block: dict[str, Any]) -> list[str]:
    """Textos de un bloque, en el orden de TEXT_KEYS."""
    payload = block.get("content_payload") or {}
    texts: list[str] = []
    for key in TEXT_KEYS:
        value = payload.get(key)
        if isinstance(value, str):
            texts.append(value)
        elif isinstance(value, list):
            texts.extend(item for item in value if isinstance(item, str))
    return texts


def has_text_content(blocks: list[dict[str, Any]]) -> bool:
    return any(text.strip() for block in blocks for text in block_text(block))
