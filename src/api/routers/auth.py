"""Authentification : ``/api/v1/auth/token``, ``/refresh``, ``/logout`` et ``/me``."""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from slowapi import Limiter
from sqlalchemy import select

from src.api import sessions
from src.api.deps import CurrentUser, DbDep, SettingsDep, unauthorized
from src.api.models import Utilisateur
from src.api.schemas import ErrorResponse, RefreshRequest, TokenResponse, UserResponse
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
        )

    @router.post(
        "/refresh",
        response_model=TokenResponse,
        summary="Renouveler les jetons",
        description=(
            "Échange un jeton de rafraîchissement contre une nouvelle paire (rotation : l'ancien "
            "ne sert qu'une fois). Présenter un jeton déjà utilisé révoque toute la session."
        ),
        responses={401: {"model": ErrorResponse, "description": "Jeton invalide ou réutilisé"}},
    )
    def refresh(body: RefreshRequest, db: DbDep, settings: SettingsDep) -> TokenResponse:
        try:
            pair = sessions.rotate(db, settings, body.refresh_token)
        except InvalidTokenError as error:
            raise unauthorized() from error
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
        responses={401: {"model": ErrorResponse, "description": "Jeton absent ou invalide"}},
    )
    def me(user: CurrentUser) -> Utilisateur:
        return user

    return router
