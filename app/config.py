"""Configuración leída de variables de entorno (o de un archivo .env)."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "cms-core-api"
    database_url: str = "sqlite:///./cms.db"
    # Llave para la cabecera X-API-Key. Vacía = sin autenticación (modo desarrollo).
    api_key: str = ""
    # URL pública de esta API; se usa para construir el callback del Agente Experto.
    public_base_url: str = "http://localhost:8000"

    # Servicios vecinos. Si la URL está vacía se usa un simulador local (modo mock).
    review_agent_url: str = ""
    static_pipeline_url: str = ""
    preview_server_url: str = ""
    analytics_url: str = ""

    # Umbrales de tiempo (segundos). La especificación fija 10 s por petición y 15 s en métricas;
    # se deja margen para responder 202 antes del límite.
    review_agent_timeout: float = 8.0
    static_pipeline_timeout: float = 8.0
    preview_timeout: float = 5.0
    analytics_timeout: float = 15.0
    heartbeat_seconds: float = 30.0

    # Solo para simular arranque en frío de los vecinos en modo mock (pruebas y demo).
    mock_review_agent_delay: float = 0.0
    mock_pipeline_delay: float = 0.0
    mock_analytics_delay: float = 0.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
