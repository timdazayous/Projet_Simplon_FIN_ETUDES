"""Éléments partagés par les routes de données (Issue #87)."""

from __future__ import annotations

from typing import Annotated

from fastapi import HTTPException, Path, status

from src.api.schemas import ErrorResponse

# Plus grand BIGINT de PostgreSQL : un identifiant plus grand ferait échouer la requête (500)
MAX_ID = 9_223_372_036_854_775_807
IdPath = Annotated[int, Path(ge=1, le=MAX_ID, description="Identifiant numérique, dès 1.")]

# Réponses d'erreur décrites sur chaque route (visibles dans /docs et dans openapi.json)
AUTH_RESPONSES = {
    401: {"model": ErrorResponse, "description": "Jeton absent, invalide ou expiré"},
    403: {
        "model": ErrorResponse,
        "description": "Rôle insuffisant pour cette route, ou mot de passe provisoire à changer",
    },
}
NOT_FOUND = {
    404: {
        "model": ErrorResponse,
        "description": "Objet inexistant, ou appartenant à une autre entreprise que celle du "
        "compte client (même réponse : l'appelant ne peut pas deviner qu'il existe)",
    }
}
INVALID = {422: {"description": "Paramètre invalide (champ et motif, jamais la valeur reçue)"}}


def not_found(what: str) -> HTTPException:
    """404 identique pour « n'existe pas » et « n'est pas à vous » (OWASP API1)."""
    return HTTPException(status.HTTP_404_NOT_FOUND, detail=f"{what} introuvable")


def check_client_filter(id_client: int | None, scope: int | None, what: str = "Client") -> None:
    """Un compte client qui filtre sur une autre entreprise que la sienne reçoit 404.

    Sans ce contrôle, la requête renverrait une liste vide : correct, mais le 404 est cohérent
    avec les routes « détail » et ne laisse aucun doute sur la règle.
    """
    if scope is not None and id_client is not None and id_client != scope:
        raise not_found(what)
