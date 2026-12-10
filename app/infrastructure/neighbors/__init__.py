"""Servicios vecinos: elige entre el cliente HTTP real y el simulador según la configuración."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ...config import Settings
from .http import (
    ClientFactory,
    HttpAnalytics,
    HttpPreviewServer,
    HttpReviewAgent,
    HttpStaticPipeline,
    ReviewCallbackSender,
)
from .simulators import (
    SimulatedAnalytics,
    SimulatedPreviewServer,
    SimulatedReviewAgent,
    SimulatedStaticPipeline,
)


@dataclass
class Neighbors:
    review_agent: Any
    preview_server: Any
    static_pipeline: Any
    analytics: Any

    async def aclose(self) -> None:
        for neighbor in (self.review_agent, self.preview_server, self.static_pipeline, self.analytics):
            close = getattr(neighbor, "aclose", None)
            if close is not None:
                await close()


def build_neighbors(settings: Settings, client_factory: ClientFactory) -> Neighbors:
    """Una URL vacía en .env significa: usar el simulador de ese vecino."""
    if settings.review_agent_url:
        review_agent: Any = HttpReviewAgent(
            settings.review_agent_url,
            settings.review_agent_timeout,
            client_factory,
            public_base_url=settings.public_base_url,
        )
    else:
        review_agent = SimulatedReviewAgent(
            delay=settings.sim_review_delay,
            timeout=settings.review_agent_timeout,
            deliver=ReviewCallbackSender(
                public_base_url=settings.public_base_url,
                api_key=settings.api_key,
                client_factory=client_factory,
            ),
        )

    if settings.preview_server_url:
        preview_server: Any = HttpPreviewServer(
            settings.preview_server_url, settings.preview_timeout, client_factory
        )
    else:
        preview_server = SimulatedPreviewServer(
            delay=settings.sim_preview_delay, timeout=settings.preview_timeout
        )

    if settings.static_pipeline_url:
        static_pipeline: Any = HttpStaticPipeline(
            settings.static_pipeline_url, settings.static_pipeline_timeout, client_factory
        )
    else:
        static_pipeline = SimulatedStaticPipeline(
            delay=settings.sim_pipeline_delay, timeout=settings.static_pipeline_timeout
        )

    if settings.analytics_url:
        analytics: Any = HttpAnalytics(settings.analytics_url, settings.analytics_timeout, client_factory)
    else:
        analytics = SimulatedAnalytics(
            delay=settings.sim_analytics_delay, timeout=settings.analytics_timeout
        )

    return Neighbors(review_agent, preview_server, static_pipeline, analytics)
