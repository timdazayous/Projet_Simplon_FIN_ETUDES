"""Dépendances FastAPI réutilisables par toutes les routes.

Les trois briques de l'autorisation, que l'Issue #87 (endpoints de données) emploiera :

1. ``get_current_user`` : qui appelle ? (jeton d'accès valide, compte encore actif) ;
2. ``require_roles(...)`` : a-t-il le rôle exigé par la route ? (sinon 403) ;
3. ``get_client_scope`` et ``restrict_to_client`` : pour un compte « client », ne montrer que les
   lignes de **son** entreprise. C'est l'autorisation au niveau de l'objet (OWASP API1, BOLA) :
   le filtre vient du compte authentifié, jamais d'un paramètre que l'appelant pourrait changer.

Exemple (Issue #87) ::

    @router.get("/tickets")
    def list_tickets(user=Depends(require_roles(*STAFF_ROLES, ROLE_CLIENT)),
                     scope=Depends(get_client_scope), db=Depends(get_db)):
        query = restrict_to_client(select(Ticket), Ticket.id_client, scope)
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import Select
from sqlalchemy.orm import InstrumentedAttribute, Session

from src.api.config import Settings
from src.api.database import session_scope
from src.api.models import ROLE_CLIENT, Utilisateur
from src.api.security import TYPE_ACCESS, InvalidTokenError, decode_token

# tokenUrl : l'adresse relative que le bouton « Authorize » de /docs appelle
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token", auto_error=False)


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_db(request: Request) -> Iterator[Session]:
    yield from session_scope(request.app.state.session_factory)


SettingsDep = Annotated[Settings, Depends(get_settings_dep)]
DbDep = Annotated[Session, Depends(get_db)]


def unauthorized() -> HTTPException:
    """Même réponse pour tous les refus d'authentification : le client n'apprend rien de plus."""
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Jeton absent, invalide ou expiré",
        headers={"WWW-Authenticate": "Bearer"},
    )


PASSWORD_CHANGE_REQUIRED = "Mot de passe provisoire à changer (POST /api/v1/auth/mot-de-passe)"


def password_change_required() -> HTTPException:
    return HTTPException(status.HTTP_403_FORBIDDEN, detail=PASSWORD_CHANGE_REQUIRED)


def get_authenticated_user(
    token: Annotated[str | None, Depends(oauth2_scheme)], db: DbDep, settings: SettingsDep
) -> Utilisateur:
    """Utilisateur du jeton d'accès, **même avec un mot de passe provisoire** : réservé à la
    route qui le change. Toutes les autres emploient ``get_current_user``.

    Le compte est relu en base à chaque requête : désactivation, rôle et entreprise s'appliquent
    tout de suite, sans attendre l'expiration du jeton (15 minutes)."""
    if not token:
        raise unauthorized()
    try:
        claims = decode_token(token, settings.api_secret_key.get_secret_value(), TYPE_ACCESS)
        user_id = int(claims["sub"])
    except (InvalidTokenError, ValueError) as error:
        raise unauthorized() from error
    user = db.get(Utilisateur, user_id)
    if user is None or not user.actif:
        raise unauthorized()
    return user


AuthenticatedUser = Annotated[Utilisateur, Depends(get_authenticated_user)]


def get_current_user(user: AuthenticatedUser) -> Utilisateur:
    """Comme ci-dessus, mais refuse (403) tant que le mot de passe provisoire n'est pas changé.
    Toutes les routes protégées passent par ici (directement ou par ``require_roles``)."""
    if user.doit_changer_mot_de_passe:
        raise password_change_required()
    return user


CurrentUser = Annotated[Utilisateur, Depends(get_current_user)]


def require_roles(*roles: str) -> Callable[[Utilisateur], Utilisateur]:
    """Dépendance qui laisse passer les seuls rôles listés (403 sinon)."""

    def check(user: CurrentUser) -> Utilisateur:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Droits insuffisants")
        return user

    return check


def get_client_scope(user: CurrentUser) -> int | None:
    """Entreprise à laquelle l'appelant est limité : son ``id_client`` s'il a le rôle « client »,
    ``None`` (aucune limite) pour le personnel du MSP."""
    return user.id_client if user.role == ROLE_CLIENT else None


def restrict_to_client(
    statement: Select, column: InstrumentedAttribute, scope: int | None
) -> Select:
    """Ajoute ``WHERE <column> = <entreprise du compte>`` si l'appelant est un client."""
    if scope is None:
        return statement
    return statement.where(column == scope)
