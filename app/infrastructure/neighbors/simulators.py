"""Simuladores de los cuatro servicios vecinos.

Los vecinos reales todavía no existen. Cada simulador cumple el mismo puerto que su cliente HTTP,
así que cambiar a un servicio real es solo poner su URL en el archivo .env.
Los retrasos SIM_*_DELAY permiten demostrar las respuestas 202 y 504.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import logging
from collections.abc import Awaitable, Callable
from datetime import date
from typing import Any

from ...domain.clock import iso, utcnow
from ...domain.ids import uuid7
from ...domain.models import Document
from ...domain.ports import NeighborResult, Outcome
from .review_rules import review_findings

log = logging.getLogger("cms.neighbors")

DeliverReport = Callable[[str, dict[str, Any]], Awaitable[None]]


class _BackgroundTasks:
    """Guarda las tareas que siguen corriendo después de que la API ya respondió 202."""

    def __init__(self) -> None:
        self._tasks: set[asyncio.Task[Any]] = set()

    def _spawn(self, coroutine: Awaitable[Any]) -> asyncio.Task[Any]:
        task = asyncio.ensure_future(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._finished)
        return task

    def _finished(self, task: asyncio.Task[Any]) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.warning("Una tarea en segundo plano falló: %s", task.exception())

    async def aclose(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)


class SimulatedReviewAgent(_BackgroundTasks):
    """Revisa el texto con reglas simples. Si tarda más que el umbral, entrega el dictamen por el callback."""

    def __init__(self, *, delay: float, timeout: float, deliver: DeliverReport) -> None:
        super().__init__()
        self.delay = delay
        self.timeout = timeout
        self._deliver = deliver

    async def request_review(self, document: Document) -> NeighborResult:
        job = {"by_callback": False}
        task = self._spawn(self._review(document.clone(), job))
        try:
            report = await asyncio.wait_for(asyncio.shield(task), self.timeout)
            return NeighborResult(Outcome.DONE, report)
        except TimeoutError:
            if task.done() and not task.cancelled() and task.exception() is None:
                return NeighborResult(Outcome.DONE, task.result())
            job["by_callback"] = True
            return NeighborResult(Outcome.PENDING, detail="El dictamen llegará por el callback")

    async def _review(self, document: Document, job: dict[str, bool]) -> dict[str, Any]:
        if self.delay:
            await asyncio.sleep(self.delay)
        report = {
            "report_id": uuid7(),
            "findings": review_findings(document.canvas_blocks),
            "audited_at": iso(utcnow()),
        }
        if job["by_callback"]:
            await self._deliver(document.document_id, report)
        return report


def render_html(request: dict[str, Any]) -> str:
    """HTML mínimo del lienzo: suficiente para la mitad derecha de la vista dividida."""
    parts = [f"<h1>{html.escape(str(request.get('title', '')))}</h1>"]
    for block in request.get("canvas_blocks", []):
        payload = block.get("content_payload") or {}
        kind = block.get("block_type")
        text = html.escape(str(payload.get("text", "")))
        if kind == "HEADING":
            level = payload.get("level") if payload.get("level") in (2, 3, 4, 5, 6) else 2
            parts.append(f"<h{level}>{text}</h{level}>")
        elif kind == "PARAGRAPH":
            parts.append(f"<p>{text}</p>")
        elif kind == "QUOTE":
            parts.append(f"<blockquote>{text}</blockquote>")
        elif kind == "CODE":
            language = html.escape(str(payload.get("language", "")))
            code = html.escape(str(payload.get("code", "")))
            parts.append(f'<pre><code class="language-{language}">{code}</code></pre>')
        elif kind == "LIST":
            items = "".join(f"<li>{html.escape(str(item))}</li>" for item in payload.get("items", []))
            parts.append(f"<ul>{items}</ul>")
        elif kind == "IMAGE":
            src = html.escape(str(payload.get("url", "")), quote=True)
            alt = html.escape(str(payload.get("alt", "")), quote=True)
            parts.append(f'<img src="{src}" alt="{alt}">')
        else:
            parts.append(f"<section>{html.escape(str(payload.get('title', '')))}</section>")
    content_type = html.escape(str(request.get("content_type", "")), quote=True)
    return f'<article data-content-type="{content_type}">{"".join(parts)}</article>'


class SimulatedPreviewServer:
    def __init__(self, *, delay: float, timeout: float) -> None:
        self.delay = delay
        self.timeout = timeout

    async def render(self, request: dict[str, Any]) -> NeighborResult:
        try:
            markup = await asyncio.wait_for(self._render(request), self.timeout)
        except TimeoutError:
            return NeighborResult(Outcome.PENDING)
        return NeighborResult(
            Outcome.DONE, {"html": markup, "block_count": len(request.get("canvas_blocks", []))}
        )

    async def _render(self, request: dict[str, Any]) -> str:
        if self.delay:
            await asyncio.sleep(self.delay)
        return render_html(request)


class SimulatedStaticPipeline(_BackgroundTasks):
    """Registra cada compilación en memoria (builds) en lugar de generar el sitio."""

    def __init__(self, *, delay: float, timeout: float) -> None:
        super().__init__()
        self.delay = delay
        self.timeout = timeout
        self.builds: list[dict[str, Any]] = []

    async def notify(self, event: str, document: dict[str, Any]) -> NeighborResult:
        task = self._spawn(self._build(event, document))
        try:
            receipt = await asyncio.wait_for(asyncio.shield(task), self.timeout)
        except TimeoutError:
            return NeighborResult(Outcome.PENDING, detail="La compilación sigue en segundo plano")
        return NeighborResult(Outcome.DONE, receipt)

    async def _build(self, event: str, document: dict[str, Any]) -> dict[str, Any]:
        if self.delay:
            await asyncio.sleep(self.delay)
        build = {
            "build_id": uuid7(),
            "event": event,
            "document_id": document["document_id"],
            "slug": document["slug"],
            "frozen_template": document.get("frozen_template"),
            "received_at": iso(utcnow()),
        }
        self.builds.append(build)
        return {"build_id": build["build_id"], "status": "QUEUED"}


class SimulatedAnalytics:
    """Devuelve métricas fijas por documento y rango, calculadas a partir de un hash."""

    STAGES = ("LANZAMIENTO", "CRECIMIENTO", "MADUREZ", "DECLIVE")

    def __init__(self, *, delay: float, timeout: float) -> None:
        self.delay = delay
        self.timeout = timeout

    async def fetch_metrics(
        self, document_id: str, date_from: date | None, date_to: date | None
    ) -> NeighborResult:
        try:
            data = await asyncio.wait_for(self._compute(document_id, date_from, date_to), self.timeout)
        except TimeoutError:
            return NeighborResult(Outcome.PENDING)
        return NeighborResult(Outcome.DONE, data)

    async def _compute(
        self, document_id: str, date_from: date | None, date_to: date | None
    ) -> dict[str, Any]:
        if self.delay:
            await asyncio.sleep(self.delay)
        seed = f"{document_id}|{date_from}|{date_to}".encode()
        number = int.from_bytes(hashlib.sha256(seed).digest()[:8], "big")
        views = 1_000 + number % 20_000
        return {
            "metric_reference_id": uuid7(),
            "views_total": views,
            "unique_visitors": views * (55 + number % 30) // 100,
            "avg_dwell_time_sec": 30 + number % 370,
            "bounce_rate_bp": 2_000 + number % 5_000,
            "conversion_rate_bp": 100 + number % 800,
            "ad_impressions": views * 2,
            "post_lifecycle_stage": self.STAGES[number % len(self.STAGES)],
        }
