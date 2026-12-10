"""Datos de ejemplo y atajos para las pruebas."""

import copy
import time
import uuid

API = "/api/v1"
MISSING_ID = "0193a3b4-c5d6-7e8f-9a0b-1c2d3e4f5a6b"

CLEAN_BLOCKS = [
    {"block_type": "HEADING", "order_index": 1, "content_payload": {"text": "Introducción"}},
    {
        "block_type": "PARAGRAPH",
        "order_index": 2,
        "content_payload": {"text": "Un sistema distribuido reparte el trabajo entre varios nodos."},
    },
]

TYPO_BLOCKS = [
    {"block_type": "HEADING", "order_index": 1, "content_payload": {"text": "Introducción"}},
    {
        "block_type": "PARAGRAPH",
        "order_index": 2,
        "content_payload": {"text": "Los sistemas  distribuidos distribuidos escalan."},
    },
]


def idem(key=None):
    return {"Idempotency-Key": key or str(uuid.uuid4())}


def error_code(response):
    return response.json()["error"]["code"]


def template_payload(**changes):
    payload = {
        "name": "Plantilla Blog Técnico",
        "target_type": "DEV_BLOG",
        "is_default": True,
        "allow_published_edit": False,
        "metadata_contract": [
            {"field_key": "reading_time", "expected_type": "INT", "is_required": True},
            {"field_key": "canonical_tag", "expected_type": "STRING", "is_required": False},
        ],
        "layout_structure": {"regions": ["header", "main_canvas", "footer"]},
    }
    payload.update(changes)
    return payload


def create_template(client, **changes):
    response = client.post(f"{API}/templates", json=template_payload(**changes), headers=idem())
    assert response.status_code == 201, response.text
    return response.json()


def document_payload(template_id, **changes):
    payload = {
        "title": "Arquitectura de sistemas distribuidos",
        "slug": "arquitectura-sistemas-distribuidos",
        "content_type": "DEV_BLOG",
        "template_id": template_id,
        "metadata_values": {"reading_time": 8},
        "canvas_blocks": copy.deepcopy(CLEAN_BLOCKS),
    }
    payload.update(changes)
    return payload


def create_document(client, template_id, **changes):
    response = client.post(
        f"{API}/documents", json=document_payload(template_id, **changes), headers=idem()
    )
    assert response.status_code == 201, response.text
    return response.json()


def get_document(client, document_id):
    response = client.get(f"{API}/documents/{document_id}")
    assert response.status_code == 200, response.text
    return response.json()


def submit_review(client, document_id):
    return client.post(f"{API}/documents/{document_id}/submit-review", headers=idem())


def publish(client, document_id, override=None):
    body = {} if override is None else {"override_review_warnings": override}
    return client.post(f"{API}/documents/{document_id}/publish", json=body, headers=idem())


def archive(client, document_id):
    return client.post(f"{API}/documents/{document_id}/archive", headers=idem())


def edit_body(document, **changes):
    """Cuerpo del PUT a partir del documento actual, conservando los block_id."""
    fields = ("block_id", "block_type", "order_index", "content_payload", "style_config")
    body = {
        "title": document["title"],
        "slug": document["slug"],
        "metadata_values": document["metadata_values"],
        "canvas_blocks": [{name: block[name] for name in fields} for block in document["canvas_blocks"]],
    }
    body.update(changes)
    return body


def wait_until(condition, timeout=3.0, step=0.05):
    """Repite condition() hasta que devuelva algo verdadero (trabajo en segundo plano)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = condition()
        if value:
            return value
        time.sleep(step)
    return condition()
