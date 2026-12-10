import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.factory import create_app


@pytest.fixture
def make_client(tmp_path):
    """Crea una API con su propia base de datos SQLite. Acepta cambios de configuración."""
    opened = []

    def factory(**overrides):
        database = tmp_path / f"cms-{len(opened)}.db"
        settings = Settings(
            database_url=f"sqlite:///{database.as_posix()}",
            public_base_url="http://testserver",
            **overrides,
        )
        app = create_app(settings)
        # El agente simulado entrega su dictamen por HTTP: aquí llega a la misma API, sin red.
        app.state.client_factory = lambda: httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        )
        client = TestClient(app)
        client.__enter__()
        opened.append(client)
        return client

    yield factory
    for client in opened:
        client.__exit__(None, None, None)


@pytest.fixture
def client(make_client):
    return make_client()
