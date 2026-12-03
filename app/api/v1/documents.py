"""Endpoints 5, 6, 7 y 9 a 14: documentos."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import JSONResponse

from app.api.dependencies import IdempotencyContext, get_document_service, idempotent_1h, idempotent_24h
from app.api.schemas import (
    UUID7_PATTERN,
    DocumentCreate,
    DocumentCreated,
    DocumentOut,
    DocumentPageOut,
    DocumentSummary,
    DocumentUpdate,
    DocumentUpdated,
    ErrorOut,
    MetricsOut,
    PublishIn,
    Published,
    ReviewReportAck,
    ReviewReportIn,
    ReviewSubmitted,
    StatusChanged,
)
from app.config import Settings, get_settings
from app.domain.document_service import DocumentService
from app.domain.entities import Document
from app.domain.enums import ContentType, DocumentStatus

router = APIRouter(prefix="/documents", tags=["Documentos"])
Service = Annotated[DocumentService, Depends(get_document_service)]
Idem24 = Annotated[IdempotencyContext, Depends(idempotent_24h)]


def _out(document: Document) -> DocumentOut:
    return DocumentOut(**document.__dict__)


@router.post(
    "", status_code=201, response_model=DocumentCreated, summary="5. Creación de documento en borrador",
    responses={409: {"model": ErrorOut, "description": "slug ya registrado"},
               422: {"model": ErrorOut, "description": "template_id inexistente o target_type distinto"}},
)
def create_document(body: DocumentCreate, service: Service, idem: Idem24):
    document = service.create(body.model_dump(mode="json"))
    return idem.respond(201, DocumentCreated(**{k: getattr(document, k) for k in DocumentCreated.model_fields}))


@router.get("", response_model=DocumentPageOut,
            summary="15. Listado de documentos (extensión para la Consola)")
def list_documents(
    service: Service,
    status: DocumentStatus | None = None,
    content_type: ContentType | None = None,
    cursor: Annotated[str | None, Query(pattern=UUID7_PATTERN)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    items, next_cursor = service.list(status, content_type, cursor, limit)
    return DocumentPageOut(
        items=[DocumentSummary(
            **{k: getattr(d, k) for k in DocumentSummary.model_fields if k != "has_review_findings"},
            has_review_findings=bool((d.latest_review or {}).get("findings")),
        ) for d in items],
        next_cursor=next_cursor,
    )


@router.get("/{document_id}", response_model=DocumentOut, summary="6. Obtención de documento individual",
            responses={404: {"model": ErrorOut}})
def get_document(document_id: str, service: Service):
    return _out(service.get(document_id))


@router.put(
    "/{document_id}", response_model=DocumentUpdated, summary="7. Edición de lienzo y metadatos",
    responses={202: {"model": DocumentUpdated, "description": "Publicado editable; el pipeline sigue en proceso"},
               404: {"model": ErrorOut},
               409: {"model": ErrorOut, "description": "ARCHIVADO, o PUBLICADO sin edición permitida"},
               422: {"model": ErrorOut, "description": "Metadatos incumplen el contrato congelado"}},
)
async def update_document(document_id: str, body: DocumentUpdate, service: Service):
    outcome = await service.update(document_id, body.model_dump(mode="json"))
    d = outcome.document
    payload = DocumentUpdated(document_id=d.document_id, status=d.status, updated_at=d.updated_at,
                              recompilation_triggered=outcome.recompilation_triggered)
    return JSONResponse(status_code=202 if outcome.accepted else 200, content=payload.model_dump(mode="json"))


@router.post(
    "/{document_id}/submit-review", response_model=ReviewSubmitted,
    summary="9. Solicitud de auditoría al Agente Experto",
    responses={202: {"model": ReviewSubmitted, "description": "El dictamen llegará por callback"},
               404: {"model": ErrorOut},
               409: {"model": ErrorOut, "description": "status distinto de BORRADOR"},
               422: {"model": ErrorOut, "description": "canvas_blocks sin contenido textual"}},
)
async def submit_review(document_id: str, service: Service,
                        idem: Annotated[IdempotencyContext, Depends(idempotent_1h)],
                        settings: Annotated[Settings, Depends(get_settings)]):
    callback = f"{settings.public_base_url.rstrip('/')}/api/v1/documents/{document_id}/review-report"
    outcome = await service.submit_review(document_id, callback)
    d = outcome.document
    payload = ReviewSubmitted(document_id=d.document_id, status=d.status, latest_review=d.latest_review)
    return idem.respond(202 if outcome.accepted else 200, payload)


@router.post(
    "/{document_id}/review-report", response_model=ReviewReportAck,
    summary="10. Recepción de dictamen del Agente Experto (callback)",
    responses={404: {"model": ErrorOut},
               409: {"model": ErrorOut, "description": "El documento no está EN_REVISION"}},
)
def receive_review_report(document_id: str, body: ReviewReportIn, service: Service, idem: Idem24):
    report = body.model_dump(mode="json")
    report["audited_at"] = body.audited_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    document = service.receive_review_report(document_id, report)
    return idem.respond(200, ReviewReportAck(document_id=document.document_id, status=document.status,
                                             report_id=body.report_id, updated_at=document.updated_at))


@router.post(
    "/{document_id}/publish", response_model=Published,
    summary="11. Publicación de documento y disparo a pipeline estático",
    responses={202: {"model": Published, "description": "El pipeline excedió el umbral; sigue en segundo plano"},
               404: {"model": ErrorOut},
               409: {"model": ErrorOut, "description": "Estado inválido u observaciones sin confirmar"},
               422: {"model": ErrorOut, "description": "metadata_values no cumple el 100 % de obligatorios"}},
)
async def publish_document(document_id: str, service: Service, idem: Idem24, body: PublishIn | None = None):
    outcome = await service.publish(document_id, (body or PublishIn()).override_review_warnings)
    d = outcome.document
    payload = Published(document_id=d.document_id, status=d.status, frozen_template=d.frozen_template,
                        published_at=d.published_at)
    return idem.respond(202 if outcome.accepted else 200, payload)


@router.post(
    "/{document_id}/archive", response_model=StatusChanged, summary="12. Archivado definitivo de publicación",
    responses={404: {"model": ErrorOut}, 409: {"model": ErrorOut, "description": "status != PUBLICADO"}},
)
def archive_document(document_id: str, service: Service, idem: Idem24):
    d = service.archive(document_id)
    return idem.respond(200, StatusChanged(document_id=d.document_id, status=d.status, updated_at=d.updated_at))


@router.delete(
    "/{document_id}", status_code=204, summary="13. Eliminación física de borrador",
    responses={404: {"model": ErrorOut},
               409: {"model": ErrorOut, "description": "PUBLICADO o ARCHIVADO no se pueden borrar"}},
)
def delete_document(document_id: str, service: Service):
    service.delete(document_id)
    return Response(status_code=204)


@router.get(
    "/{document_id}/metrics", response_model=MetricsOut, summary="14. Pasamanos en tiempo real de métricas",
    responses={404: {"model": ErrorOut},
               409: {"model": ErrorOut, "description": "Documento nunca publicado"},
               504: {"model": ErrorOut, "description": "El servicio analítico no respondió en 15 s"}},
)
async def get_metrics(document_id: str, service: Service,
                      date_from: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")] = None,
                      date_to: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")] = None):
    # Sin caché local: cada llamada va a la única fuente de verdad.
    return MetricsOut(**await service.metrics(document_id, date_from, date_to))
