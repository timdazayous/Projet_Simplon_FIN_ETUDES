"""Formats des requêtes et des réponses (documentés dans l'OpenAPI généré par FastAPI)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    model_validator,
)

from src.api.models import ROLES
from src.api.params import TeamCode

# Aucun caractère de contrôle : PostgreSQL refuse l'octet nul, qui provoquerait une erreur 500
Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        max_length=254,
        pattern=r"^[^@\s\x00-\x1f\x7f]+@[^@\s\x00-\x1f\x7f]+$",
    ),
]
DisplayName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00-\x1f\x7f]+$"
    ),
]
Password = Annotated[str, StringConstraints(min_length=1, max_length=256, pattern=r"^[^\x00]+$")]
Role = Literal[ROLES]  # type: ignore[valid-type]
# strict : « true » ou « 3 » ne sont pas pris pour un identifiant d'entreprise
ClientId = Annotated[int, Field(strict=True, ge=1, le=9_223_372_036_854_775_807)]


class ErrorResponse(BaseModel):
    detail: str = Field(examples=["Identifiants invalides"])


class TokenResponse(BaseModel):
    access_token: str = Field(description="Jeton d'accès (JWT), à envoyer dans « Authorization ».")
    refresh_token: str = Field(description="Jeton de rafraîchissement, à garder secret.")
    token_type: str = "bearer"
    expires_in: int = Field(description="Durée de vie du jeton d'accès, en secondes.")
    doit_changer_mot_de_passe: bool = Field(
        default=False,
        description="Vrai après une connexion avec un mot de passe provisoire.",
    )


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


class PasswordChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mot_de_passe_actuel: SecretStr = Field(min_length=1, max_length=256)
    nouveau_mot_de_passe: SecretStr = Field(min_length=12, max_length=256)

    @model_validator(mode="after")
    def passwords_must_be_encodable(self) -> PasswordChangeRequest:
        # Un caractère « surrogate » isolé ferait échouer le hachage (erreur 500)
        for value in (self.mot_de_passe_actuel, self.nouveau_mot_de_passe):
            try:
                value.get_secret_value().encode("utf-8")
            except UnicodeEncodeError:
                raise ValueError("caractère invalide dans un mot de passe") from None
        return self


class AccountOut(BaseModel):
    """Un compte vu par un administrateur. Ni mot de passe ni haché."""

    model_config = ConfigDict(from_attributes=True)

    id_utilisateur: int
    courriel_pro: str
    nom_affiche: str
    role: str
    actif: bool
    doit_changer_mot_de_passe: bool = Field(description="Mot de passe encore provisoire.")
    date_desactivation: datetime | None
    derniere_connexion: datetime | None
    id_client: int | None
    code_equipe: str | None


class AccountCreated(AccountOut):
    mot_de_passe_provisoire: str = Field(
        description="Affiché **une seule fois** : à transmettre à la personne."
    )


class AccountCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    courriel_pro: Email
    nom_affiche: DisplayName
    role: Role
    id_client: ClientId | None = Field(
        default=None, description="Obligatoire pour le rôle « client », interdit sinon."
    )
    code_equipe: TeamCode | None = Field(
        default=None, description="Permis au seul rôle « technicien »."
    )


class AccountUpdate(BaseModel):
    """Seuls ces quatre champs sont modifiables : tout autre champ est refusé (OWASP API3)."""

    model_config = ConfigDict(extra="forbid")

    nom_affiche: DisplayName | None = None
    role: Role | None = None
    id_client: ClientId | None = None
    code_equipe: TeamCode | None = None

    @model_validator(mode="after")
    def something_to_change(self) -> AccountUpdate:
        if not self.model_fields_set:
            raise ValueError("aucun champ à modifier")
        for name in ("nom_affiche", "role"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} ne peut pas être vide")
        return self


class HealthResponse(BaseModel):
    status: str = Field(examples=["ok"])
    database: str = Field(examples=["ok"])
