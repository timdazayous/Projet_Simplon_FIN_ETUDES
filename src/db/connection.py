"""Connexion à PostgreSQL à partir des variables d'environnement.

Trois rôles (voir sql/schema/000_roles.sql) : ``triage_owner`` (propriétaire, création du schéma
seulement), ``triage_app`` (lecture et écriture) et ``triage_readonly`` (lecture seule). Le compte
administrateur du conteneur ne sert qu'à créer les rôles. Aucun mot de passe n'est écrit dans le
code : tout vient de l'environnement (fichier ``.env``).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

import psycopg2

# Rôle du projet -> variable d'environnement qui contient son mot de passe
ROLE_PASSWORD_VARIABLES = {
    "triage_owner": "POSTGRES_OWNER_PASSWORD",
    "triage_app": "POSTGRES_APP_PASSWORD",
    "triage_readonly": "POSTGRES_READONLY_PASSWORD",
}
MIN_PASSWORD_LENGTH = 16
CONNECT_TIMEOUT_SECONDS = 5


class ConfigurationError(Exception):
    """Variable d'environnement absente ou invalide."""


@dataclass(frozen=True)
class Target:
    """Adresse de la base."""

    host: str
    port: int
    dbname: str


def read_target(env: Mapping[str, str] | None = None) -> Target:
    """Adresse de la base (POSTGRES_HOST, POSTGRES_PORT, POSTGRES_DB)."""
    env = os.environ if env is None else env
    dbname = env.get("POSTGRES_DB", "")
    if not dbname:
        raise ConfigurationError("POSTGRES_DB doit être renseigné (voir .env.example)")
    try:
        port = int(env.get("POSTGRES_PORT") or 5433)
    except ValueError as error:
        raise ConfigurationError("POSTGRES_PORT doit être un nombre") from error
    return Target(host=env.get("POSTGRES_HOST") or "127.0.0.1", port=port, dbname=dbname)


def role_password(role: str, env: Mapping[str, str] | None = None) -> str:
    """Mot de passe d'un rôle du projet, lu dans l'environnement."""
    env = os.environ if env is None else env
    variable = ROLE_PASSWORD_VARIABLES[role]
    password = env.get(variable, "")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ConfigurationError(
            f"{variable} doit être renseigné ({MIN_PASSWORD_LENGTH} caractères minimum)"
        )
    return password


def connect(target: Target, user: str, password: str):
    """Ouvre une connexion."""
    return psycopg2.connect(
        host=target.host,
        port=target.port,
        dbname=target.dbname,
        user=user,
        password=password,
        connect_timeout=CONNECT_TIMEOUT_SECONDS,
        application_name="triage",
    )


def connect_as(role: str, env: Mapping[str, str] | None = None):
    """Connexion avec un des rôles du projet (``triage_app`` pour les scripts)."""
    env = os.environ if env is None else env
    return connect(read_target(env), role, role_password(role, env))
