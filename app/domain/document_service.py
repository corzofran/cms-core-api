"""Casos de uso de Document (endpoints 5 a 14)."""
from __future__ import annotations

import copy
import logging
from dataclasses import dataclass
from typing import Any

from app.domain.entities import Document, Template
from app.domain.enums import ContentType, DocumentStatus
from app.domain.errors import ConflictError, NeighborTimeoutError, NotFoundError, UnprocessableError
from app.domain.ids import utc_now_iso, uuid7
from app.domain.ports import (
    AnalyticsPort,
    DocumentRepository,
    NeighborTimeout,
    PreviewServerPort,
    ReviewAgentPort,
    StaticPipelinePort,
    TemplateRepository,
)
from app.domain.rules import has_textual_content, normalize_blocks, validate_metadata

log = logging.getLogger(__name__)

S = DocumentStatus


@dataclass
class Outcome:
    """Resultado de una operación que puede terminar síncrona (200) o diferida (202)."""

    document: Document
    accepted: bool = False            # True => responder 202
    recompilation_triggered: bool = False


class DocumentService:
    def __init__(
        self,
        documents: DocumentRepository,
        templates: TemplateRepository,
        review_agent: ReviewAgentPort,
        pipeline: StaticPipelinePort,
        preview: PreviewServerPort,
        analytics: AnalyticsPort,
    ):
        self.documents = documents
        self.templates = templates
        self.review_agent = review_agent
        self.pipeline = pipeline
        self.preview = preview
        self.analytics = analytics

    # ---------- utilidades ----------
    def get(self, document_id: str) -> Document:
        document = self.documents.get(document_id)
        if not document:
            raise NotFoundError("El documento no existe", code="DOCUMENT_NOT_FOUND")
        return document

    def _template_for(self, template_id: str, content_type: ContentType) -> Template:
        template = self.templates.get(template_id)
        if not template:
            raise UnprocessableError("template_id no existe", code="TEMPLATE_NOT_FOUND")
        if template.target_type != content_type:
            raise UnprocessableError(
                "El target_type de la plantilla no coincide con el content_type del documento",
                code="TEMPLATE_TYPE_MISMATCH",
                details={"target_type": template.target_type.value, "content_type": content_type.value},
            )
        return template

    def _ensure_slug_free(self, slug: str, document_id: str | None = None) -> None:
        other = self.documents.get_by_slug(slug)
        if other and other.document_id != document_id:
            raise ConflictError("El slug ya está registrado", code="SLUG_TAKEN")

    @staticmethod
    def _ensure_editable(document: Document) -> None:
        if document.status == S.ARCHIVADO:
            raise ConflictError("Un documento ARCHIVADO no es editable", code="DOCUMENT_ARCHIVED")
        if document.status == S.PUBLICADO and not document.is_editable:
            raise ConflictError(
                "La plantilla congelada no permite editar después de publicar",
                code="PUBLISHED_EDIT_NOT_ALLOWED",
            )

    async def _notify_pipeline(self, document: Document, reason: str) -> bool:
        """True si el pipeline confirmó a tiempo; False si se excedió el umbral (=> 202)."""
        try:
            await self.pipeline.trigger_build(document, reason)
            return True
        except NeighborTimeout:
            log.warning("Pipeline estático excedió el umbral; se responde 202 (%s)", document.document_id)
            return False

    # ---------- 15. GET /documents (extensión para la consola) ----------
    def list(self, status: DocumentStatus | None, content_type: ContentType | None,
             cursor: str | None, limit: int) -> tuple[list[Document], str | None]:
        rows = self.documents.list(status, content_type, cursor, limit + 1)
        next_cursor = rows[limit - 1].document_id if len(rows) > limit else None
        return rows[:limit], next_cursor

    # ---------- 5. POST /documents ----------
    def create(self, data: dict[str, Any]) -> Document:
        content_type = ContentType(data["content_type"])
        self._ensure_slug_free(data["slug"])
        template = self._template_for(data["template_id"], content_type)
        validate_metadata(data.get("metadata_values"), template.metadata_contract, require_all=False)

        document = Document(
            document_id=uuid7(),
            slug=data["slug"],
            title=data["title"],
            content_type=content_type,
            status=S.BORRADOR,
            template_id=template.template_id,
            metadata_values=data.get("metadata_values"),
            canvas_blocks=normalize_blocks(data["canvas_blocks"]),
            updated_at=utc_now_iso(),
        )
        self.documents.add(document)
        return document

    # ---------- 7. PUT /documents/{id} ----------
    async def update(self, document_id: str, data: dict[str, Any]) -> Outcome:
        document = self.get(document_id)
        self._ensure_editable(document)
        self._ensure_slug_free(data["slug"], document_id)

        if document.status == S.PUBLICADO:
            # Invariante 4: el documento ya está desacoplado de la plantilla original.
            if data.get("template_id") and data["template_id"] != document.template_id:
                raise ConflictError("No se puede cambiar la plantilla de un documento PUBLICADO",
                                    code="TEMPLATE_FROZEN")
            contract = document.frozen_template["metadata_contract"]
            validate_metadata(data.get("metadata_values"), contract, require_all=True)
        else:
            template_id = data.get("template_id") or document.template_id
            template = self._template_for(template_id, document.content_type)
            validate_metadata(data.get("metadata_values"), template.metadata_contract, require_all=False)
            document.template_id = template.template_id

        existing_ids = {b["block_id"] for b in document.canvas_blocks}
        document.title = data["title"]
        document.slug = data["slug"]
        document.metadata_values = data.get("metadata_values")
        document.canvas_blocks = normalize_blocks(data["canvas_blocks"], existing_ids)
        document.updated_at = utc_now_iso()

        if document.status == S.EN_REVISION:
            # Invariante 6: editar para corregir hallazgos regresa el documento a BORRADOR.
            document.status = S.BORRADOR

        self.documents.save(document)

        if document.status == S.PUBLICADO:
            # Invariante 5: publicado editable => re-disparo al pipeline estático.
            confirmed = await self._notify_pipeline(document, "PUBLISHED_EDIT")
            return Outcome(document, accepted=not confirmed, recompilation_triggered=True)
        return Outcome(document)

    # ---------- 9. POST /documents/{id}/submit-review ----------
    async def submit_review(self, document_id: str, callback_url: str) -> Outcome:
        document = self.get(document_id)
        if document.status != S.BORRADOR:
            raise ConflictError("Solo un documento en BORRADOR puede enviarse a revisión",
                                code="INVALID_STATUS_FOR_REVIEW")
        if not has_textual_content(document.canvas_blocks):
            raise UnprocessableError("canvas_blocks no tiene contenido textual para auditar",
                                     code="NO_TEXT_CONTENT")

        document.status = S.EN_REVISION
        document.latest_review = None
        document.updated_at = utc_now_iso()
        self.documents.save(document)

        try:
            report = await self.review_agent.request_review(document, callback_url)
        except NeighborTimeout:
            log.warning("Agente experto en arranque en frío; el dictamen llegará por callback")
            return Outcome(document, accepted=True)

        if report is None:
            return Outcome(document, accepted=True)
        self._store_report(document, report)
        return Outcome(document)

    def _store_report(self, document: Document, report: dict[str, Any]) -> None:
        document.latest_review = {
            "report_id": report["report_id"],
            "findings": report.get("findings", []),
            "audited_at": report["audited_at"],
        }
        document.updated_at = utc_now_iso()
        self.documents.save(document)

    # ---------- 10. POST /documents/{id}/review-report ----------
    def receive_review_report(self, document_id: str, report: dict[str, Any]) -> Document:
        document = self.get(document_id)
        if document.status != S.EN_REVISION:
            raise ConflictError("El documento no se encuentra EN_REVISION", code="NOT_IN_REVIEW")
        self._store_report(document, report)
        return document

    # ---------- 11. POST /documents/{id}/publish ----------
    async def publish(self, document_id: str, override_review_warnings: bool) -> Outcome:
        document = self.get(document_id)
        if document.status not in (S.BORRADOR, S.EN_REVISION):
            raise ConflictError("Solo se publica desde BORRADOR o EN_REVISION",
                                code="INVALID_STATUS_FOR_PUBLISH")

        template = self.templates.get(document.template_id)
        if not template:
            raise UnprocessableError("La plantilla del documento ya no existe", code="TEMPLATE_NOT_FOUND")
        validate_metadata(document.metadata_values, template.metadata_contract, require_all=True)

        findings = (document.latest_review or {}).get("findings") or []
        if findings and not override_review_warnings:
            # Invariante 6: se puede publicar con observaciones, pero el autor debe confirmarlo.
            raise ConflictError(
                "El dictamen tiene observaciones; envía override_review_warnings=true para publicar",
                code="REVIEW_WARNINGS_NOT_CONFIRMED",
                details={"findings_count": len(findings)},
            )

        now = utc_now_iso()
        document.frozen_template = copy.deepcopy(template.snapshot())   # Invariante 4
        document.status = S.PUBLICADO
        document.published_at = now
        document.updated_at = now
        self.documents.save(document)

        confirmed = await self._notify_pipeline(document, "PUBLISHED")
        return Outcome(document, accepted=not confirmed, recompilation_triggered=True)

    # ---------- 12. POST /documents/{id}/archive ----------
    def archive(self, document_id: str) -> Document:
        document = self.get(document_id)
        if document.status != S.PUBLICADO:
            raise ConflictError(
                "Solo se archivan documentos PUBLICADO (los borradores se eliminan con DELETE)",
                code="INVALID_STATUS_FOR_ARCHIVE",
            )
        document.status = S.ARCHIVADO
        document.updated_at = utc_now_iso()
        self.documents.save(document)
        return document

    # ---------- 13. DELETE /documents/{id} ----------
    def delete(self, document_id: str) -> None:
        document = self.get(document_id)
        if document.status in (S.PUBLICADO, S.ARCHIVADO):
            # Invariante 3: prohibición absoluta de borrado físico de publicaciones.
            raise ConflictError("No se puede eliminar un documento PUBLICADO o ARCHIVADO",
                                code="DELETE_FORBIDDEN")
        self.documents.delete(document_id)

    # ---------- 14. GET /documents/{id}/metrics ----------
    async def metrics(self, document_id: str, date_from: str | None, date_to: str | None) -> dict[str, Any]:
        document = self.get(document_id)
        if document.status in (S.BORRADOR, S.EN_REVISION):
            raise ConflictError("Solo los documentos publicados tienen rastreo analítico",
                                code="NOT_PUBLISHED")
        if date_from and date_to and date_from > date_to:
            raise UnprocessableError("date_from no puede ser posterior a date_to", code="INVALID_RANGE")
        try:
            data = await self.analytics.get_metrics(document_id, date_from, date_to)
        except NeighborTimeout as exc:
            raise NeighborTimeoutError("El servicio analítico no respondió a tiempo",
                                       code="ANALYTICS_TIMEOUT") from exc
        return {"document_id": document_id, **data}

    # ---------- 8. WebSocket live-preview ----------
    def open_preview(self, document_id: str) -> Document:
        """Valida las reglas del endpoint 8 antes de abrir el canal. Devuelve una copia de trabajo."""
        document = self.get(document_id)
        self._ensure_editable(document)
        return copy.deepcopy(document)

    async def apply_preview_delta(self, session_id: str, working_copy: Document,
                                  delta_blocks: list[dict[str, Any]],
                                  delta_metadata: dict[str, Any] | None) -> dict[str, Any]:
        """Aplica un delta a la copia de trabajo (no se persiste) y pide el render al vecino.

        Formato del delta: cada bloque con block_id existente lo reemplaza; sin block_id se agrega;
        con "deleted": true se elimina. Persistir es responsabilidad de PUT /documents/{id}.
        """
        blocks = {b["block_id"]: b for b in working_copy.canvas_blocks}
        for delta in delta_blocks:
            block_id = delta.get("block_id")
            if delta.get("deleted"):
                blocks.pop(block_id, None)
                continue
            if not block_id:
                block_id = uuid7()
            blocks[block_id] = {**blocks.get(block_id, {}), **delta, "block_id": block_id}

        working_copy.canvas_blocks = sorted(blocks.values(), key=lambda b: b.get("order_index", 0))
        if delta_metadata:
            working_copy.metadata_values = {**(working_copy.metadata_values or {}), **delta_metadata}

        rendered = await self.preview.render(session_id, working_copy)
        return {
            "session_id": session_id,
            "rendered_preview_payload": rendered,
            "sync_timestamp": utc_now_iso(),
        }
