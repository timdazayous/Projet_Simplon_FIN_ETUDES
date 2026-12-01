"""Génère ``docs/api/openapi.json``, la description OpenAPI publiée avec la documentation du site.

L'application est construite avec des réglages **factices** et un moteur qui ne se connecte jamais
(SQLAlchemy ne se connecte qu'à la première requête) : aucune base ni aucun secret n'est requis.
Un test (tests/test_openapi_export.py) vérifie que le fichier versionné est à jour : si un endpoint
change, relancer ``uv run python scripts/export_openapi.py`` et committer le résultat.
"""

from __future__ import annotations

import json
from pathlib import Path

from src.api.config import Settings
from src.api.database import make_engine
from src.api.main import create_app

OPENAPI_PATH = Path(__file__).resolve().parents[2] / "docs" / "api" / "openapi.json"


def build_openapi_text() -> str:
    settings = Settings(
        _env_file=None,
        api_secret_key="x"
        * 40,  # factice : la clé ne sert qu'à signer des jetons, absente du schéma
        postgres_db="openapi",
        postgres_app_password="factice",
    )
    engine = make_engine("127.0.0.1", 5433, "openapi", "factice")
    app = create_app(settings, engine)
    # ensure_ascii=False : accents lisibles ; indent et fin de ligne fixes : diff stable dans Git
    return json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n"
