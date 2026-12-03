"""Contratos HTTP (Entra / Sale) de la especificación, validados con Pydantic."""
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import BlockType, ContentType, DocumentStatus, ExpectedType, LifecycleStage

UUID7_PATTERN = r"^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ------------------------- Template -------------------------
class MetadataRule(Strict):
    field_key: str = Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=60, examples=["reading_time"])
    expected_type: ExpectedType
    is_required: bool


class TemplateCreate(Strict):
    name: str = Field(min_length=3, max_length=80, examples=["Plantilla CV Ejecutivo Modular"])
    target_type: ContentType
    is_default: bool
    allow_published_edit: bool
    metadata_contract: list[MetadataRule]
    layout_structure: dict[str, Any] = Field(examples=[{"regions": ["header", "main_canvas", "footer"]}])


class TemplateUpdate(Strict):
    name: str = Field(min_length=3, max_length=80)
    is_default: bool
    metadata_contract: list[MetadataRule]
    layout_structure: dict[str, Any]
    # Inmutables (@): se aceptan solo para poder responder 409 si alguien intenta cambiarlos.
    target_type: ContentType | None = None
    allow_published_edit: bool | None = None


class TemplateCreated(BaseModel):
    template_id: str
    name: str
    target_type: ContentType
    is_default: bool
    allow_published_edit: bool
    created_at: str


class TemplateOut(BaseModel):
    template_id: str
    name: str
    target_type: ContentType
    is_default: bool
    allow_published_edit: bool
    metadata_contract: list[dict[str, Any]]
    layout_structure: dict[str, Any]


class TemplatePageOut(BaseModel):
    items: list[TemplateOut]
    next_cursor: str | None = None


class TemplateUpdated(BaseModel):
    template_id: str
    name: str
    is_default: bool
    metadata_contract: list[dict[str, Any]]
    layout_structure: dict[str, Any]


class TemplateDeleted(BaseModel):
    deleted_template_id: str
    reassigned_drafts_count: int
    active_fallback_template_id: str


# ------------------------- Document -------------------------
class CanvasBlockIn(Strict):
    block_id: str | None = Field(default=None, pattern=UUID7_PATTERN,
                                 description="Solo para bloques existentes; los nuevos lo reciben del sistema")
    block_type: BlockType
    order_index: int = Field(ge=1)
    content_payload: dict[str, Any] = Field(examples=[{"text": "Introducción al tema"}])
    style_config: dict[str, Any] | None = None


class DocumentCreate(Strict):
    title: str = Field(min_length=5, max_length=150)
    slug: str = Field(min_length=3, max_length=120, pattern=SLUG_PATTERN)
    content_type: ContentType
    template_id: str = Field(pattern=UUID7_PATTERN)
    metadata_values: dict[str, Any] | None = None
    canvas_blocks: list[CanvasBlockIn] = Field(min_length=1)


class DocumentUpdate(Strict):
    title: str = Field(min_length=5, max_length=150)
    slug: str = Field(min_length=3, max_length=120, pattern=SLUG_PATTERN)
    template_id: str | None = Field(default=None, pattern=UUID7_PATTERN)
    metadata_values: dict[str, Any] | None = None
    canvas_blocks: list[CanvasBlockIn] = Field(min_length=1)


class DocumentCreated(BaseModel):
    document_id: str
    status: DocumentStatus
    slug: str
    template_id: str
    updated_at: str


class DocumentOut(BaseModel):
    document_id: str
    title: str
    slug: str
    content_type: ContentType
    status: DocumentStatus
    template_id: str
    frozen_template: dict[str, Any] | None = None
    metadata_values: dict[str, Any] | None = None
    canvas_blocks: list[dict[str, Any]]
    latest_review: dict[str, Any] | None = None
    updated_at: str
    published_at: str | None = None


class DocumentSummary(BaseModel):
    document_id: str
    title: str
    slug: str
    content_type: ContentType
    status: DocumentStatus
    template_id: str
    has_review_findings: bool
    updated_at: str
    published_at: str | None = None


class DocumentPageOut(BaseModel):
    items: list[DocumentSummary]
    next_cursor: str | None = None


class DocumentUpdated(BaseModel):
    document_id: str
    status: DocumentStatus
    updated_at: str
    recompilation_triggered: bool


class ReviewSubmitted(BaseModel):
    document_id: str
    status: DocumentStatus
    latest_review: dict[str, Any] | None = None


class Finding(BaseModel):
    model_config = ConfigDict(extra="allow")   # el agente puede agregar categoría, sugerencia, etc.

    issue: str = Field(min_length=1, max_length=500)
    line: int | None = Field(default=None, ge=1)
    block_id: str | None = None


class ReviewReportIn(Strict):
    report_id: str = Field(pattern=UUID7_PATTERN)
    findings: list[Finding]
    audited_at: datetime


class ReviewReportAck(BaseModel):
    document_id: str
    status: DocumentStatus
    report_id: str
    updated_at: str


class PublishIn(Strict):
    override_review_warnings: bool = False


class Published(BaseModel):
    document_id: str
    status: DocumentStatus
    frozen_template: dict[str, Any]
    published_at: str


class StatusChanged(BaseModel):
    document_id: str
    status: DocumentStatus
    updated_at: str


class MetricsOut(BaseModel):
    document_id: str
    metric_reference_id: str
    views_total: int = Field(ge=0)
    unique_visitors: int = Field(ge=0)
    avg_dwell_time_sec: int = Field(ge=0)
    bounce_rate_bp: int = Field(ge=0, le=10000, description="Puntos base: 3450 = 34.50 %")
    conversion_rate_bp: int = Field(ge=0, le=10000)
    ad_impressions: int = Field(ge=0)
    post_lifecycle_stage: LifecycleStage


class MetricsQuery(BaseModel):
    date_from: date | None = None
    date_to: date | None = None


class ErrorBody(BaseModel):
    code: str
    message: str
    details: Any = None


class ErrorOut(BaseModel):
    error: ErrorBody
