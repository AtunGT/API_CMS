"""Traducción de errores a respuestas HTTP con una sola forma: {"error": {code, message, details}}."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from ..domain.errors import (
    ConflictError,
    DomainError,
    NeighborTimeoutError,
    NeighborUnavailableError,
    NotFoundError,
    RuleViolationError,
)
from .schemas import ErrorResponse

STATUS_BY_ERROR: list[tuple[type[DomainError], int]] = [
    (NotFoundError, 404),
    (ConflictError, 409),
    (RuleViolationError, 422),
    (NeighborTimeoutError, 504),
    (NeighborUnavailableError, 503),
]

HTTP_CODES = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    415: "UNSUPPORTED_MEDIA_TYPE",
}

DESCRIPTIONS = {
    400: "Falta la cabecera Idempotency-Key",
    401: "X-API-Key ausente o inválida",
    404: "El recurso no existe",
    409: "La operación choca con el estado actual (invariantes)",
    422: "Datos que no cumplen el contrato o una regla de negocio",
    503: "Un servicio vecino no está disponible",
    504: "El servicio analítico no respondió en 15 s",
}


class ApiError(Exception):
    """Error de la capa de Aplicación (cabeceras, autenticación)."""

    def __init__(self, status_code: int, code: str, message: str, details: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


def status_for(error: DomainError) -> int:
    for kind, status in STATUS_BY_ERROR:
        if isinstance(error, kind):
            return status
    return 400


def error_body(code: str, message: str, details: Any = None) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "details": details}}


def error_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """Respuestas de error para la documentación OpenAPI de un endpoint."""
    return {status: {"model": ErrorResponse, "description": DESCRIPTIONS[status]} for status in statuses}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def _domain(_: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(error_body(exc.code, exc.message, exc.details), status_code=status_for(exc))

    @app.exception_handler(ApiError)
    async def _api(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(error_body(exc.code, exc.message, exc.details), status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        problems = []
        for item in exc.errors():
            location = item.get("loc", ())
            problems.append(
                {
                    "location": str(location[0]) if location else "",
                    "field": ".".join(str(part) for part in location[1:]),
                    "message": item.get("msg", ""),
                    "type": item.get("type", ""),
                }
            )
        return JSONResponse(
            error_body("VALIDATION_ERROR", "La petición no cumple el contrato de la API", problems),
            status_code=422,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = HTTP_CODES.get(exc.status_code, "HTTP_ERROR")
        message = exc.detail if isinstance(exc.detail, str) else code
        return JSONResponse(error_body(code, message), status_code=exc.status_code, headers=exc.headers)
