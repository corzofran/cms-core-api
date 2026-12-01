"""Endpoints 1 a 4: plantillas."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import IdempotencyContext, get_template_service, idempotent_24h
from app.api.schemas import (
    UUID7_PATTERN,
    ErrorOut,
    TemplateCreate,
    TemplateCreated,
    TemplateDeleted,
    TemplateOut,
    TemplatePageOut,
    TemplateUpdate,
    TemplateUpdated,
)
from app.domain.enums import ContentType
from app.domain.template_service import TemplateService

router = APIRouter(prefix="/templates", tags=["Plantillas"])
Service = Annotated[TemplateService, Depends(get_template_service)]


@router.post(
    "", status_code=201, response_model=TemplateCreated,
    summary="1. Creación de plantilla",
    responses={409: {"model": ErrorOut, "description": "name ya existe"},
               422: {"model": ErrorOut, "description": "metadata_contract vacío"}},
)
def create_template(body: TemplateCreate, service: Service,
                    idem: Annotated[IdempotencyContext, Depends(idempotent_24h)]):
    template = service.create(body.model_dump(mode="json"))
    return idem.respond(201, TemplateCreated(**template.__dict__))


@router.get("", response_model=TemplatePageOut, summary="2. Consulta y listado de plantillas")
def list_templates(
    service: Service,
    target_type: ContentType | None = None,
    cursor: Annotated[str | None, Query(pattern=UUID7_PATTERN)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    page = service.list(target_type, cursor, limit)
    return TemplatePageOut(items=[TemplateOut(**t.__dict__) for t in page.items], next_cursor=page.next_cursor)


@router.put(
    "/{template_id}", response_model=TemplateUpdated,
    summary="3. Actualización de plantilla",
    responses={404: {"model": ErrorOut},
               409: {"model": ErrorOut, "description": "Intento de cambiar target_type o allow_published_edit"},
               422: {"model": ErrorOut, "description": "Quitar is_default a la única plantilla por defecto"}},
)
def update_template(template_id: str, body: TemplateUpdate, service: Service):
    template = service.update(template_id, body.model_dump(mode="json"))
    return TemplateUpdated(**{k: v for k, v in template.__dict__.items() if k in TemplateUpdated.model_fields})


@router.delete(
    "/{template_id}", response_model=TemplateDeleted,
    summary="4. Eliminación de plantilla con reasignación híbrida",
    responses={404: {"model": ErrorOut},
               409: {"model": ErrorOut, "description": "Es la última plantilla del sistema"},
               422: {"model": ErrorOut, "description": "fallback_template_id no existe"}},
)
def delete_template(template_id: str, service: Service,
                    fallback_template_id: Annotated[str | None, Query(pattern=UUID7_PATTERN)] = None):
    result = service.delete(template_id, fallback_template_id)
    return TemplateDeleted(**result.__dict__)
