"""Endpoints 5, 6, 7 y 13: crear, leer, editar y borrar documentos."""

from tests.helpers import (
    API,
    MISSING_ID,
    archive,
    create_document,
    create_template,
    document_payload,
    edit_body,
    error_code,
    get_document,
    idem,
    publish,
)


def post_document(client, template_id, **changes):
    return client.post(f"{API}/documents", json=document_payload(template_id, **changes), headers=idem())


def test_create_document_in_draft_with_generated_block_ids(client):
    template = create_template(client)
    created = create_document(client, template["template_id"])
    assert created["status"] == "BORRADOR"
    stored = get_document(client, created["document_id"])
    assert [block["order_index"] for block in stored["canvas_blocks"]] == [1, 2]
    assert all(len(block["block_id"]) == 36 for block in stored["canvas_blocks"])
    assert stored["frozen_template"] is None
    assert stored["published_at"] is None


def test_taken_slug_returns_409(client):
    template = create_template(client)
    create_document(client, template["template_id"])
    response = post_document(client, template["template_id"], title="Otro título distinto")
    assert response.status_code == 409
    assert error_code(response) == "SLUG_TAKEN"


def test_invalid_slug_returns_422(client):
    template = create_template(client)
    response = post_document(client, template["template_id"], slug="Hola Mundo")
    assert response.status_code == 422


def test_unknown_template_returns_422(client):
    create_template(client)
    response = post_document(client, MISSING_ID)
    assert response.status_code == 422
    assert error_code(response) == "TEMPLATE_NOT_FOUND"


def test_template_of_another_type_returns_422(client):
    resume = create_template(client, name="Plantilla CV", target_type="LANDING_CV")
    response = post_document(client, resume["template_id"])
    assert response.status_code == 422
    assert error_code(response) == "TEMPLATE_TYPE_MISMATCH"


def test_metadata_out_of_contract_returns_422(client):
    template = create_template(client)
    response = post_document(
        client, template["template_id"], metadata_values={"reading_time": "ocho", "autor": "Ana"}
    )
    assert response.status_code == 422
    assert error_code(response) == "METADATA_CONTRACT_VIOLATION"
    problems = {(item["field"], item["problem"]) for item in response.json()["error"]["details"]["errors"]}
    assert problems == {("reading_time", "TYPE_MISMATCH"), ("autor", "UNKNOWN_FIELD")}


def test_a_draft_may_miss_required_metadata(client):
    template = create_template(client)
    response = post_document(client, template["template_id"], metadata_values={})
    assert response.status_code == 201


def test_block_order_must_be_the_sequence_1_to_n(client):
    template = create_template(client)
    blocks = [
        {"block_type": "HEADING", "order_index": 1, "content_payload": {"text": "Uno"}},
        {"block_type": "PARAGRAPH", "order_index": 3, "content_payload": {"text": "Tres."}},
    ]
    response = post_document(client, template["template_id"], canvas_blocks=blocks)
    assert response.status_code == 422
    assert error_code(response) == "INVALID_BLOCK_ORDER"


def test_block_payload_must_match_its_type(client):
    template = create_template(client)
    blocks = [{"block_type": "CODE", "order_index": 1, "content_payload": {"language": "rust"}}]
    response = post_document(client, template["template_id"], canvas_blocks=blocks)
    assert response.status_code == 422
    assert error_code(response) == "INVALID_BLOCK_PAYLOAD"


def test_unknown_document_returns_404(client):
    response = client.get(f"{API}/documents/{MISSING_ID}")
    assert response.status_code == 404
    assert error_code(response) == "DOCUMENT_NOT_FOUND"


def test_edit_draft_keeps_block_ids_and_adds_new_blocks(client):
    template = create_template(client)
    created = create_document(client, template["template_id"])
    before = get_document(client, created["document_id"])
    body = edit_body(before, title="Sistemas distribuidos en la práctica")
    body["canvas_blocks"].append({"block_type": "QUOTE", "order_index": 3, "content_payload": {"text": "Cita."}})

    response = client.put(f"{API}/documents/{created['document_id']}", json=body)
    assert response.status_code == 200
    assert response.json()["status"] == "BORRADOR"
    assert response.json()["recompilation_triggered"] is False

    after = get_document(client, created["document_id"])
    assert after["title"] == "Sistemas distribuidos en la práctica"
    old_ids = [block["block_id"] for block in before["canvas_blocks"]]
    new_ids = [block["block_id"] for block in after["canvas_blocks"]]
    assert new_ids[:2] == old_ids
    assert new_ids[2] not in old_ids


def test_edit_with_a_foreign_block_id_returns_422(client):
    template = create_template(client)
    created = create_document(client, template["template_id"])
    body = edit_body(get_document(client, created["document_id"]))
    body["canvas_blocks"][0]["block_id"] = MISSING_ID
    response = client.put(f"{API}/documents/{created['document_id']}", json=body)
    assert response.status_code == 422
    assert error_code(response) == "UNKNOWN_BLOCK_ID"


def test_a_draft_can_switch_to_another_template_of_the_same_type(client):
    first = create_template(client)
    second = create_template(client, name="Plantilla Blog Corto", is_default=False)
    created = create_document(client, first["template_id"])
    body = edit_body(get_document(client, created["document_id"]), template_id=second["template_id"])
    assert client.put(f"{API}/documents/{created['document_id']}", json=body).status_code == 200
    assert get_document(client, created["document_id"])["template_id"] == second["template_id"]


def test_delete_draft_returns_204(client):
    template = create_template(client)
    created = create_document(client, template["template_id"])
    response = client.delete(f"{API}/documents/{created['document_id']}")
    assert response.status_code == 204
    assert response.content == b""
    assert client.get(f"{API}/documents/{created['document_id']}").status_code == 404


def test_published_and_archived_documents_are_never_deleted(client):
    template = create_template(client)
    document_id = create_document(client, template["template_id"])["document_id"]
    publish(client, document_id)
    published = client.delete(f"{API}/documents/{document_id}")
    assert published.status_code == 409
    assert error_code(published) == "DELETE_FORBIDDEN"

    archive(client, document_id)
    archived = client.delete(f"{API}/documents/{document_id}")
    assert archived.status_code == 409
    assert error_code(archived) == "DELETE_FORBIDDEN"
