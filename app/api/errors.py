"""Traducción de errores de negocio y de validación a respuestas HTTP con un formato único:

{"error": {"code": "SLUG_TAKEN", "message": "...", "details": ...}}
"""
from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.domain.errors import DomainError


class ApiError(Exception):
    """Errores propios de la capa HTTP (cabeceras faltantes, autenticación)."""

    def __init__(self, status_code: int, code: str, message: str):
        self.status_code, self.code, self.message = status_code, code, message


class ReplayResponse(Exception):
    """Se lanza cuando una Idempotency-Key ya fue usada: se devuelve la respuesta original."""

    def __init__(self, status_code: int, body):
        self.status_code, self.body = status_code, body


def error_response(status_code: int, code: str, message: str, details=None) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message, "details": jsonable_encoder(details)}},
    )


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def domain_error(_: Request, exc: DomainError):
        return error_response(exc.status_code, exc.code, exc.message, exc.details)

    @app.exception_handler(ApiError)
    async def api_error(_: Request, exc: ApiError):
        return error_response(exc.status_code, exc.code, exc.message)

    @app.exception_handler(ReplayResponse)
    async def replay(_: Request, exc: ReplayResponse):
        return JSONResponse(status_code=exc.status_code, content=exc.body,
                            headers={"Idempotent-Replayed": "true"})

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        details = [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]
        return error_response(422, "VALIDATION_ERROR", "La petición no cumple el contrato", details)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException):
        return error_response(exc.status_code, "HTTP_ERROR", str(exc.detail))
