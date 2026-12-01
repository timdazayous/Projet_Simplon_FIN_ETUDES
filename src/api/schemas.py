"""Formats des requêtes et des réponses (documentés dans l'OpenAPI généré par FastAPI)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ErrorResponse(BaseModel):
    detail: str = Field(examples=["Identifiants invalides"])


class TokenResponse(BaseModel):
    access_token: str = Field(description="Jeton d'accès (JWT), à envoyer dans « Authorization ».")
    refresh_token: str = Field(description="Jeton de rafraîchissement, à garder secret.")
    token_type: str = "bearer"
    expires_in: int = Field(description="Durée de vie du jeton d'accès, en secondes.")


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=2048)


class UserResponse(BaseModel):
    """Le compte connecté. Le haché du mot de passe n'est jamais exposé."""

    model_config = ConfigDict(from_attributes=True)

    id_utilisateur: int
    courriel_pro: str
    nom_affiche: str
    role: str
    id_client: int | None = Field(description="Entreprise du compte, pour le rôle « client ».")
    code_equipe: str | None = Field(description="Équipe, pour le rôle « technicien ».")


class HealthResponse(BaseModel):
    status: str = Field(examples=["ok"])
    database: str = Field(examples=["ok"])
