"""Errores de negocio. La capa de Aplicación los traduce a respuestas HTTP."""
from typing import Any


class DomainError(Exception):
    status_code: int = 400
    code: str = "DOMAIN_ERROR"

    def __init__(self, message: str, *, code: str | None = None, details: Any = None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        self.details = details


class NotFoundError(DomainError):
    status_code = 404
    code = "NOT_FOUND"


class ConflictError(DomainError):
    """409: la operación choca con el estado actual del recurso (invariantes)."""

    status_code = 409
    code = "CONFLICT"


class UnprocessableError(DomainError):
    """422: los datos son válidos en forma pero violan una regla de negocio."""

    status_code = 422
    code = "UNPROCESSABLE"


class NeighborTimeoutError(DomainError):
    """504: un servicio vecino (fuente de verdad) no respondió a tiempo."""

    status_code = 504
    code = "NEIGHBOR_TIMEOUT"
