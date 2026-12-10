"""Enumeradores cerrados del dominio."""

from enum import Enum


class ContentType(str, Enum):
    """Tipo de contenido: el target_type de una plantilla y el content_type de un documento."""

    DEV_BLOG = "DEV_BLOG"
    LANDING_PAGE = "LANDING_PAGE"
    LANDING_CV = "LANDING_CV"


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


class MetadataType(str, Enum):
    STRING = "STRING"
    INT = "INT"
    FLOAT = "FLOAT"
    BOOL = "BOOL"
    DATE = "DATE"
    URL = "URL"
    LIST = "LIST"


class LifecycleStage(str, Enum):
    LANZAMIENTO = "LANZAMIENTO"
    CRECIMIENTO = "CRECIMIENTO"
    MADUREZ = "MADUREZ"
    DECLIVE = "DECLIVE"
