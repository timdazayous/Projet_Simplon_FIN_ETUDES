"""Crée les rôles, le schéma et les droits de la base PostgreSQL (Issue #76).

Usage (après `docker compose ... up -d`, voir docs/donnees/modele-donnees.md) :
    uv run python scripts/init_database.py

Lit le fichier .env : POSTGRES_HOST, POSTGRES_PORT, POSTGRES_DB, le compte administrateur du
conteneur (POSTGRES_USER, POSTGRES_PASSWORD) et un mot de passe par rôle du projet
(POSTGRES_OWNER_PASSWORD, POSTGRES_APP_PASSWORD, POSTGRES_READONLY_PASSWORD).
Rejouable : chaque migration (sql/schema/) n'est jouée qu'une fois. Rapport : compteurs seulement.
Codes de sortie : 0 OK, 2 configuration invalide, 3 base injoignable, 4 erreur SQL.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

import psycopg2
from dotenv import dotenv_values

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db.connection import (  # noqa: E402
    ROLE_PASSWORD_VARIABLES,
    ConfigurationError,
    connect,
    read_target,
    role_password,
)
from src.db.schema import EXPECTED_TABLES, initialize  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--env-file", default=".env")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    env = {k: v for k, v in dotenv_values(args.env_file).items() if v is not None}
    try:
        target = read_target(env)
        admin_user, admin_password = env.get("POSTGRES_USER", ""), env.get("POSTGRES_PASSWORD", "")
        if not admin_user or not admin_password:
            raise ConfigurationError("POSTGRES_USER et POSTGRES_PASSWORD doivent être renseignés")
        passwords = {role: role_password(role, env) for role in ROLE_PASSWORD_VARIABLES}
    except ConfigurationError as error:
        print(f"Configuration invalide : {error}")
        return 2

    start = time.perf_counter()
    try:
        conn = connect(target, admin_user, admin_password)
    except psycopg2.OperationalError:
        print(
            f"Base injoignable sur {target.host}:{target.port} (conteneur démarré ? mot de passe ?)"
        )
        return 3
    try:
        report = initialize(conn, passwords)
    except psycopg2.Error as error:
        conn.rollback()
        print(f"Erreur SQL : {error.pgcode} {type(error).__name__}")
        return 4
    finally:
        conn.close()

    print(f"Rôles configurés : {report.roles_configured}")
    print(f"Schéma créé : {'oui' if report.schema_created else 'non (déjà présent)'}")
    print(f"Migrations jouées : {', '.join(report.migrations_applied) or 'aucune'}")
    print(f"Migrations déjà jouées : {len(report.migrations_skipped)}")
    print(f"Tables : {report.tables} (attendu : {EXPECTED_TABLES})")
    print(f"Durée : {time.perf_counter() - start:.2f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
