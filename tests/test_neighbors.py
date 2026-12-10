"""Servicios vecinos: umbrales (202 y 504), caídas (503) y clientes HTTP reales con transporte simulado."""

import json

import httpx

from tests.helpers import (
    API,
    create_document,
    create_template,
    error_code,
    get_document,
    idem,
    publish,
    submit_review,
    wait_until,
)


def new_draft(client):
    template = create_template(client)
    return create_document(client, template["template_id"])["document_id"]


def use_transport(client, handler):
    """Hace que los clientes HTTP de los vecinos hablen con handler en lugar de la red."""
    client.app.state.client_factory = lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_slow_review_agent_answers_202_and_delivers_by_callback(make_client):
    # Con API_KEY activa, el callback también debe autenticarse.
    client = make_client(sim_review_delay=0.4, review_agent_timeout=0.1, api_key="k")
    client.headers["X-API-Key"] = "k"
    document_id = new_draft(client)

    response = submit_review(client, document_id)
    assert response.status_code == 202
    assert response.json()["status"] == "EN_REVISION"
    assert response.json()["latest_review"] is None

    document = wait_until(lambda: (doc := get_document(client, document_id))["latest_review"] and doc)
    assert document["latest_review"]["findings"] == []
    assert document["status"] == "EN_REVISION"


def test_review_agent_down_returns_503_and_keeps_the_draft(make_client):
    client = make_client(review_agent_url="http://agente.local")
    document_id = new_draft(client)

    def handler(request):
        raise httpx.ConnectError("conexión rechazada", request=request)

    use_transport(client, handler)
    response = submit_review(client, document_id)
    assert response.status_code == 503
    assert error_code(response) == "REVIEW_AGENT_UNAVAILABLE"
    assert get_document(client, document_id)["status"] == "BORRADOR"


def test_http_review_agent_receives_the_callback_url(make_client):
    client = make_client(review_agent_url="http://agente.local")
    document_id = new_draft(client)
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(202)

    use_transport(client, handler)
    response = submit_review(client, document_id)
    assert response.status_code == 202
    assert seen["url"] == "http://agente.local/review-jobs"
    assert seen["body"]["callback_url"] == f"http://testserver{API}/documents/{document_id}/review-report"

    report = {
        "report_id": "0193a3b4-c5d6-7e8f-9a0b-1c2d3e4f5a6b",
        "findings": [{"block_id": None, "line": 2, "category": "ESTILO", "issue": "Frase larga"}],
        "audited_at": "2026-12-10T10:00:00Z",
    }
    callback = client.post(
        f"{API}/documents/{document_id}/review-report", json=report, headers=idem(report["report_id"])
    )
    assert callback.status_code == 200
    assert callback.json()["report_id"] == report["report_id"]
    review = get_document(client, document_id)["latest_review"]
    assert review["findings"][0]["issue"] == "Frase larga"
    assert review["audited_at"] == "2026-12-10T10:00:00Z"


def test_slow_pipeline_answers_202_on_publish(make_client):
    client = make_client(sim_pipeline_delay=0.4, static_pipeline_timeout=0.1)
    document_id = new_draft(client)
    response = publish(client, document_id)
    assert response.status_code == 202
    assert response.json()["status"] == "PUBLICADO"
    assert wait_until(lambda: client.app.state.neighbors.static_pipeline.builds)


def test_pipeline_down_undoes_the_publication_and_allows_a_retry(make_client):
    client = make_client(static_pipeline_url="http://pipeline.local")
    document_id = new_draft(client)
    use_transport(client, lambda request: httpx.Response(500))
    headers = idem("publicar-1")

    failed = client.post(f"{API}/documents/{document_id}/publish", json={}, headers=headers)
    assert failed.status_code == 503
    assert error_code(failed) == "STATIC_PIPELINE_UNAVAILABLE"
    document = get_document(client, document_id)
    assert document["status"] == "BORRADOR"
    assert document["frozen_template"] is None

    use_transport(client, lambda request: httpx.Response(202, json={"build_id": "b-1"}))
    retry = client.post(f"{API}/documents/{document_id}/publish", json={}, headers=headers)
    assert retry.status_code == 200  # el 503 no se guardó: la misma clave vuelve a intentarlo
    assert "Idempotent-Replayed" not in retry.headers


def test_slow_analytics_returns_504(make_client):
    client = make_client(sim_analytics_delay=0.4, analytics_timeout=0.1)
    document_id = new_draft(client)
    publish(client, document_id)
    response = client.get(f"{API}/documents/{document_id}/metrics")
    assert response.status_code == 504
    assert error_code(response) == "ANALYTICS_TIMEOUT"


def test_analytics_answer_out_of_contract_returns_503(make_client):
    client = make_client(analytics_url="http://analitica.local")
    document_id = new_draft(client)
    publish(client, document_id)
    use_transport(client, lambda request: httpx.Response(200, json={"views_total": -3}))
    response = client.get(f"{API}/documents/{document_id}/metrics")
    assert response.status_code == 503
    assert error_code(response) == "ANALYTICS_INVALID_RESPONSE"


def test_http_analytics_is_a_pass_through(make_client):
    client = make_client(analytics_url="http://analitica.local")
    document_id = new_draft(client)
    publish(client, document_id)
    calls = []
    metrics = {
        "metric_reference_id": "m-1",
        "views_total": 15420,
        "unique_visitors": 12100,
        "avg_dwell_time_sec": 245,
        "bounce_rate_bp": 3450,
        "conversion_rate_bp": 420,
        "ad_impressions": 45000,
        "post_lifecycle_stage": "CRECIMIENTO",
    }

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(200, json=metrics)

    use_transport(client, handler)
    for _ in range(2):
        response = client.get(f"{API}/documents/{document_id}/metrics", params={"date_to": "2026-12-10"})
        assert response.json() == {"document_id": document_id, **metrics}
    assert calls == [f"http://analitica.local/metrics/{document_id}?date_to=2026-12-10"] * 2
