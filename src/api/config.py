"""Configuration de l'API, lue dans les variables d'environnement (et dans ``.env``).

Rien n'est écrit en dur : l'adresse de la base, le mot de passe du rôle ``triage_app`` et la clé
qui signe les jetons viennent de l'environnement. ``hide_input_in_errors`` : si une valeur est
invalide, le message d'erreur ne la recopie pas (une clé trop courte ne doit pas finir dans un
journal).
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MIN_SECRET_LENGTH = 32


class Settings(BaseSettings):
    """Réglages de l'API. Les noms de variables sont ceux de ``.env.example`` (sans casse)."""

    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore", hide_input_in_errors=True, case_sensitive=False
    )

    # Clé qui signe les jetons (HS256) : voir .env.example pour la générer
    api_secret_key: SecretStr
    api_access_token_minutes: int = Field(default=15, ge=1, le=120)
    api_refresh_token_days: int = Field(default=7, ge=1, le=90)
    # Une seule origine autorisée pour le front (CORS) ; jamais « * »
    api_cors_origin: str = "http://localhost:5173"
    # Limite de tentatives sur /auth/token, par adresse IP (syntaxe de slowapi)
    api_login_rate_limit: str = "5/minute"
    # Mettre « false » en production pour ne pas publier /docs
    api_docs_enabled: bool = True
    # Période maximale d'une statistique, en jours (OWASP API4). Environ 3 ans par défaut, la
    # profondeur actuelle de l'historique ; à relever quand l'historique grandit, après mesure
    # (docs/api/requetes.md). Bornée entre 1 mois et 10 ans.
    stats_max_period_days: int = Field(default=1100, ge=31, le=3660)

    # Connexion à la base avec le rôle triage_app (mêmes variables que scripts/init_database.py)
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5433
    postgres_db: str
    postgres_app_password: SecretStr

    # Clé AES-256 (64 caractères hexadécimaux) qui déchiffre l'identité des demandeurs.
    # Facultative : sans elle, seule la route d'identité répond 503 (docs/api/specifications.md)
    db_encryption_key: SecretStr | None = None

    @field_validator("api_secret_key")
    @classmethod
    def secret_must_be_long(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < MIN_SECRET_LENGTH:
            raise ValueError(f"API_SECRET_KEY doit faire au moins {MIN_SECRET_LENGTH} caractères")
        return value

    @field_validator("api_cors_origin")
    @classmethod
    def origin_must_be_explicit(cls, value: str) -> str:
        if value.strip() in ("", "*"):
            raise ValueError("API_CORS_ORIGIN doit être une origine précise, jamais « * »")
        return value.strip()


@lru_cache
def get_settings() -> Settings:
    """Réglages lus une seule fois (l'environnement, puis le fichier .env)."""
    return Settings()
