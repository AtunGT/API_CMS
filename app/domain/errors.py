"""Errores de negocio. La capa de Aplicación los traduce a códigos HTTP."""

from __future__ import annotations

from typing import Any


class DomainError(Exception):
    """Error de negocio con un código estable que el consumidor puede leer."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


class NotFoundError(DomainError):
    """El recurso no existe."""


class ConflictError(DomainError):
    """La operación choca con el estado actual del recurso (invariantes)."""


class RuleViolationError(DomainError):
    """Los datos tienen forma válida pero rompen una regla de negocio."""


class NeighborTimeoutError(DomainError):
    """Un servicio vecino no respondió dentro de su umbral de tiempo."""


class NeighborUnavailableError(DomainError):
    """Un servicio vecino no está disponible o respondió fuera de contrato."""
