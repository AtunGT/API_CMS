"""Escribe el contrato OpenAPI de la API en docs/openapi.json.

Uso:  python scripts/export_openapi.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import Settings  # noqa: E402
from app.factory import create_app  # noqa: E402


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        database = Path(folder, "openapi.db").as_posix()
        app = create_app(Settings(database_url=f"sqlite:///{database}"))
        schema = app.openapi()
        app.state.session_factory.kw["bind"].dispose()
    target = ROOT / "docs" / "openapi.json"
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(schema, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Contrato escrito en {target.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
