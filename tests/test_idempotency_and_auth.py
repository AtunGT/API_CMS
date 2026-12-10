"""Idempotency-Key, X-API-Key y CORS."""

from tests.helpers import (
    API,
    create_document,
    create_template,
    error_code,
    idem,
    submit_review,
    template_payload,
)


def test_write_without_idempotency_key_returns_400(client):
    response = client.post(f"{API}/templates", json=template_payload())
    assert response.status_code == 400
    assert error_code(response) == "IDEMPOTENCY_KEY_REQUIRED"


def test_same_key_and_body_replays_the_first_answer(client):
    headers = idem("crear-plantilla-1")
    first = client.post(f"{API}/templates", json=template_payload(), headers=headers)
    second = client.post(f"{API}/templates", json=template_payload(), headers=headers)
    assert first.status_code == second.status_code == 201
    assert second.json() == first.json()
    assert second.headers["Idempotent-Replayed"] == "true"
    assert "Idempotent-Replayed" not in first.headers
    assert len(client.get(f"{API}/templates").json()["items"]) == 1


def test_same_key_with_another_body_returns_422(client):
    headers = idem("crear-plantilla-2")
    client.post(f"{API}/templates", json=template_payload(), headers=headers)
    response = client.post(f"{API}/templates", json=template_payload(name="Otra Plantilla"), headers=headers)
    assert response.status_code == 422
    assert error_code(response) == "IDEMPOTENCY_KEY_REUSED"


def test_business_errors_are_replayed_too(client):
    create_template(client)
    headers = idem("nombre-repetido")
    first = client.post(f"{API}/templates", json=template_payload(), headers=headers)
    second = client.post(f"{API}/templates", json=template_payload(), headers=headers)
    assert first.status_code == second.status_code == 409
    assert second.headers["Idempotent-Replayed"] == "true"


def test_retrying_submit_review_does_not_fail_with_409(client):
    template = create_template(client)
    document_id = create_document(client, template["template_id"])["document_id"]
    headers = idem("revisar-1")
    first = client.post(f"{API}/documents/{document_id}/submit-review", headers=headers)
    retry = client.post(f"{API}/documents/{document_id}/submit-review", headers=headers)
    assert first.status_code == retry.status_code == 200
    assert retry.headers["Idempotent-Replayed"] == "true"
    assert submit_review(client, document_id).status_code == 409  # otra clave = otra operación


def test_api_key_is_required_when_configured(make_client):
    client = make_client(api_key="clave-de-prueba")
    missing = client.get(f"{API}/templates")
    assert missing.status_code == 401
    assert error_code(missing) == "UNAUTHORIZED"
    wrong = client.get(f"{API}/templates", headers={"X-API-Key": "otra"})
    assert wrong.status_code == 401
    right = client.get(f"{API}/templates", headers={"X-API-Key": "clave-de-prueba"})
    assert right.status_code == 200
    assert client.get("/health").status_code == 200


def test_cors_lets_the_console_call_the_api(make_client):
    client = make_client(cors_origins=("http://localhost:5173",))
    response = client.options(
        f"{API}/templates",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"},
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_unknown_route_uses_the_error_format(client):
    response = client.get(f"{API}/no-existe")
    assert response.status_code == 404
    assert error_code(response) == "NOT_FOUND"


def test_openapi_lists_the_thirteen_http_operations(client):
    paths = client.get("/openapi.json").json()["paths"]
    operations = [
        (method, path) for path, item in paths.items() for method in item if path.startswith(API)
    ]
    assert len(operations) == 13
