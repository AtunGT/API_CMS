"""Endpoints 9 a 12 y 14: revisión, publicación, archivo y métricas (con los vecinos simulados)."""

import copy

from tests.helpers import (
    API,
    TYPO_BLOCKS,
    archive,
    create_document,
    create_template,
    edit_body,
    error_code,
    get_document,
    idem,
    publish,
    submit_review,
    template_payload,
)


def new_draft(client, **changes):
    template = create_template(client, **changes.pop("template", {}))
    document = create_document(client, template["template_id"], **changes)
    return template, document["document_id"]


def test_clean_text_goes_to_review_and_publishes_without_override(client):
    _, document_id = new_draft(client)
    review = submit_review(client, document_id)
    assert review.status_code == 200
    body = review.json()
    assert body["status"] == "EN_REVISION"
    assert body["latest_review"]["findings"] == []

    published = publish(client, document_id)
    assert published.status_code == 200
    assert published.json()["status"] == "PUBLICADO"
    assert published.json()["published_at"].endswith("Z")


def test_review_findings_point_to_block_and_line(client):
    _, document_id = new_draft(client, canvas_blocks=copy.deepcopy(TYPO_BLOCKS))
    findings = submit_review(client, document_id).json()["latest_review"]["findings"]
    paragraph_id = get_document(client, document_id)["canvas_blocks"][1]["block_id"]
    categories = {item["category"] for item in findings}
    assert {"TIPOGRAFIA", "ORTOGRAFIA"} <= categories
    assert all(item["block_id"] == paragraph_id and item["line"] == 1 for item in findings)


def test_findings_require_override_to_publish(client):
    _, document_id = new_draft(client, canvas_blocks=copy.deepcopy(TYPO_BLOCKS))
    submit_review(client, document_id)

    refused = publish(client, document_id)
    assert refused.status_code == 409
    assert error_code(refused) == "REVIEW_WARNINGS_NOT_CONFIRMED"
    assert get_document(client, document_id)["status"] == "EN_REVISION"

    accepted = publish(client, document_id, override=True)
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "PUBLICADO"


def test_only_drafts_can_be_sent_to_review(client):
    _, document_id = new_draft(client)
    submit_review(client, document_id)
    again = submit_review(client, document_id)
    assert again.status_code == 409
    assert error_code(again) == "INVALID_STATUS_FOR_REVIEW"


def test_canvas_without_text_cannot_be_reviewed(client):
    blocks = [{"block_type": "IMAGE", "order_index": 1, "content_payload": {"url": "https://x.dev/a.png"}}]
    _, document_id = new_draft(client, canvas_blocks=blocks)
    response = submit_review(client, document_id)
    assert response.status_code == 422
    assert error_code(response) == "NO_TEXT_CONTENT"


def test_editing_a_document_in_review_returns_it_to_draft(client):
    _, document_id = new_draft(client, canvas_blocks=copy.deepcopy(TYPO_BLOCKS))
    submit_review(client, document_id)
    document = get_document(client, document_id)
    body = edit_body(document)
    body["canvas_blocks"][1]["content_payload"] = {"text": "Los sistemas distribuidos escalan."}
    response = client.put(f"{API}/documents/{document_id}", json=body)
    assert response.status_code == 200
    assert response.json()["status"] == "BORRADOR"


def test_publish_requires_all_required_metadata(client):
    _, document_id = new_draft(client, metadata_values={})
    response = publish(client, document_id)
    assert response.status_code == 422
    assert error_code(response) == "METADATA_CONTRACT_VIOLATION"
    problem = response.json()["error"]["details"]["errors"][0]
    assert (problem["field"], problem["problem"]) == ("reading_time", "REQUIRED_MISSING")


def test_publish_freezes_the_template(client):
    template, document_id = new_draft(client)
    frozen = publish(client, document_id).json()["frozen_template"]
    assert frozen["source_template_id"] == template["template_id"]
    assert frozen["allow_published_edit"] is False

    body = template_payload(
        layout_structure={"regions": ["otra"]},
        metadata_contract=[{"field_key": "autor", "expected_type": "STRING", "is_required": True}],
    )
    assert client.put(f"{API}/templates/{template['template_id']}", json=body).status_code == 200
    assert get_document(client, document_id)["frozen_template"] == frozen


def test_published_document_is_read_only_when_the_template_says_so(client):
    _, document_id = new_draft(client)
    publish(client, document_id)
    response = client.put(f"{API}/documents/{document_id}", json=edit_body(get_document(client, document_id)))
    assert response.status_code == 409
    assert error_code(response) == "PUBLISHED_EDIT_NOT_ALLOWED"


def test_editable_publication_triggers_recompilation(client):
    _, document_id = new_draft(client, template={"allow_published_edit": True})
    publish(client, document_id)
    body = edit_body(get_document(client, document_id), title="Arquitectura distribuida, segunda edición")
    response = client.put(f"{API}/documents/{document_id}", json=body)
    assert response.status_code == 200
    assert response.json() == {
        "document_id": document_id,
        "status": "PUBLICADO",
        "updated_at": response.json()["updated_at"],
        "recompilation_triggered": True,
    }
    builds = client.app.state.neighbors.static_pipeline.builds
    assert [build["event"] for build in builds] == ["DOCUMENT_PUBLISHED", "DOCUMENT_UPDATED"]


def test_editable_publication_must_keep_required_metadata(client):
    _, document_id = new_draft(client, template={"allow_published_edit": True})
    publish(client, document_id)
    body = edit_body(get_document(client, document_id), metadata_values={})
    response = client.put(f"{API}/documents/{document_id}", json=body)
    assert response.status_code == 422
    assert error_code(response) == "METADATA_CONTRACT_VIOLATION"


def test_archive_only_from_published_and_archived_is_final(client):
    _, document_id = new_draft(client, template={"allow_published_edit": True})
    early = archive(client, document_id)
    assert early.status_code == 409
    assert error_code(early) == "INVALID_STATUS_FOR_ARCHIVE"

    publish(client, document_id)
    archived = archive(client, document_id)
    assert archived.status_code == 200
    assert archived.json()["status"] == "ARCHIVADO"

    edit = client.put(f"{API}/documents/{document_id}", json=edit_body(get_document(client, document_id)))
    assert edit.status_code == 409
    assert error_code(edit) == "DOCUMENT_ARCHIVED"
    assert error_code(publish(client, document_id)) == "INVALID_STATUS_FOR_PUBLISH"


def test_review_report_is_refused_when_not_in_review(client):
    _, document_id = new_draft(client)
    report = {"report_id": "0193a3b4-c5d6-7e8f-9a0b-1c2d3e4f5a6b", "findings": [], "audited_at": "2026-12-10T10:00:00Z"}
    response = client.post(f"{API}/documents/{document_id}/review-report", json=report, headers=idem())
    assert response.status_code == 409
    assert error_code(response) == "NOT_IN_REVIEW"


def test_metrics_only_for_published_documents(client):
    _, document_id = new_draft(client)
    draft = client.get(f"{API}/documents/{document_id}/metrics")
    assert draft.status_code == 409
    assert error_code(draft) == "NOT_PUBLISHED"

    publish(client, document_id)
    metrics = client.get(f"{API}/documents/{document_id}/metrics", params={"date_from": "2026-12-01"})
    assert metrics.status_code == 200
    data = metrics.json()
    assert data["document_id"] == document_id
    assert data["post_lifecycle_stage"] in {"LANZAMIENTO", "CRECIMIENTO", "MADUREZ", "DECLIVE"}
    assert all(isinstance(data[name], int) for name in ("views_total", "bounce_rate_bp", "conversion_rate_bp"))

    archive(client, document_id)
    assert client.get(f"{API}/documents/{document_id}/metrics").status_code == 200


def test_metrics_reject_an_inverted_range(client):
    _, document_id = new_draft(client)
    publish(client, document_id)
    params = {"date_from": "2026-12-10", "date_to": "2026-12-01"}
    response = client.get(f"{API}/documents/{document_id}/metrics", params=params)
    assert response.status_code == 422
    assert error_code(response) == "INVALID_RANGE"
