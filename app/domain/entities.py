"""Entidades del dominio (Paso 3: Modelado de Datos).

Son objetos puros de Python: no saben nada de HTTP ni de la base de datos.
"""
from dataclasses import dataclass
from typing import Any

from app.domain.enums import ContentType, DocumentStatus


@dataclass
class Template:
    template_id: str
    name: str
    target_type: ContentType            # @ inmutable
    is_default: bool
    allow_published_edit: bool          # @ inmutable
    metadata_contract: list[dict[str, Any]]
    layout_structure: dict[str, Any]
    created_at: str                     # @ inmutable

    def snapshot(self) -> dict[str, Any]:
        """Copia que se congela en el documento al publicar (Invariante 4 de Document)."""
        return {
            "source_template_id": self.template_id,
            "layout_structure": self.layout_structure,
            "metadata_contract": self.metadata_contract,
            "allow_published_edit": self.allow_published_edit,
        }


@dataclass
class Document:
    document_id: str
    slug: str
    title: str
    content_type: ContentType           # @ inmutable
    status: DocumentStatus
    template_id: str
    canvas_blocks: list[dict[str, Any]]
    updated_at: str
    metadata_values: dict[str, Any] | None = None
    frozen_template: dict[str, Any] | None = None
    latest_review: dict[str, Any] | None = None
    published_at: str | None = None

    @property
    def is_editable(self) -> bool:
        """Invariantes 2 y 5: ARCHIVADO nunca; PUBLICADO solo si la plantilla congelada lo permite."""
        if self.status == DocumentStatus.ARCHIVADO:
            return False
        if self.status == DocumentStatus.PUBLICADO:
            return bool((self.frozen_template or {}).get("allow_published_edit"))
        return True
