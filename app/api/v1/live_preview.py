"""Endpoint 8: canal único de edición y previsualización en tiempo real (WebSocket).

Protocolo de mensajes (JSON):

Cliente -> API
  {"type": "delta", "delta_canvas_blocks": [...], "delta_metadata_values": {...}}
  {"type": "ping"}

API -> Cliente
  {"type": "session_opened", "session_id", "document_id", "status"}
  {"type": "preview", "session_id", "rendered_preview_payload", "sync_timestamp"}
  {"type": "heartbeat", "session_id", "sync_timestamp"}      (cada 30 s)
  {"type": "error", "code", "message"}

Códigos de cierre: 4401 sin X-API-Key válida, 4404 documento inexistente,
4409 documento ARCHIVADO o PUBLICADO sin edición permitida, 4422 mensaje inválido.
"""
import asyncio
import contextlib
import json
import secrets

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.domain.document_service import DocumentService
from app.domain.errors import DomainError
from app.domain.ids import utc_now_iso, uuid7
from app.domain.ports import NeighborTimeout
from app.infrastructure.repositories import SqlDocumentRepository, SqlTemplateRepository

router = APIRouter(tags=["Previsualización en tiempo real"])

CLOSE_CODES = {404: 4404, 409: 4409, 422: 4422}


async def _heartbeat(ws: WebSocket, session_id: str, every: float) -> None:
    while True:
        await asyncio.sleep(every)
        await ws.send_json({"type": "heartbeat", "session_id": session_id, "sync_timestamp": utc_now_iso()})


@router.websocket("/documents/{document_id}/live-preview")
async def live_preview(websocket: WebSocket, document_id: str):
    settings = websocket.app.state.settings
    await websocket.accept()

    supplied = websocket.headers.get("x-api-key") or websocket.query_params.get("api_key")
    if settings.api_key and not (supplied and secrets.compare_digest(supplied, settings.api_key)):
        await websocket.send_json({"type": "error", "code": "UNAUTHORIZED", "message": "X-API-Key inválida"})
        await websocket.close(code=4401)
        return

    app = websocket.app
    neighbors = app.state.neighbors
    session = app.state.db.session_factory()
    service = DocumentService(SqlDocumentRepository(session), SqlTemplateRepository(session),
                              neighbors.review_agent, neighbors.pipeline, neighbors.preview, neighbors.analytics)
    try:
        working_copy = service.open_preview(document_id)
    except DomainError as exc:
        await websocket.send_json({"type": "error", "code": exc.code, "message": exc.message})
        await websocket.close(code=CLOSE_CODES.get(exc.status_code, 4400))
        return
    finally:
        session.close()   # la copia de trabajo vive en memoria; no se necesita más la BD

    session_id = uuid7()
    await websocket.send_json({"type": "session_opened", "session_id": session_id,
                               "document_id": document_id, "status": working_copy.status.value})
    beat = asyncio.create_task(_heartbeat(websocket, session_id, settings.heartbeat_seconds))
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                message = json.loads(raw)
                kind = message.get("type", "delta")
            except (json.JSONDecodeError, AttributeError):
                await websocket.send_json({"type": "error", "code": "INVALID_MESSAGE", "message": "JSON inválido"})
                continue

            if kind == "ping":
                await websocket.send_json({"type": "pong", "session_id": session_id, "sync_timestamp": utc_now_iso()})
                continue

            blocks = message.get("delta_canvas_blocks")
            if not isinstance(blocks, list):
                await websocket.send_json({"type": "error", "code": "INVALID_MESSAGE",
                                           "message": "delta_canvas_blocks debe ser una lista"})
                continue
            try:
                frame = await service.apply_preview_delta(session_id, working_copy, blocks,
                                                          message.get("delta_metadata_values"))
            except NeighborTimeout:
                await websocket.send_json({"type": "error", "code": "PREVIEW_TIMEOUT",
                                           "message": "El servidor de previsualización no respondió"})
                continue
            await websocket.send_json({"type": "preview", **frame})
    except WebSocketDisconnect:
        pass
    finally:
        beat.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await beat
