"""Inyección de dependencias: arma los servicios de negocio con su infraestructura."""
import hashlib
import secrets
from collections.abc import Iterator
from typing import Annotated, Any

from fastapi import Depends, Header, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.errors import ApiError, ReplayResponse
from app.config import Settings, get_settings
from app.domain.document_service import DocumentService
from app.domain.errors import UnprocessableError
from app.domain.template_service import TemplateService
from app.infrastructure.idempotency_store import IdempotencyStore
from app.infrastructure.neighbors import Neighbors
from app.infrastructure.repositories import SqlDocumentRepository, SqlTemplateRepository


def get_session(request: Request) -> Iterator[Session]:
    yield from request.app.state.db.session()


def get_neighbors(request: Request) -> Neighbors:
    return request.app.state.neighbors


SessionDep = Annotated[Session, Depends(get_session)]


def get_template_service(session: SessionDep) -> TemplateService:
    return TemplateService(SqlTemplateRepository(session), SqlDocumentRepository(session))


def get_document_service(session: SessionDep,
                         neighbors: Annotated[Neighbors, Depends(get_neighbors)]) -> DocumentService:
    return DocumentService(
        SqlDocumentRepository(session), SqlTemplateRepository(session),
        neighbors.review_agent, neighbors.pipeline, neighbors.preview, neighbors.analytics,
    )


def require_api_key(settings: Annotated[Settings, Depends(get_settings)],
                    x_api_key: Annotated[str | None, Header()] = None) -> None:
    """Si API_KEY está configurada, todas las rutas exigen la cabecera X-API-Key."""
    if settings.api_key and not (x_api_key and secrets.compare_digest(x_api_key, settings.api_key)):
        raise ApiError(401, "UNAUTHORIZED", "X-API-Key ausente o inválida")


# ------------------------- Idempotencia -------------------------
class IdempotencyContext:
    def __init__(self, store: IdempotencyStore, key: str, scope: str, fingerprint: str, ttl: int):
        self.store, self.key, self.scope, self.fingerprint, self.ttl = store, key, scope, fingerprint, ttl

    def respond(self, status_code: int, payload: Any) -> JSONResponse:
        """Guarda la respuesta para repetirla si llega la misma clave, y la devuelve."""
        body = jsonable_encoder(payload)
        self.store.save(self.key, self.scope, self.fingerprint, status_code, body, self.ttl)
        return JSONResponse(status_code=status_code, content=body)


class Idempotent:
    """Dependencia: exige Idempotency-Key y repite la respuesta original dentro de la ventana."""

    def __init__(self, hours: int):
        self.ttl = hours * 3600

    async def __call__(
        self,
        request: Request,
        session: SessionDep,
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", max_length=255)] = None,
    ) -> IdempotencyContext:
        if not idempotency_key:
            raise ApiError(400, "IDEMPOTENCY_KEY_REQUIRED", "Esta operación exige la cabecera Idempotency-Key")

        body = await request.body()
        fingerprint = hashlib.sha256(body).hexdigest()
        scope = f"{request.method} {request.url.path}"
        store = IdempotencyStore(session)

        stored = store.find(idempotency_key, scope)
        if stored:
            if stored.fingerprint != fingerprint:
                raise UnprocessableError("La Idempotency-Key ya se usó con un cuerpo distinto",
                                         code="IDEMPOTENCY_KEY_REUSED")
            raise ReplayResponse(stored.status_code, stored.body)
        return IdempotencyContext(store, idempotency_key, scope, fingerprint, self.ttl)


idempotent_24h = Idempotent(24)
idempotent_1h = Idempotent(1)
