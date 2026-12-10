"""Punto de entrada para Uvicorn:  python -m uvicorn app.main:app --reload"""

import logging

from .factory import create_app

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

app = create_app()
