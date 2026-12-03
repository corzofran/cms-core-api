"""Casos de uso de Template (endpoints 1 a 4)."""
from dataclasses import dataclass
from typing import Any

from app.domain.entities import Template
from app.domain.enums import ContentType, DocumentStatus
from app.domain.errors import ConflictError, NotFoundError, UnprocessableError
from app.domain.ids import utc_now_iso, uuid7
from app.domain.ports import DocumentRepository, TemplateRepository


@dataclass
class TemplatePage:
    items: list[Template]
    next_cursor: str | None


@dataclass
class TemplateDeletion:
    deleted_template_id: str
    reassigned_drafts_count: int
    active_fallback_template_id: str


class TemplateService:
    def __init__(self, templates: TemplateRepository, documents: DocumentRepository):
        self.templates = templates
        self.documents = documents

    # 1. POST /templates
    def create(self, data: dict[str, Any]) -> Template:
        if self.templates.get_by_name(data["name"]):
            raise ConflictError("Ya existe una plantilla con ese nombre", code="TEMPLATE_NAME_TAKEN")
        if not data["metadata_contract"]:
            raise UnprocessableError("metadata_contract no puede estar vacío", code="EMPTY_METADATA_CONTRACT")

        is_default = data["is_default"]
        if self.templates.count() == 0:
            # Invariante 2: siempre debe existir exactamente una plantilla por defecto.
            is_default = True

        template = Template(
            template_id=uuid7(),
            name=data["name"],
            target_type=ContentType(data["target_type"]),
            is_default=is_default,
            allow_published_edit=data["allow_published_edit"],
            metadata_contract=data["metadata_contract"],
            layout_structure=data["layout_structure"],
            created_at=utc_now_iso(),
        )
        if is_default:
            self.templates.clear_default()
        self.templates.add(template)
        return template

    # 2. GET /templates
    def list(self, target_type: ContentType | None, cursor: str | None, limit: int) -> TemplatePage:
        rows = self.templates.list(target_type, cursor, limit + 1)
        next_cursor = rows[limit - 1].template_id if len(rows) > limit else None
        return TemplatePage(items=rows[:limit], next_cursor=next_cursor)

    def get(self, template_id: str) -> Template:
        template = self.templates.get(template_id)
        if not template:
            raise NotFoundError("La plantilla no existe", code="TEMPLATE_NOT_FOUND")
        return template

    # 3. PUT /templates/{id}
    def update(self, template_id: str, data: dict[str, Any]) -> Template:
        template = self.get(template_id)

        # Atributos inmutables (@): si vienen en el cuerpo y cambian => 409.
        if data.get("target_type") is not None and ContentType(data["target_type"]) != template.target_type:
            raise ConflictError("target_type es inmutable", code="IMMUTABLE_FIELD",
                                details={"field": "target_type"})
        if data.get("allow_published_edit") is not None and data["allow_published_edit"] != template.allow_published_edit:
            raise ConflictError("allow_published_edit es inmutable", code="IMMUTABLE_FIELD",
                                details={"field": "allow_published_edit"})

        if data["name"] != template.name:
            other = self.templates.get_by_name(data["name"])
            if other and other.template_id != template_id:
                raise ConflictError("Ya existe una plantilla con ese nombre", code="TEMPLATE_NAME_TAKEN")

        if template.is_default and not data["is_default"]:
            # Invariante 2: no se puede quedar el sistema sin plantilla por defecto.
            raise UnprocessableError(
                "Es la única plantilla por defecto; marca otra como is_default=true en su lugar",
                code="DEFAULT_TEMPLATE_REQUIRED",
            )
        if not data["metadata_contract"]:
            raise UnprocessableError("metadata_contract no puede estar vacío", code="EMPTY_METADATA_CONTRACT")

        if data["is_default"] and not template.is_default:
            self.templates.clear_default(except_id=template_id)

        template.name = data["name"]
        template.is_default = data["is_default"]
        template.metadata_contract = data["metadata_contract"]
        template.layout_structure = data["layout_structure"]
        self.templates.save(template)
        return template

    # 4. DELETE /templates/{id}
    def delete(self, template_id: str, fallback_template_id: str | None) -> TemplateDeletion:
        template = self.get(template_id)

        if self.templates.count() <= 1:
            raise ConflictError("No se puede eliminar la última plantilla del sistema",
                                code="LAST_TEMPLATE")

        if fallback_template_id is not None:
            if fallback_template_id == template_id:
                raise UnprocessableError("fallback_template_id no puede ser la misma plantilla",
                                         code="INVALID_FALLBACK")
            fallback = self.templates.get(fallback_template_id)
            if not fallback:
                raise UnprocessableError("fallback_template_id no existe", code="FALLBACK_NOT_FOUND")
            if fallback.target_type != template.target_type:
                raise UnprocessableError("fallback_template_id debe tener el mismo target_type",
                                         code="FALLBACK_TYPE_MISMATCH")
        else:
            # Reasignación automática: la plantilla disponible más reciente,
            # preferentemente del mismo target_type para no romper la regla content_type == target_type.
            fallback = (self.templates.most_recent(template_id, template.target_type)
                        or self.templates.most_recent(template_id))

        reassigned = self.documents.reassign_template(
            template_id, fallback.template_id,
            [DocumentStatus.BORRADOR, DocumentStatus.EN_REVISION],
        )

        if template.is_default:
            # Invariante 2: la bandera se transfiere a la plantilla de respaldo.
            fallback.is_default = True
            self.templates.save(fallback)

        # Los documentos PUBLICADO/ARCHIVADO no se tocan: viven de su frozen_template.
        self.templates.delete(template_id)
        return TemplateDeletion(template_id, reassigned, fallback.template_id)
