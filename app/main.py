"""Punto de entrada de la cms-core-api.

Ejecutar:  python -m uvicorn app.main:app --reload
Documentación interactiva:  http://localhost:8000/docs
"""
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.dependencies import require_api_key
from app.api.errors import register_error_handlers
from app.api.v1 import documents, live_preview, templates
from app.config import Settings, get_settings
from app.infrastructure.database import Database
from app.infrastructure.neighbors import Neighbors

DESCRIPTION = """
API de Gestión de Contenido y Orquestación Editorial.

Administra plantillas y documentos (blog técnico, landing y perfil profesional) mediante un lienzo
por bloques. **No sirve contenido al público**: solo lo consume la Consola de Administración y los
servicios vecinos (Agente Experto, Previsualización, Pipeline Estático y Analítica).

Las mutaciones de estado exigen la cabecera `Idempotency-Key`.
"""


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.db = Database(settings.database_url)
        app.state.db.create_all()
        app.state.neighbors = Neighbors(settings)
        yield
        app.state.db.engine.dispose()

    app = FastAPI(title="cms-core-api", version="1.0.0", description=DESCRIPTION, lifespan=lifespan)
    app.state.settings = settings
    app.dependency_overrides[get_settings] = lambda: settings
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
    register_error_handlers(app)

    secured = [Depends(require_api_key)]
    app.include_router(templates.router, prefix="/api/v1", dependencies=secured)
    app.include_router(documents.router, prefix="/api/v1", dependencies=secured)
    app.include_router(live_preview.router, prefix="/api/v1")   # valida la llave dentro del socket

    @app.get("/health", tags=["Salud"])
    def health():
        return {"status": "ok", "service": "cms-core-api"}

    return app


app = create_app()
