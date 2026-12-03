"""Puertos: contratos que la capa de Negocio exige a la capa de Infraestructura.

El negocio depende de estas interfaces, no de SQLAlchemy ni de httpx.
"""
from __future__ import annotations

from typing import Any, Protocol

from app.domain.entities import Document, Template
from app.domain.enums import ContentType, DocumentStatus


class TemplateRepository(Protocol):
    def get(self, template_id: str) -> Template | None: ...
    def get_by_name(self, name: str) -> Template | None: ...
    def count(self) -> int: ...
    def list(self, target_type: ContentType | None, after_id: str | None, limit: int) -> list[Template]: ...
    def most_recent(self, exclude_id: str, target_type: ContentType | None = None) -> Template | None: ...
    def clear_default(self, except_id: str | None = None) -> None: ...
    def add(self, template: Template) -> None: ...
    def save(self, template: Template) -> None: ...
    def delete(self, template_id: str) -> None: ...


class DocumentRepository(Protocol):
    def get(self, document_id: str) -> Document | None: ...
    def get_by_slug(self, slug: str) -> Document | None: ...
    def list(self, status: DocumentStatus | None, content_type: ContentType | None,
             before_id: str | None, limit: int) -> list[Document]: ...
    def add(self, document: Document) -> None: ...
    def save(self, document: Document) -> None: ...
    def delete(self, document_id: str) -> None: ...
    def reassign_template(self, from_template_id: str, to_template_id: str,
                          statuses: list[DocumentStatus]) -> int: ...


class NeighborTimeout(Exception):
    """Un vecino no respondió dentro del umbral de tiempo."""


class ReviewAgentPort(Protocol):
    async def request_review(self, document: Document, callback_url: str) -> dict[str, Any] | None:
        """Devuelve el dictamen si el agente respondió a tiempo; None si lo enviará por callback.

        Lanza NeighborTimeout si excede el umbral.
        """


class StaticPipelinePort(Protocol):
    async def trigger_build(self, document: Document, reason: str) -> None:
        """Notifica al pipeline. Lanza NeighborTimeout si excede el umbral (=> 202)."""


class PreviewServerPort(Protocol):
    async def render(self, session_id: str, document: Document) -> dict[str, Any]:
        """Pide al servidor de previsualización el render de la copia de trabajo."""


class AnalyticsPort(Protocol):
    async def get_metrics(self, document_id: str, date_from: str | None, date_to: str | None) -> dict[str, Any]:
        """Consulta métricas en la fuente de verdad. Lanza NeighborTimeout si excede 15 s."""
