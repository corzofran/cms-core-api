"""Conexión a la base de datos (SQLite por defecto, compatible con PostgreSQL)."""
from collections.abc import Iterator

from sqlalchemy import JSON, Boolean, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker


class Base(DeclarativeBase):
    pass


class TemplateRow(Base):
    __tablename__ = "templates"

    template_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    target_type: Mapped[str] = mapped_column(String(20), index=True)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    allow_published_edit: Mapped[bool] = mapped_column(Boolean)
    metadata_contract: Mapped[list] = mapped_column(JSON)
    layout_structure: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String(20))


class DocumentRow(Base):
    __tablename__ = "documents"

    document_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    slug: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(200))
    content_type: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), index=True)
    # Sin llave foránea a propósito: un documento PUBLICADO sobrevive al borrado de su plantilla
    # gracias a frozen_template (Invariante 4).
    template_id: Mapped[str] = mapped_column(String(36), index=True)
    frozen_template: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    metadata_values: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    canvas_blocks: Mapped[list] = mapped_column(JSON)
    latest_review: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[str] = mapped_column(String(20))
    published_at: Mapped[str | None] = mapped_column(String(20), nullable=True)


class IdempotencyRow(Base):
    __tablename__ = "idempotency_keys"

    key: Mapped[str] = mapped_column(String(255), primary_key=True)
    scope: Mapped[str] = mapped_column(String(255), primary_key=True)   # método + ruta
    fingerprint: Mapped[str] = mapped_column(String(64))                # hash del cuerpo
    status_code: Mapped[int]
    body: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    expires_at: Mapped[float]


class Database:
    def __init__(self, url: str):
        connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
        self.engine = create_engine(url, connect_args=connect_args)
        self.session_factory = sessionmaker(self.engine, expire_on_commit=False)

    def create_all(self) -> None:
        Base.metadata.create_all(self.engine)

    def session(self) -> Iterator[Session]:
        """Una sesión (unidad de trabajo) por petición: commit si todo sale bien, rollback si no."""
        session = self.session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
