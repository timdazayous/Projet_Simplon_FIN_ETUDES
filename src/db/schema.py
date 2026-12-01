"""Création des rôles et du schéma PostgreSQL à partir des scripts de ``sql/schema/``.

Ordre : ``000_roles.sql`` (administrateur) puis les mots de passe, ``001_init.sql`` et
``002_grants.sql`` (sous le rôle ``triage_owner``, propriétaire des tables). Les mots de passe ne
sont jamais dans le SQL versionné : ils sont posés ici, à partir de l'environnement.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from psycopg2 import sql

SCHEMA_DIR = Path(__file__).resolve().parents[2] / "sql" / "schema"
EXPECTED_TABLES = 31
LOGGER = logging.getLogger(__name__)


@dataclass
class InitReport:
    """Compteurs d'une initialisation (aucune donnée)."""

    roles_configured: int = 0
    schema_created: bool = False
    tables: int = 0


def count_tables(conn) -> int:
    with conn.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM pg_tables WHERE schemaname = 'public'")
        return cursor.fetchone()[0]


def _read(name: str) -> str:
    return (SCHEMA_DIR / name).read_text(encoding="utf-8")


def initialize(admin_conn, passwords: dict[str, str]) -> InitReport:
    """Crée les rôles, le schéma (s'il n'existe pas encore) et les droits.

    ``admin_conn`` : connexion du compte administrateur du conteneur. ``passwords`` : mot de
    passe de chacun des rôles du projet. Rejouable : un schéma déjà présent n'est pas recréé,
    seuls les mots de passe et les droits sont remis à l'état voulu.
    """
    report = InitReport()
    with admin_conn.cursor() as cursor:
        cursor.execute(_read("000_roles.sql"))
        for role, password in passwords.items():
            cursor.execute(
                sql.SQL("ALTER ROLE {} PASSWORD {}").format(
                    sql.Identifier(role), sql.Literal(password)
                )
            )
            report.roles_configured += 1
        cursor.execute("SELECT to_regclass('public.ticket') IS NOT NULL")
        already_there = cursor.fetchone()[0]
        # Les objets appartiennent à triage_owner, pas au compte administrateur
        cursor.execute("SET ROLE triage_owner")
        if already_there:
            LOGGER.info("schéma déjà présent : 001_init.sql non rejoué")
        else:
            cursor.execute(_read("001_init.sql"))
            report.schema_created = True
        cursor.execute(_read("002_grants.sql"))
        cursor.execute("RESET ROLE")
    admin_conn.commit()
    report.tables = count_tables(admin_conn)
    return report
