"""Generador de identificadores UUIDv7 (RFC 9562).

Los primeros 48 bits son la hora en milisegundos, así que los ids quedan ordenados por fecha de
creación. Python 3.14 ya trae uuid.uuid7(), pero esta versión funciona desde Python 3.11.
"""

from __future__ import annotations

import os
import re
import threading
import time
import uuid

UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

_lock = threading.Lock()
_last_ms = 0
_counter = 0


def uuid7() -> str:
    """Devuelve un UUIDv7 en texto (36 caracteres), siempre creciente dentro del mismo proceso."""
    global _last_ms, _counter
    with _lock:
        now_ms = time.time_ns() // 1_000_000
        if now_ms > _last_ms:
            _last_ms = now_ms
            _counter = int.from_bytes(os.urandom(2), "big") & 0x3FF
        else:
            # Mismo milisegundo (o reloj atrasado): el contador conserva el orden.
            _counter += 1
            if _counter > 0xFFF:
                _last_ms += 1
                _counter = 0
        timestamp, counter = _last_ms, _counter
    random_tail = int.from_bytes(os.urandom(8), "big") & ((1 << 62) - 1)
    value = (timestamp << 80) | (0x7 << 76) | (counter << 64) | (0b10 << 62) | random_tail
    return str(uuid.UUID(int=value))


def is_uuid(value: str) -> bool:
    return bool(UUID_RE.match(value))
