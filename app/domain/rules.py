"""Reglas de validación de negocio reutilizables."""
import re
from datetime import date
from typing import Any

from app.domain.enums import TEXT_BLOCK_TYPES, BlockType, ExpectedType
from app.domain.errors import UnprocessableError
from app.domain.ids import uuid7

_URL_RE = re.compile(r"^https?://[^\s/$.?#].[^\s]*$", re.IGNORECASE)


def _matches_type(value: Any, expected: ExpectedType) -> bool:
    if expected == ExpectedType.STRING:
        return isinstance(value, str)
    if expected == ExpectedType.INT:
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == ExpectedType.FLOAT:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == ExpectedType.BOOL:
        return isinstance(value, bool)
    if expected == ExpectedType.LIST:
        return isinstance(value, list)
    if expected == ExpectedType.URL:
        return isinstance(value, str) and bool(_URL_RE.match(value))
    if expected == ExpectedType.DATE:
        if not isinstance(value, str):
            return False
        try:
            date.fromisoformat(value)
            return True
        except ValueError:
            return False
    return False


def validate_metadata(values: dict[str, Any] | None, contract: list[dict[str, Any]],
                      *, require_all: bool) -> None:
    """Valida metadata_values contra un metadata_contract.

    - Siempre: las llaves deben existir en el contrato y respetar expected_type.
    - require_all=True (publicar / editar publicado): exige el 100 % de los campos is_required.
    """
    values = values or {}
    rules = {r["field_key"]: r for r in contract}
    problems: list[dict[str, str]] = []

    for key, value in values.items():
        rule = rules.get(key)
        if rule is None:
            problems.append({"field_key": key, "problem": "no existe en metadata_contract"})
        elif value is not None and not _matches_type(value, ExpectedType(rule["expected_type"])):
            problems.append({"field_key": key, "problem": f"se esperaba {rule['expected_type']}"})

    if require_all:
        for key, rule in rules.items():
            if rule.get("is_required") and values.get(key) in (None, "", []):
                problems.append({"field_key": key, "problem": "campo obligatorio faltante"})

    if problems:
        raise UnprocessableError(
            "metadata_values no cumple el metadata_contract",
            code="METADATA_CONTRACT_VIOLATION",
            details=problems,
        )


def normalize_blocks(blocks: list[dict[str, Any]],
                     existing_ids: set[str] | None = None) -> list[dict[str, Any]]:
    """Ordena los bloques, valida que order_index sea secuencial (1..N) y asigna block_id.

    block_id es # (generado por el sistema): si el cliente manda uno que no existía, se rechaza.
    """
    existing_ids = existing_ids or set()
    ordered = sorted(blocks, key=lambda b: b["order_index"])
    indexes = [b["order_index"] for b in ordered]
    if indexes != list(range(1, len(ordered) + 1)):
        raise UnprocessableError(
            "order_index debe ser una secuencia 1..N sin huecos ni repetidos",
            code="INVALID_BLOCK_ORDER",
            details={"received": indexes},
        )

    result = []
    seen: set[str] = set()
    for block in ordered:
        block = dict(block)
        block_id = block.get("block_id")
        if block_id:
            if block_id not in existing_ids:
                raise UnprocessableError(
                    "block_id es generado por el sistema; no existe en este documento",
                    code="UNKNOWN_BLOCK_ID",
                    details={"block_id": block_id},
                )
            if block_id in seen:
                raise UnprocessableError("block_id duplicado", code="DUPLICATED_BLOCK_ID",
                                         details={"block_id": block_id})
        else:
            block_id = uuid7()
        seen.add(block_id)
        block["block_id"] = block_id
        block["block_type"] = BlockType(block["block_type"]).value
        block.setdefault("style_config", None)
        result.append(block)
    return result


def _text_of(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return " ".join(_text_of(v) for v in value.values())
    if isinstance(value, list):
        return " ".join(_text_of(v) for v in value)
    return ""


def has_textual_content(blocks: list[dict[str, Any]]) -> bool:
    """Regla del endpoint 9: el lienzo debe tener al menos un bloque de texto no vacío."""
    return any(
        BlockType(b["block_type"]) in TEXT_BLOCK_TYPES and _text_of(b.get("content_payload")).strip()
        for b in blocks
    )
