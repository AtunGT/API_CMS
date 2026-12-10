"""Clientes HTTP de los servicios vecinos reales, con umbral de tiempo.

Contrato que la API impone a cada vecino (cláusula de precondición externa):

- Agente de revisión:   POST {REVIEW_AGENT_URL}/review-jobs     -> 200 con el dictamen, o 202 y luego el callback
- Previsualización:     POST {PREVIEW_SERVER_URL}/render         -> 200 con la vista renderizada
- Pipeline estático:    POST {STATIC_PIPELINE_URL}/builds        -> 2xx al recibir el aviso
- Servicio analítico:   GET  {ANALYTICS_URL}/metrics/{document_id} -> 200 con las métricas
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import date
from typing import Any

import httpx

from ...domain.models import Document
from ...domain.ports import NeighborResult, Outcome

log = logging.getLogger("cms.neighbors")

ClientFactory = Callable[[], httpx.AsyncClient]

# Un tiempo agotado al leer significa que el vecino recibió la petición y sigue trabajando.
# No poder conectar (ConnectTimeout o ConnectError) significa que no está disponible.
_SLOW = (httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout)


class _HttpNeighbor:
    def __init__(self, base_url: str, timeout: float, client_factory: ClientFactory) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._client_factory = client_factory

    async def _call(self, method: str, path: str, **kwargs: Any) -> NeighborResult | httpx.Response:
        try:
            async with self._client_factory() as client:
                request = client.request(method, self.base_url + path, timeout=self.timeout, **kwargs)
                return await asyncio.wait_for(request, self.timeout)
        except (TimeoutError, *_SLOW):
            return NeighborResult(Outcome.PENDING, detail=f"{self.base_url} excedió {self.timeout} s")
        except httpx.HTTPError as exc:
            log.warning("Vecino %s no disponible: %s", self.base_url, exc)
            return NeighborResult(Outcome.UNAVAILABLE, detail=str(exc) or exc.__class__.__name__)

    @staticmethod
    def _json(response: httpx.Response) -> NeighborResult:
        try:
            data = response.json()
        except ValueError:
            return NeighborResult(Outcome.UNAVAILABLE, detail="La respuesta no es JSON")
        if not isinstance(data, dict):
            return NeighborResult(Outcome.UNAVAILABLE, detail="La respuesta no es un objeto JSON")
        return NeighborResult(Outcome.DONE, data)

    @staticmethod
    def _error(response: httpx.Response) -> NeighborResult:
        return NeighborResult(Outcome.UNAVAILABLE, detail=f"El vecino respondió HTTP {response.status_code}")


class HttpReviewAgent(_HttpNeighbor):
    def __init__(
        self,
        base_url: str,
        timeout: float,
        client_factory: ClientFactory,
        *,
        public_base_url: str,
    ) -> None:
        super().__init__(base_url, timeout, client_factory)
        self.public_base_url = public_base_url.rstrip("/")

    async def request_review(self, document: Document) -> NeighborResult:
        body = {
            "document_id": document.document_id,
            "callback_url": f"{self.public_base_url}/api/v1/documents/{document.document_id}/review-report",
            "title": document.title,
            "content_type": document.content_type.value,
            "canvas_blocks": document.canvas_blocks,
            "metadata_values": document.metadata_values,
        }
        response = await self._call("POST", "/review-jobs", json=body)
        if isinstance(response, NeighborResult):
            return response
        if response.status_code == 202:
            return NeighborResult(Outcome.PENDING, detail="El dictamen llegará por el callback")
        if response.status_code in (200, 201):
            return self._json(response)
        return self._error(response)


class HttpPreviewServer(_HttpNeighbor):
    async def render(self, request: dict[str, Any]) -> NeighborResult:
        response = await self._call("POST", "/render", json=request)
        if isinstance(response, NeighborResult):
            return response
        if response.status_code == 200:
            return self._json(response)
        return self._error(response)


class HttpStaticPipeline(_HttpNeighbor):
    async def notify(self, event: str, document: dict[str, Any]) -> NeighborResult:
        response = await self._call("POST", "/builds", json={"event": event, "document": document})
        if isinstance(response, NeighborResult):
            return response
        if 200 <= response.status_code < 300:
            try:
                receipt = response.json() if response.content else {}
            except ValueError:
                receipt = {}
            return NeighborResult(Outcome.DONE, receipt if isinstance(receipt, dict) else {})
        return self._error(response)


class HttpAnalytics(_HttpNeighbor):
    async def fetch_metrics(
        self, document_id: str, date_from: date | None, date_to: date | None
    ) -> NeighborResult:
        params = {
            key: value.isoformat()
            for key, value in (("date_from", date_from), ("date_to", date_to))
            if value is not None
        }
        response = await self._call("GET", f"/metrics/{document_id}", params=params)
        if isinstance(response, NeighborResult):
            return response
        if response.status_code == 200:
            return self._json(response)
        return self._error(response)


class ReviewCallbackSender:
    """Entrega el dictamen del agente simulado al endpoint 10, como lo haría el agente real."""

    def __init__(self, *, public_base_url: str, api_key: str, client_factory: ClientFactory) -> None:
        self.public_base_url = public_base_url.rstrip("/")
        self.api_key = api_key
        self._client_factory = client_factory

    async def __call__(self, document_id: str, report: dict[str, Any]) -> None:
        url = f"{self.public_base_url}/api/v1/documents/{document_id}/review-report"
        headers = {"Idempotency-Key": report["report_id"]}
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        try:
            async with self._client_factory() as client:
                response = await client.post(url, json=report, headers=headers, timeout=10)
        except httpx.HTTPError as exc:
            log.warning("No se pudo entregar el dictamen de %s: %s", document_id, exc)
            return
        if response.status_code >= 400:
            log.warning("El callback del dictamen de %s respondió %s", document_id, response.status_code)
