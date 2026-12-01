"""Charge la taxonomie, le routage, les contrats et les SLA en base (Issue #76).

Usage :
    uv run python scripts/load_taxonomy.py

Sens unique : config/taxonomy.yaml et config/contracts.yaml vers PostgreSQL. Idempotent : relancé
sans changement du YAML, il ne modifie aucune ligne. Se connecte avec le rôle triage_app
(variables POSTGRES_* du fichier .env). Rapport : nombre de lignes modifiées par table.
Codes de sortie : 0 OK, 2 configuration ou YAML invalide, 3 base injoignable, 4 erreur SQL.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import psycopg2
import yaml
from dotenv import dotenv_values

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.data.taxonomy import DEFAULT_TAXONOMY_PATH, load_taxonomy  # noqa: E402
from src.db.connection import ConfigurationError, connect_as  # noqa: E402
from src.db.taxonomy_loader import (  # noqa: E402
    DEFAULT_CONTRACTS_PATH,
    InvalidContractsError,
    load_contracts,
    load_reference_data,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--taxonomy", type=Path, default=DEFAULT_TAXONOMY_PATH)
    parser.add_argument("--contracts", type=Path, default=DEFAULT_CONTRACTS_PATH)
    parser.add_argument("--env-file", default=".env")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    # Initialisation : lecture et validation des deux fichiers avant de toucher la base
    try:
        taxonomy = load_taxonomy(args.taxonomy)
        contracts = load_contracts(args.contracts, taxonomy.priorities)
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError, InvalidContractsError) as e:
        print(f"Fichier YAML invalide ou introuvable : {type(e).__name__}")
        return 2
    env = {k: v for k, v in dotenv_values(args.env_file).items() if v is not None}
    try:
        conn = connect_as("triage_app", env)
    except ConfigurationError as error:
        print(f"Configuration invalide : {error}")
        return 2
    except psycopg2.OperationalError:
        print("Base injoignable (conteneur démarré ? mot de passe de triage_app ?)")
        return 3

    # Traitement : une seule transaction
    try:
        changes = load_reference_data(conn, taxonomy, contracts)
        conn.commit()
    except psycopg2.Error as error:
        conn.rollback()
        print(f"Erreur SQL, rien n'a été modifié : {error.pgcode} {type(error).__name__}")
        return 4
    finally:
        conn.close()

    # Fin : rapport de compteurs
    print(f"Lignes modifiées : {sum(changes.values())}")
    for table, count in sorted(changes.items()):
        print(f"  {table} : {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
