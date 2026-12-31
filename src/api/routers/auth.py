"""Authentification : ``/api/v1/auth/token``, ``/refresh``, ``/logout``, ``/me`` et
``/mot-de-passe``."""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from slowapi import Limiter
from sqlalchemy import select

from src.api import accounts, sessions
from src.api.deps import (
    AuthenticatedUser,
    CurrentUser,
    DbDep,
    SettingsDep,
    password_change_required,
    unauthorized,
)
from src.api.models import Utilisateur
from src.api.schemas import (
    ErrorResponse,
    PasswordChangeRequest,
    RefreshRequest,
    TokenResponse,
    UserResponse,
)
from src.api.security import InvalidTokenError, verify_dummy, verify_password

LOGGER = logging.getLogger("triage.api.auth")

BAD_CREDENTIALS = "Identifiants invalides"


def build_auth_router(limiter: Limiter, login_limit: str) -> APIRouter:
    """Routes d'authentification. Le limiteur est fourni par l'application (un par application)."""
    router = APIRouter(prefix="/auth", tags=["Authentification"])

    @router.post(
        "/token",
        response_model=TokenResponse,
        summary="Se connecter",
        description=(
            "Formulaire OAuth2 (`username` = courriel professionnel, `password`). "
            "Limité par adresse IP. La réponse est identique pour un compte inconnu, un mauvais "
            "mot de passe et un compte désactivé."
        ),
        responses={
            401: {"model": ErrorResponse, "description": "Identifiants invalides"},
            429: {"model": ErrorResponse, "description": "Trop de tentatives"},
        },
    )
    @limiter.limit(login_limit)
    def login(
        request: Request,  # exigé par slowapi : c'est là qu'il lit l'adresse IP
        form: Annotated[OAuth2PasswordRequestForm, Depends()],
        db: DbDep,
        settings: SettingsDep,
    ) -> TokenResponse:
        user = db.scalars(
            select(Utilisateur).where(Utilisateur.courriel_pro == form.username.strip().lower())
        ).one_or_none()
        if user is None:
            verify_dummy(form.password)  # même durée qu'un vrai refus (anti-énumération)
            password_ok = False
        else:
            password_ok = verify_password(form.password, user.mot_de_passe_hache)
        if user is None or not password_ok or not user.actif:
            # Aucun courriel, aucun mot de passe dans le journal : l'adresse IP suffit à repérer
            # une attaque
            LOGGER.warning(
                "échec de connexion depuis %s", request.client.host if request.client else "?"
            )
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=BAD_CREDENTIALS)
        pair = sessions.start_session(db, settings, user)
        return TokenResponse(
            access_token=pair.access_token,
            refresh_token=pair.refresh_token,
            expires_in=pair.expires_in,
            doit_changer_mot_de_passe=user.doit_changer_mot_de_passe,
        )

    @router.post(
        "/refresh",
        response_model=TokenResponse,
        summary="Renouveler les jetons",
        description=(
            "Échange un jeton de rafraîchissement contre une nouvelle paire (rotation : l'ancien "
            "ne sert qu'une fois). Présenter un jeton déjà utilisé révoque toute la session."
        ),
        responses={
            401: {"model": ErrorResponse, "description": "Jeton invalide ou réutilisé"},
            403: {"model": ErrorResponse, "description": "Mot de passe provisoire à changer"},
        },
    )
    def refresh(body: RefreshRequest, db: DbDep, settings: SettingsDep) -> TokenResponse:
        try:
            pair = sessions.rotate(db, settings, body.refresh_token)
        except InvalidTokenError as error:
            raise unauthorized() from error
        except sessions.PasswordChangeRequiredError as error:
            raise password_change_required() from error
        return TokenResponse(
            access_token=pair.access_token,
            refresh_token=pair.refresh_token,
            expires_in=pair.expires_in,
        )

    @router.post(
        "/logout",
        status_code=status.HTTP_204_NO_CONTENT,
        summary="Se déconnecter",
        description="Révoque la session du jeton de rafraîchissement présenté.",
        responses={401: {"model": ErrorResponse, "description": "Jeton invalide"}},
    )
    def logout(body: RefreshRequest, db: DbDep, settings: SettingsDep) -> None:
        try:
            sessions.logout(db, settings, body.refresh_token)
        except InvalidTokenError as error:
            raise unauthorized() from error

    @router.get(
        "/me",
        response_model=UserResponse,
        summary="Compte connecté",
        responses={
            401: {"model": ErrorResponse, "description": "Jeton absent ou invalide"},
            403: {"model": ErrorResponse, "description": "Mot de passe provisoire à changer"},
        },
    )
    def me(user: CurrentUser) -> Utilisateur:
        return user

    @router.post(
        "/mot-de-passe",
        status_code=status.HTTP_204_NO_CONTENT,
        summary="Changer son mot de passe",
        description=(
            "Pour le compte connecté, quel que soit son rôle ; seule route ouverte avec un mot "
            "de passe provisoire. Le mot de passe actuel est exigé, le nouveau fait 12 à 256 "
            "caractères et doit être différent. Toutes les sessions du compte sont révoquées : "
            "se reconnecter avec le nouveau mot de passe. Limité par adresse IP."
        ),
        responses={
            401: {"model": ErrorResponse, "description": "Jeton absent ou invalide"},
            422: {"description": "Mot de passe actuel incorrect ou nouveau refusé"},
            429: {"model": ErrorResponse, "description": "Trop de tentatives"},
        },
    )
    @limiter.limit(login_limit)
    def change_password(
        request: Request,  # exigé par slowapi
        body: PasswordChangeRequest,
        user: AuthenticatedUser,
        db: DbDep,
    ) -> None:
        try:
            accounts.change_password(
                db,
                user.id_utilisateur,
                body.mot_de_passe_actuel.get_secret_value(),
                body.nouveau_mot_de_passe.get_secret_value(),
            )
        except accounts.AccountError as error:
            LOGGER.warning("changement de mot de passe refusé : compte %s", user.id_utilisateur)
            raise HTTPException(422, detail=str(error)) from None

    return router
