"""Endpoint 8: WebSocket de edición y previsualización."""
import pytest
from starlette.websockets import WebSocketDisconnect

from tests.conftest import create_document, create_template, make_client, publish


def test_preview_session_renders_deltas(client):
    tid = create_template(client)
    did = create_document(client, tid)
    with client.websocket_connect(f"/api/v1/documents/{did}/live-preview") as ws:
        opened = ws.receive_json()
        assert opened["type"] == "session_opened"
        ws.send_json({"type": "delta",
                      "delta_canvas_blocks": [{"block_type": "PARAGRAPH", "order_index": 3,
                                               "content_payload": {"text": "Bloque nuevo en vivo"}}]})
        frame = ws.receive_json()
        assert frame["type"] == "preview"
        assert frame["session_id"] == opened["session_id"]
        assert "Bloque nuevo en vivo" in frame["rendered_preview_payload"]["html"]
        assert frame["sync_timestamp"]

        ws.send_json({"type": "ping"})
        assert ws.receive_json()["type"] == "pong"

    # La previsualización no persiste: el documento guardado no cambió.
    assert len(client.get(f"/api/v1/documents/{did}").json()["canvas_blocks"]) == 2


def test_preview_rejected_when_published_not_editable(client):
    tid = create_template(client, allow_published_edit=False)
    did = create_document(client, tid)
    publish(client, did)
    with client.websocket_connect(f"/api/v1/documents/{did}/live-preview") as ws:
        assert ws.receive_json()["code"] == "PUBLISHED_EDIT_NOT_ALLOWED"
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
        assert closed.value.code == 4409


def test_preview_heartbeat(tmp_path):
    with make_client(tmp_path, heartbeat_seconds=0.05) as client:
        tid = create_template(client)
        did = create_document(client, tid)
        with client.websocket_connect(f"/api/v1/documents/{did}/live-preview") as ws:
            ws.receive_json()
            assert ws.receive_json()["type"] == "heartbeat"


def test_preview_unknown_document_closes_4404(client):
    create_template(client)
    with client.websocket_connect("/api/v1/documents/0192a3b4-0000-7000-8000-000000000001/live-preview") as ws:
        assert ws.receive_json()["code"] == "DOCUMENT_NOT_FOUND"
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
        assert closed.value.code == 4404
