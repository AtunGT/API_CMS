"""Contrato de metadatos: las reglas de la plantilla y la validación de los valores del documento."""

from __future__ import annotations

from datetime import date
from typing import Any
from urllib.parse import urlparse

from .enums import MetadataType
from .errors import RuleViolationError


def normalize_contract(rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Valida un metadata_contract y lo devuelve con forma uniforme."""
    if not rules:
        raise RuleViolationError(
            "EMPTY_METADATA_CONTRACT", "metadata_contract debe tener al menos una regla"
        )
    seen: set[str] = set()
    normalized = []
    for rule in rules:
        key = rule["field_key"]
        if key in seen:
            raise RuleViolationError(
                "DUPLICATE_FIELD_KEY",
                f"El campo '{key}' aparece dos veces en metadata_contract",
                {"field_key": key},
            )
        seen.add(key)
        normalized.append(
            {
                "field_key": key,
                "expected_type": MetadataType(rule["expected_type"]).value,
                "is_required": bool(rule["is_required"]),
            }
        )
    return normalized


def matches_type(expected: MetadataType, value: Any) -> bool:
    if expected is MetadataType.STRING:
        return isinstance(value, str)
    if expected is MetadataType.INT:
        return isinstance(value, int) and not isinstance(value, bool)
    if expected is MetadataType.FLOAT:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected is MetadataType.BOOL:
        return isinstance(value, bool)
    if expected is MetadataType.LIST:
        return isinstance(value, list)
    if expected is MetadataType.DATE:
        if not isinstance(value, str) or len(value) != 10:
            return False
        try:
            date.fromisoformat(value)
        except ValueError:
            return False
        return True
    if expected is MetadataType.URL:
        if not isinstance(value, str):
            return False
        parsed = urlparse(value)
        return parsed.scheme in ("http", "https") and bool(parsed.netloc)
    return False


def validate_values(
    contract: list[dict[str, Any]], values: dict[str, Any], *, require_all: bool
) -> dict[str, Any]:
    """Comprueba metadata_values contra el contrato.

    Siempre revisa que cada campo exista en el contrato y tenga el tipo correcto. Con
    require_all=True además exige todos los campos obligatorios (al publicar).
    """
    rules = {rule["field_key"]: rule for rule in contract}
    errors: list[dict[str, Any]] = []
    for key, value in values.items():
        rule = rules.get(key)
        if rule is None:
            errors.append({"field": key, "problem": "UNKNOWN_FIELD"})
        elif not matches_type(MetadataType(rule["expected_type"]), value):
            errors.append(
                {"field": key, "problem": "TYPE_MISMATCH", "expected_type": rule["expected_type"]}
            )
    if require_all:
        for rule in contract:
            if rule["is_required"] and rule["field_key"] not in values:
                errors.append({"field": rule["field_key"], "problem": "REQUIRED_MISSING"})
    if errors:
        raise RuleViolationError(
            "METADATA_CONTRACT_VIOLATION",
            "metadata_values no cumple el contrato de metadatos de la plantilla",
            {"errors": errors},
        )
    return dict(values)
