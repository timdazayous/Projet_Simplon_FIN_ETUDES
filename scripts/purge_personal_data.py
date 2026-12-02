"""Purge RGPD mensuelle des données personnelles (Issue #76).

Usage :
    uv run python scripts/purge_personal_data.py --dry-run   # compte sans rien modifier
    uv run python scripts/purge_personal_data.py             # purge réelle

À lancer UNE FOIS PAR MOIS (procédure : docs/donnees/modele-donnees.md). Règles :
identité d'un demandeur supprimée 3 ans après son dernier ticket ; contenu original des messages
supprimé 3 ans après la clôture du ticket ; compte utilisateur désactivé depuis plus d'un an
anonymisé. Un ticket résolu mais jamais clos est lu comme clos après 30 jours ; un demandeur sans
ticket est purgé 3 ans après sa création. Se connecte avec le rôle triage_app (variables
POSTGRES_* du fichier .env).
Le rapport ne contient que des compteurs, jamais de contenu ni d'identité.
Codes de sortie : 0 OK, 2 configuration invalide, 3 base injoignable, 4 erreur SQL.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import psycopg2
from dotenv import dotenv_values

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db.connection import ConfigurationError, connect_as  # noqa: E402
from src.db.purge import purge  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="compte sans rien modifier")
    parser.add_argument("--env-file", default=".env")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    env = {k: v for k, v in dotenv_values(args.env_file).items() if v is not None}
    try:
        conn = connect_as("triage_app", env)
    except ConfigurationError as error:
        print(f"Configuration invalide : {error}")
        return 2
    except psycopg2.OperationalError:
        print("Base injoignable (conteneur démarré ? mot de passe de triage_app ?)")
        return 3

    try:
        counts = purge(conn, dry_run=args.dry_run)
        if args.dry_run:
            conn.rollback()
        else:
            conn.commit()
    except psycopg2.Error as error:
        conn.rollback()
        print(f"Erreur SQL : {error.pgcode} {type(error).__name__}")
        return 4
    finally:
        conn.close()

    print(
        "Mode : simulation (--dry-run), rien n'est modifié"
        if args.dry_run
        else "Mode : purge réelle"
    )
    for name, value in counts.items():
        print(f"{name} : {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
