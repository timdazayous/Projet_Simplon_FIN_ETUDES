"""Exporte la description OpenAPI de l'API vers docs/api/openapi.json (Issue #87).

Usage :
    uv run python scripts/export_openapi.py

Sans base de données ni secret : l'application est construite avec des réglages factices.
À relancer après toute modification d'un endpoint (un test échoue si le fichier est périmé).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.api.openapi_export import OPENAPI_PATH, build_openapi_text  # noqa: E402


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    text = build_openapi_text()
    OPENAPI_PATH.write_text(text, encoding="utf-8", newline="\n")
    print(f"{OPENAPI_PATH.relative_to(OPENAPI_PATH.parents[2])} écrit ({len(text)} caractères)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
