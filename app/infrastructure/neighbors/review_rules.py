"""Reglas del agente de revisión simulado: errores tipográficos y estructurales simples."""

from __future__ import annotations

import re
from typing import Any

from ...domain.blocks import block_text

_REPEATED_WORD = re.compile(r"\b(\w+)\s+\1\b", re.IGNORECASE)
_END_MARKS = ".!?:…"


def review_findings(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []

    def add(block: dict[str, Any] | None, line: int | None, category: str, issue: str) -> None:
        findings.append(
            {
                "block_id": block["block_id"] if block else None,
                "line": line,
                "category": category,
                "issue": issue,
            }
        )

    if not any(block["block_type"] == "HEADING" for block in blocks):
        add(None, None, "ESTRUCTURA", "El documento no tiene ningún encabezado")

    for block in blocks:
        kind = block["block_type"]
        payload = block.get("content_payload") or {}
        if kind == "CODE":
            if not str(payload.get("language") or "").strip():
                add(block, None, "ESTRUCTURA", "Bloque de código sin lenguaje")
            continue
        if kind == "IMAGE":
            if not str(payload.get("alt") or "").strip():
                add(block, None, "ACCESIBILIDAD", "Imagen sin texto alternativo")
            continue

        lines: list[str] = []
        for text in block_text(block):
            lines.extend(text.split("\n"))
        for number, line in enumerate(lines, start=1):
            if "  " in line:
                add(block, number, "TIPOGRAFIA", "Espacios dobles")
            repeated = _REPEATED_WORD.search(line)
            if repeated:
                add(block, number, "ORTOGRAFIA", f"Palabra repetida: '{repeated.group(1)}'")

        text = str(payload.get("text") or "").strip()
        if kind == "PARAGRAPH" and text:
            if text[0].isalpha() and text[0].islower():
                add(block, 1, "ESTILO", "El párrafo empieza con minúscula")
            if text[-1] not in _END_MARKS:
                add(block, len(lines), "ESTILO", "El párrafo no termina con signo de puntuación")
        if kind == "HEADING" and text.endswith("."):
            add(block, 1, "ESTILO", "El encabezado termina en punto")
    return findings
