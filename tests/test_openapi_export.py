"""Le fichier docs/api/openapi.json publié avec le site correspond à l'API actuelle (Issue #87).

Aucun serveur PostgreSQL nécessaire : la description est générée avec des réglages factices.
"""

from __future__ import annotations

import json

from src.api.openapi_export import OPENAPI_PATH, build_openapi_text


def test_published_openapi_is_up_to_date():
    published = OPENAPI_PATH.read_text(encoding="utf-8")
    assert published == build_openapi_text(), (
        "docs/api/openapi.json est périmé : lancer `uv run python scripts/export_openapi.py`"
    )


def test_openapi_contains_no_secret_or_internal_field():
    text = OPENAPI_PATH.read_text(encoding="utf-8")
    spec = json.loads(text)
    # Aucun de ces champs ne doit être une propriété d'un modèle de réponse (la description
    # générale de l'API peut, elle, dire en toutes lettres qu'ils ne sortent jamais)
    for forbidden in ("mot_de_passe_hache", "pseudonyme", "cle_correlation", "jti_hache"):
        assert f'"{forbidden}": {{' not in text
    # Un schéma d'authentification est déclaré et chaque route de données l'exige
    assert "OAuth2PasswordBearer" in spec["components"]["securitySchemes"]
    protected = [
        operation
        for path, methods in spec["paths"].items()
        if not path.startswith(
            ("/api/v1/auth/token", "/api/v1/auth/refresh", "/api/v1/auth/logout")
        )
        and path != "/api/v1/health"
        for operation in methods.values()
    ]
    assert protected and all(operation.get("security") for operation in protected)
