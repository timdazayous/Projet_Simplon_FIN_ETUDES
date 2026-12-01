"""Montre une identité fictive chiffrée en base, puis déchiffrée par l'application (Issue #82).

Usage :
    uv run python scripts/show_encrypted_identity.py

Sert de preuve pour la compétence C4 (colonne chiffrée, lecture par l'application). Prend le
premier demandeur par pseudonyme ; les identités importées sont toutes fictives (courriels en
``.test``). Se connecte avec le rôle triage_app et la clé DB_ENCRYPTION_KEY du fichier .env.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import psycopg2
from dotenv import dotenv_values

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db.connection import ConfigurationError, connect_as  # noqa: E402
from src.db.crypto import Cipher, DecryptionError, EncryptionKeyError, key_from_env  # noqa: E402
from src.db.importer import IDENTITY_COLUMNS, fetch_identity  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--env-file", default=".env")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    env = {k: v for k, v in dotenv_values(args.env_file).items() if v is not None}
    try:
        cipher = Cipher(key_from_env(env))
        conn = connect_as("triage_app", env)
    except (ConfigurationError, EncryptionKeyError) as error:
        print(f"Configuration invalide : {error}")
        return 2
    except psycopg2.OperationalError:
        print("Base injoignable (conteneur démarré ? mot de passe de triage_app ?)")
        return 3
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT d.pseudonyme, " + ", ".join(f"i.{c}" for c in IDENTITY_COLUMNS) + " "
                "FROM demandeur d JOIN identite_demandeur i USING (id_demandeur) "
                "ORDER BY d.pseudonyme LIMIT 1"
            )
            row = cursor.fetchone()
            if row is None:
                print("Aucune identité en base : lancer scripts/import_aggregated.py d'abord")
                return 1
            pseudonym = row[0]
            print(f"Pseudonyme (HMAC) : {pseudonym}")
            print("En base (octets chiffrés, début en hexadécimal) :")
            for column, blob in zip(IDENTITY_COLUMNS, row[1:], strict=True):
                print(f"  {column:10} {bytes(blob)[:16].hex()}...  ({len(bytes(blob))} octets)")
            print("Lu par l'application, avec la clé (identité fictive) :")
            for column, value in fetch_identity(cursor, cipher, pseudonym).items():
                print(f"  {column:10} {value}")
    except DecryptionError:
        print("Déchiffrement impossible : la clé DB_ENCRYPTION_KEY n'est pas celle de l'import")
        return 4
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
