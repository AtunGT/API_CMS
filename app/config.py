"""Configuración de la API, leída de variables de entorno o del archivo .env."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv


def _text(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _seconds(name: str, default: float) -> float:
    raw = _text(name)
    return float(raw) if raw else default


@dataclass(frozen=True)
class Settings:
    """Valores de configuración. Cada campo es una variable de entorno con el mismo nombre en mayúsculas."""

    database_url: str = "sqlite:///./cms.db"
    api_key: str = ""
    public_base_url: str = "http://localhost:8000"
    cors_origins: tuple[str, ...] = ()

    # URL de cada servicio vecino. Vacía = se usa el simulador incluido en la API.
    review_agent_url: str = ""
    preview_server_url: str = ""
    static_pipeline_url: str = ""
    analytics_url: str = ""

    # Umbrales en segundos. Si un vecino los excede, la API responde 202 (o 504 en métricas).
    review_agent_timeout: float = 8.0
    static_pipeline_timeout: float = 8.0
    preview_timeout: float = 5.0
    analytics_timeout: float = 15.0
    heartbeat_seconds: float = 30.0

    # Retraso artificial de los simuladores, para demostrar las respuestas 202 y 504.
    sim_review_delay: float = 0.0
    sim_pipeline_delay: float = 0.0
    sim_preview_delay: float = 0.0
    sim_analytics_delay: float = 0.0

    @classmethod
    def from_env(cls) -> Settings:
        load_dotenv()
        origins = tuple(item.strip() for item in _text("CORS_ORIGINS").split(",") if item.strip())
        return cls(
            database_url=_text("DATABASE_URL", cls.database_url),
            api_key=_text("API_KEY"),
            public_base_url=_text("PUBLIC_BASE_URL", cls.public_base_url).rstrip("/"),
            cors_origins=origins,
            review_agent_url=_text("REVIEW_AGENT_URL").rstrip("/"),
            preview_server_url=_text("PREVIEW_SERVER_URL").rstrip("/"),
            static_pipeline_url=_text("STATIC_PIPELINE_URL").rstrip("/"),
            analytics_url=_text("ANALYTICS_URL").rstrip("/"),
            review_agent_timeout=_seconds("REVIEW_AGENT_TIMEOUT", cls.review_agent_timeout),
            static_pipeline_timeout=_seconds("STATIC_PIPELINE_TIMEOUT", cls.static_pipeline_timeout),
            preview_timeout=_seconds("PREVIEW_TIMEOUT", cls.preview_timeout),
            analytics_timeout=_seconds("ANALYTICS_TIMEOUT", cls.analytics_timeout),
            heartbeat_seconds=_seconds("HEARTBEAT_SECONDS", cls.heartbeat_seconds),
            sim_review_delay=_seconds("SIM_REVIEW_DELAY", 0.0),
            sim_pipeline_delay=_seconds("SIM_PIPELINE_DELAY", 0.0),
            sim_preview_delay=_seconds("SIM_PREVIEW_DELAY", 0.0),
            sim_analytics_delay=_seconds("SIM_ANALYTICS_DELAY", 0.0),
        )
