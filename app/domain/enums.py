"""Enumeradores del dominio (Paso 4: Diccionario de Tipos de Datos)."""
from enum import Enum


class ContentType(str, Enum):
    """Tipo de documento. Se usa como target_type en Template y content_type en Document."""

    DEV_BLOG = "DEV_BLOG"          # Bitácora técnica (blog)
    LANDING_PAGE = "LANDING_PAGE"  # Página de aterrizaje
    LANDING_CV = "LANDING_CV"      # Perfil profesional / currículum digital


class DocumentStatus(str, Enum):
    BORRADOR = "BORRADOR"
    EN_REVISION = "EN_REVISION"
    PUBLICADO = "PUBLICADO"
    ARCHIVADO = "ARCHIVADO"


class BlockType(str, Enum):
    HEADING = "HEADING"
    PARAGRAPH = "PARAGRAPH"
    CODE = "CODE"
    QUOTE = "QUOTE"
    LIST = "LIST"
    IMAGE = "IMAGE"
    SECTION = "SECTION"


# Bloques que pueden contener texto revisable por el Agente Experto.
TEXT_BLOCK_TYPES = {
    BlockType.HEADING,
    BlockType.PARAGRAPH,
    BlockType.CODE,
    BlockType.QUOTE,
    BlockType.LIST,
}


class ExpectedType(str, Enum):
    """Tipo esperado de un campo dentro de metadata_contract."""

    STRING = "STRING"
    INT = "INT"
    FLOAT = "FLOAT"
    BOOL = "BOOL"
    DATE = "DATE"
    URL = "URL"
    LIST = "LIST"


class LifecycleStage(str, Enum):
    """Etapa analítica del ciclo de vida de una publicación (post_lifecycle_stage)."""

    LANZAMIENTO = "LANZAMIENTO"
    CRECIMIENTO = "CRECIMIENTO"
    MADUREZ = "MADUREZ"
    DECLIVE = "DECLIVE"
