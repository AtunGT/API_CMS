"""Endpoints 1 a 4: plantillas y sus dos invariantes."""

from tests.helpers import (
    API,
    MISSING_ID,
    create_document,
    create_template,
    error_code,
    get_document,
    idem,
    publish,
    template_payload,
)


def test_create_returns_201_and_first_template_is_default(client):
    created = create_template(client, is_default=False)
    assert created["is_default"] is True
    assert created["target_type"] == "DEV_BLOG"
    assert len(created["template_id"]) == 36
    assert created["template_id"][14] == "7"  # versión del UUID
    assert created["created_at"].endswith("Z")


def test_duplicate_name_returns_409(client):
    create_template(client)
    response = client.post(f"{API}/templates", json=template_payload(), headers=idem())
    assert response.status_code == 409
    assert error_code(response) == "TEMPLATE_NAME_TAKEN"


def test_empty_metadata_contract_returns_422(client):
    response = client.post(f"{API}/templates", json=template_payload(metadata_contract=[]), headers=idem())
    assert response.status_code == 422
    assert error_code(response) == "EMPTY_METADATA_CONTRACT"


def test_body_out_of_contract_returns_422_with_field(client):
    response = client.post(f"{API}/templates", json=template_payload(target_type="REVISTA"), headers=idem())
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["details"][0]["field"] == "target_type"


def test_new_default_takes_the_flag_from_the_old_one(client):
    first = create_template(client)
    second = create_template(client, name="Plantilla Blog Corto", is_default=True)
    items = client.get(f"{API}/templates").json()["items"]
    flags = {item["template_id"]: item["is_default"] for item in items}
    assert flags == {first["template_id"]: False, second["template_id"]: True}


def test_list_filters_by_type_and_paginates_with_cursor(client):
    ids = [create_template(client, name=f"Plantilla Blog {n}")["template_id"] for n in range(3)]
    create_template(client, name="Plantilla CV", target_type="LANDING_CV", is_default=False)

    first = client.get(f"{API}/templates", params={"target_type": "DEV_BLOG", "limit": 2}).json()
    assert [item["template_id"] for item in first["items"]] == ids[:2]
    assert first["next_cursor"] == ids[1]

    params = {"target_type": "DEV_BLOG", "limit": 2, "cursor": first["next_cursor"]}
    second = client.get(f"{API}/templates", params=params).json()
    assert [item["template_id"] for item in second["items"]] == ids[2:]
    assert second["next_cursor"] is None


def test_list_rejects_limit_out_of_range(client):
    assert client.get(f"{API}/templates", params={"limit": 0}).status_code == 422
    assert client.get(f"{API}/templates", params={"limit": 101}).status_code == 422


def test_update_changes_name_and_contract(client):
    template = create_template(client)
    body = template_payload(
        name="Plantilla Blog Renovada",
        metadata_contract=[{"field_key": "reading_time", "expected_type": "INT", "is_required": False}],
    )
    del body["target_type"], body["allow_published_edit"]
    response = client.put(f"{API}/templates/{template['template_id']}", json=body)
    assert response.status_code == 200
    assert response.json()["name"] == "Plantilla Blog Renovada"
    assert response.json()["metadata_contract"][0]["is_required"] is False


def test_immutable_fields_return_409_only_when_they_change(client):
    template = create_template(client)
    url = f"{API}/templates/{template['template_id']}"
    assert client.put(url, json=template_payload()).status_code == 200

    changed_type = client.put(url, json=template_payload(target_type="LANDING_CV"))
    assert changed_type.status_code == 409
    assert changed_type.json()["error"]["details"] == {"field": "target_type"}

    changed_policy = client.put(url, json=template_payload(allow_published_edit=True))
    assert changed_policy.status_code == 409
    assert error_code(changed_policy) == "IMMUTABLE_FIELD"


def test_the_only_default_cannot_drop_its_flag(client):
    template = create_template(client)
    response = client.put(f"{API}/templates/{template['template_id']}", json=template_payload(is_default=False))
    assert response.status_code == 422
    assert error_code(response) == "DEFAULT_TEMPLATE_REQUIRED"


def test_update_unknown_template_returns_404(client):
    response = client.put(f"{API}/templates/{MISSING_ID}", json=template_payload())
    assert response.status_code == 404
    assert error_code(response) == "TEMPLATE_NOT_FOUND"


def test_last_template_cannot_be_deleted(client):
    template = create_template(client)
    response = client.delete(f"{API}/templates/{template['template_id']}")
    assert response.status_code == 409
    assert error_code(response) == "LAST_TEMPLATE"


def test_delete_reassigns_drafts_and_moves_the_default_flag(client):
    old = create_template(client)
    newer = create_template(client, name="Plantilla Blog Nueva", is_default=False)
    draft = create_document(client, old["template_id"])

    response = client.delete(f"{API}/templates/{old['template_id']}")
    assert response.status_code == 200
    assert response.json() == {
        "deleted_template_id": old["template_id"],
        "reassigned_drafts_count": 1,
        "active_fallback_template_id": newer["template_id"],
    }
    assert get_document(client, draft["document_id"])["template_id"] == newer["template_id"]
    items = client.get(f"{API}/templates").json()["items"]
    assert [(item["template_id"], item["is_default"]) for item in items] == [(newer["template_id"], True)]


def test_delete_with_unknown_fallback_returns_422(client):
    template = create_template(client)
    create_template(client, name="Plantilla Blog Nueva", is_default=False)
    response = client.delete(
        f"{API}/templates/{template['template_id']}", params={"fallback_template_id": MISSING_ID}
    )
    assert response.status_code == 422
    assert error_code(response) == "FALLBACK_NOT_FOUND"


def test_delete_with_fallback_of_another_type_returns_422(client):
    blog = create_template(client)
    resume = create_template(client, name="Plantilla CV", target_type="LANDING_CV", is_default=False)
    response = client.delete(
        f"{API}/templates/{blog['template_id']}",
        params={"fallback_template_id": resume["template_id"]},
    )
    assert response.status_code == 422
    assert error_code(response) == "FALLBACK_TYPE_MISMATCH"


def test_delete_without_a_compatible_fallback_protects_drafts(client):
    blog = create_template(client)
    create_template(client, name="Plantilla CV", target_type="LANDING_CV", is_default=False)
    create_document(client, blog["template_id"])
    response = client.delete(f"{API}/templates/{blog['template_id']}")
    assert response.status_code == 409
    assert error_code(response) == "NO_COMPATIBLE_FALLBACK"


def test_published_document_survives_the_deletion_of_its_template(client):
    old = create_template(client)
    create_template(client, name="Plantilla Blog Nueva", is_default=False)
    document = create_document(client, old["template_id"])
    assert publish(client, document["document_id"]).status_code == 200

    response = client.delete(f"{API}/templates/{old['template_id']}")
    assert response.status_code == 200
    assert response.json()["reassigned_drafts_count"] == 0
    stored = get_document(client, document["document_id"])
    assert stored["status"] == "PUBLICADO"
    assert stored["frozen_template"]["source_template_id"] == old["template_id"]
