"""Endpoint 8: WebSocket de la vista dividida."""

import pytest
from starlette.websockets import WebSocketDisconnect

from tests.helpers import API, MISSING_ID, create_document, create_template, get_document, publish


def url(document_id, query=""):
    return f"{API}/documents/{document_id}/live-preview{query}"


def new_draft(client, **template_changes):
    template = create_template(client, **template_changes)
    return create_document(client, template["template_id"])["document_id"]


def opening(ws):
    opened = ws.receive_json()
    first = ws.receive_json()
    assert opened["type"] == "session_opened"
    assert first["type"] == "preview"
    return opened, first


def test_delta_returns_a_new_preview_without_saving(client):
    document_id = new_draft(client)
    paragraph = get_document(client, document_id)["canvas_blocks"][1]
    with client.websocket_connect(url(document_id)) as ws:
        opened, first = opening(ws)
        assert opened["status"] == "BORRADOR"
        assert "<h2>Introducción</h2>" in first["rendered_preview_payload"]["html"]

        ws.send_json(
            {
                "type": "delta",
                "session_id": opened["session_id"],
                "delta_canvas_blocks": [
                    {"block_id": paragraph["block_id"], "content_payload": {"text": "Texto <nuevo>."}},
                    {"block_type": "QUOTE", "content_payload": {"text": "Una cita."}},
                ],
                "delta_metadata_values": {"reading_time": 12},
            }
        )
        update = ws.receive_json()
        assert update["type"] == "preview"
        html = update["rendered_preview_payload"]["html"]
        assert "<p>Texto &lt;nuevo&gt;.</p>" in html
        assert html.endswith("<blockquote>Una cita.</blockquote></article>")
        assert update["rendered_preview_payload"]["block_count"] == 3

    stored = get_document(client, document_id)
    assert len(stored["canvas_blocks"]) == 2
    assert stored["metadata_values"] == {"reading_time": 8}


def test_invalid_delta_reports_an_error_and_keeps_the_channel_open(client):
    document_id = new_draft(client)
    with client.websocket_connect(url(document_id)) as ws:
        opening(ws)
        ws.send_json({"type": "delta", "delta_canvas_blocks": [{"block_id": MISSING_ID, "content_payload": {}}]})
        error = ws.receive_json()
        assert error == {
            "type": "error",
            "code": "UNKNOWN_BLOCK_ID",
            "message": error["message"],
            "details": {"block_id": MISSING_ID},
        }
        ws.send_json({"type": "delta", "delta_metadata_values": {"reading_time": "ocho"}})
        assert ws.receive_json()["code"] == "METADATA_CONTRACT_VIOLATION"
        ws.send_text("esto no es json")
        assert ws.receive_json()["code"] == "INVALID_MESSAGE"
        ws.send_json({"type": "ping"})
        assert ws.receive_json()["type"] == "pong"


def test_unknown_document_closes_with_4404(client):
    with client.websocket_connect(url(MISSING_ID)) as ws:
        assert ws.receive_json()["code"] == "DOCUMENT_NOT_FOUND"
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
    assert closed.value.code == 4404


def test_read_only_publication_closes_with_4409(client):
    document_id = new_draft(client)
    publish(client, document_id)
    with client.websocket_connect(url(document_id)) as ws:
        assert ws.receive_json()["code"] == "PUBLISHED_EDIT_NOT_ALLOWED"
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
    assert closed.value.code == 4409


def test_editable_publication_uses_its_frozen_template(client):
    document_id = new_draft(client, allow_published_edit=True)
    publish(client, document_id)
    with client.websocket_connect(url(document_id)) as ws:
        opened, _ = opening(ws)
        assert opened["status"] == "PUBLICADO"


def test_api_key_closes_with_4401_or_opens_with_query_param(make_client):
    client = make_client(api_key="k")
    client.headers["X-API-Key"] = "k"
    document_id = new_draft(client)
    del client.headers["X-API-Key"]

    with client.websocket_connect(url(document_id)) as ws:
        assert ws.receive_json()["code"] == "UNAUTHORIZED"
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
    assert closed.value.code == 4401

    with client.websocket_connect(url(document_id, "?api_key=k")) as ws:
        opening(ws)


def test_heartbeat_keeps_the_session_alive(make_client):
    client = make_client(heartbeat_seconds=0.1)
    document_id = new_draft(client)
    with client.websocket_connect(url(document_id)) as ws:
        opened, _ = opening(ws)
        beat = ws.receive_json()
        assert beat["type"] == "heartbeat"
        assert beat["session_id"] == opened["session_id"]
        assert beat["sync_timestamp"].endswith("Z")
