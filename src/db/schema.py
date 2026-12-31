"""Création des rôles et du schéma PostgreSQL à partir des scripts de ``sql/schema/``.

Ordre : ``000_roles.sql`` (administrateur) puis les mots de passe, les **migrations**
(``001_init.sql``, ``003_...`` à ``007_...``, sous le rôle ``triage_owner``,
propriétaire des tables), enfin ``002_grants.sql`` (les droits), rejoué à chaque exécution.
Chaque migration n'est jouée qu'une fois : la table ``migration_jouee`` garde la liste de celles
déjà appliquées. Les mots de passe ne sont jamais dans le SQL versionné : ils sont posés ici, à
partir de l'environnement.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from psycopg2 import sql

SCHEMA_DIR = Path(__file__).resolve().parents[2] / "sql" / "schema"
# 31 tables du modèle initial, plus migration_jouee, les 2 tables de la migration 004
# et le journal d'administration (migration 007)
EXPECTED_TABLES = 35
ROLES_FILE = "000_roles.sql"
GRANTS_FILE = "002_grants.sql"
INITIAL_MIGRATION = "001_init.sql"
LOGGER = logging.getLogger(__name__)

# Suivi des migrations : créé ici et non dans un fichier numéroté, car il doit exister avant la
# première migration. Un nom de fichier par ligne, jamais de donnée.
CREATE_TRACKING_TABLE = """
CREATE TABLE IF NOT EXISTS migration_jouee (
    nom              TEXT PRIMARY KEY,
    date_application TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""


@dataclass
class InitReport:
    """Compteurs d'une initialisation (aucune donnée)."""

    roles_configured: int = 0
    schema_created: bool = False
    migrations_applied: list[str] = field(default_factory=list)
    migrations_skipped: list[str] = field(default_factory=list)
    tables: int = 0


def count_tables(conn) -> int:
    with conn.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM pg_tables WHERE schemaname = 'public'")
        return cursor.fetchone()[0]


def _read(name: str) -> str:
    return (SCHEMA_DIR / name).read_text(encoding="utf-8")


def migration_files() -> list[str]:
    """Migrations dans l'ordre : tous les ``NNN_*.sql`` sauf les rôles et les droits."""
    names = sorted(path.name for path in SCHEMA_DIR.glob("[0-9][0-9][0-9]_*.sql"))
    return [name for name in names if name not in (ROLES_FILE, GRANTS_FILE)]


def initialize(admin_conn, passwords: dict[str, str], stop_before: str | None = None) -> InitReport:
    """Crée les rôles, joue les migrations pas encore jouées, puis pose les droits.

    ``admin_conn`` : connexion du compte administrateur du conteneur. ``passwords`` : mot de
    passe de chacun des rôles du projet. Rejouable : une migration déjà jouée n'est pas rejouée,
    seuls les mots de passe et les droits sont remis à l'état voulu.

    Base créée avant le suivi des migrations (sans ``migration_jouee``) : si la table ``ticket``
    existe déjà, ``001_init.sql`` est inscrite comme jouée sans être exécutée.

    ``stop_before`` (tests) : s'arrête avant cette migration, pour reconstituer une base ancienne.
    """
    report = InitReport()
    with admin_conn.cursor() as cursor:
        cursor.execute(_read(ROLES_FILE))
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
        cursor.execute(CREATE_TRACKING_TABLE)
        cursor.execute("SELECT nom FROM migration_jouee")
        done = {row[0] for row in cursor.fetchall()}
        admin_conn.commit()
        for name in migration_files():
            if name == stop_before:
                break
            if name in done:
                report.migrations_skipped.append(name)
                continue
            if name == INITIAL_MIGRATION and already_there:
                LOGGER.info("schéma déjà présent : %s inscrite sans être rejouée", name)
                report.migrations_skipped.append(name)
            else:
                # Le SQL et son inscription sont validés ensemble, ou pas du tout
                cursor.execute(_read(name))
                report.migrations_applied.append(name)
                if name == INITIAL_MIGRATION:
                    report.schema_created = True
                LOGGER.info("migration %s jouée", name)
            cursor.execute("INSERT INTO migration_jouee (nom) VALUES (%s)", (name,))
            admin_conn.commit()
        cursor.execute(_read(GRANTS_FILE))
        cursor.execute("RESET ROLE")
    admin_conn.commit()
    report.tables = count_tables(admin_conn)
    return report
