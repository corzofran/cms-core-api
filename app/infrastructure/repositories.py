"""Implementación de los repositorios con SQLAlchemy (traducción fila <-> entidad)."""
from __future__ import annotations

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.domain.entities import Document, Template
from app.domain.enums import ContentType, DocumentStatus
from app.infrastructure.database import DocumentRow, TemplateRow


def _to_template(row: TemplateRow) -> Template:
    return Template(
        template_id=row.template_id,
        name=row.name,
        target_type=ContentType(row.target_type),
        is_default=row.is_default,
        allow_published_edit=row.allow_published_edit,
        metadata_contract=row.metadata_contract,
        layout_structure=row.layout_structure,
        created_at=row.created_at,
    )


def _to_document(row: DocumentRow) -> Document:
    return Document(
        document_id=row.document_id,
        slug=row.slug,
        title=row.title,
        content_type=ContentType(row.content_type),
        status=DocumentStatus(row.status),
        template_id=row.template_id,
        frozen_template=row.frozen_template,
        metadata_values=row.metadata_values,
        canvas_blocks=row.canvas_blocks,
        latest_review=row.latest_review,
        updated_at=row.updated_at,
        published_at=row.published_at,
    )


class SqlTemplateRepository:
    def __init__(self, session: Session):
        self.session = session

    def get(self, template_id: str) -> Template | None:
        row = self.session.get(TemplateRow, template_id)
        return _to_template(row) if row else None

    def get_by_name(self, name: str) -> Template | None:
        row = self.session.scalar(select(TemplateRow).where(TemplateRow.name == name))
        return _to_template(row) if row else None

    def count(self) -> int:
        return self.session.scalar(select(func.count()).select_from(TemplateRow)) or 0

    def list(self, target_type: ContentType | None, after_id: str | None, limit: int) -> list[Template]:
        # UUIDv7 es ordenable por tiempo, así que sirve directamente como cursor.
        query = select(TemplateRow).order_by(TemplateRow.template_id).limit(limit)
        if target_type:
            query = query.where(TemplateRow.target_type == target_type.value)
        if after_id:
            query = query.where(TemplateRow.template_id > after_id)
        return [_to_template(r) for r in self.session.scalars(query)]

    def most_recent(self, exclude_id: str, target_type: ContentType | None = None) -> Template | None:
        query = (select(TemplateRow).where(TemplateRow.template_id != exclude_id)
                 .order_by(TemplateRow.template_id.desc()).limit(1))
        if target_type:
            query = query.where(TemplateRow.target_type == target_type.value)
        row = self.session.scalar(query)
        return _to_template(row) if row else None

    def clear_default(self, except_id: str | None = None) -> None:
        stmt = update(TemplateRow).values(is_default=False)
        if except_id:
            stmt = stmt.where(TemplateRow.template_id != except_id)
        self.session.execute(stmt)

    def add(self, template: Template) -> None:
        self.session.add(TemplateRow(**{**template.__dict__, "target_type": template.target_type.value}))
        self.session.flush()

    def save(self, template: Template) -> None:
        row = self.session.get(TemplateRow, template.template_id)
        row.name = template.name
        row.is_default = template.is_default
        row.metadata_contract = template.metadata_contract
        row.layout_structure = template.layout_structure
        self.session.flush()

    def delete(self, template_id: str) -> None:
        row = self.session.get(TemplateRow, template_id)
        self.session.delete(row)
        self.session.flush()


class SqlDocumentRepository:
    def __init__(self, session: Session):
        self.session = session

    def get(self, document_id: str) -> Document | None:
        row = self.session.get(DocumentRow, document_id)
        return _to_document(row) if row else None

    def get_by_slug(self, slug: str) -> Document | None:
        row = self.session.scalar(select(DocumentRow).where(DocumentRow.slug == slug))
        return _to_document(row) if row else None

    def list(self, status: DocumentStatus | None, content_type: ContentType | None,
             before_id: str | None, limit: int) -> list[Document]:
        # Más recientes primero: UUIDv7 descendente; el cursor es el último id recibido.
        query = select(DocumentRow).order_by(DocumentRow.document_id.desc()).limit(limit)
        if status:
            query = query.where(DocumentRow.status == status.value)
        if content_type:
            query = query.where(DocumentRow.content_type == content_type.value)
        if before_id:
            query = query.where(DocumentRow.document_id < before_id)
        return [_to_document(r) for r in self.session.scalars(query)]

    @staticmethod
    def _fields(document: Document) -> dict:
        data = dict(document.__dict__)
        data["content_type"] = document.content_type.value
        data["status"] = document.status.value
        return data

    def add(self, document: Document) -> None:
        self.session.add(DocumentRow(**self._fields(document)))
        self.session.flush()

    def save(self, document: Document) -> None:
        row = self.session.get(DocumentRow, document.document_id)
        for key, value in self._fields(document).items():
            setattr(row, key, value)
        self.session.flush()

    def delete(self, document_id: str) -> None:
        row = self.session.get(DocumentRow, document_id)
        self.session.delete(row)
        self.session.flush()

    def reassign_template(self, from_template_id: str, to_template_id: str,
                          statuses: list[DocumentStatus]) -> int:
        result = self.session.execute(
            update(DocumentRow)
            .where(DocumentRow.template_id == from_template_id)
            .where(DocumentRow.status.in_([s.value for s in statuses]))
            .values(template_id=to_template_id)
        )
        self.session.flush()
        return result.rowcount or 0
