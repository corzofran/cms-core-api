"""Generación de identificadores UUIDv7 y estampas de tiempo ISO 8601 UTC."""
import os
import threading
import time
import uuid
from datetime import datetime, timezone

_lock = threading.Lock()
_last_ms = 0
_counter = 0


def uuid7() -> str:
    """UUID versión 7 (RFC 9562): 48 bits de tiempo en ms + aleatorio.

    Es ordenable por fecha de creación, lo que permite paginar por cursor.
    Dentro del mismo milisegundo se usa un contador para mantener el orden.
    """
    global _last_ms, _counter
    with _lock:
        ms = time.time_ns() // 1_000_000
        if ms <= _last_ms:
            ms = _last_ms
            _counter += 1
            if _counter > 0xFFF:  # se agotó el contador: avanzar 1 ms
                ms += 1
                _counter = 0
        else:
            _counter = 0
        _last_ms = ms
        rand_a = _counter
        rand_b = int.from_bytes(os.urandom(8), "big") & ((1 << 62) - 1)

    value = (ms & ((1 << 48) - 1)) << 80
    value |= 0x7 << 76          # versión 7
    value |= rand_a << 64
    value |= 0b10 << 62         # variante RFC 4122
    value |= rand_b
    return str(uuid.UUID(int=value))


def utc_now_iso() -> str:
    """Estampa de tiempo ISO 8601 en UTC con sufijo Z, p. ej. 2026-10-19T16:00:00Z."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
