"""Almacén de Idempotency-Key: guarda la respuesta original durante la ventana indicada."""
import time
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.infrastructure.database import IdempotencyRow


@dataclass
class StoredResponse:
    fingerprint: str
    status_code: int
    body: Any


class IdempotencyStore:
    def __init__(self, session: Session):
        self.session = session

    def find(self, key: str, scope: str) -> StoredResponse | None:
        row = self.session.get(IdempotencyRow, (key, scope))
        if not row:
            return None
        if row.expires_at < time.time():
            self.session.delete(row)
            self.session.flush()
            return None
        return StoredResponse(row.fingerprint, row.status_code, row.body)

    def save(self, key: str, scope: str, fingerprint: str, status_code: int, body: Any,
             ttl_seconds: int) -> None:
        self.session.merge(IdempotencyRow(
            key=key, scope=scope, fingerprint=fingerprint, status_code=status_code,
            body=body, expires_at=time.time() + ttl_seconds,
        ))
        self.session.flush()

    def purge_expired(self) -> None:
        self.session.execute(delete(IdempotencyRow).where(IdempotencyRow.expires_at < time.time()))
