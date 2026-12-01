"""Importe les données agrégées dans PostgreSQL (Issue #82).

Usage :
    uv run python scripts/import_aggregated.py --dry-run --limit 5000
    uv run python scripts/import_aggregated.py

Lit data/processed/aggregated/{tickets,products}.parquet. Se connecte avec le rôle triage_app
(variables POSTGRES_* du fichier .env), jamais avec le compte administrateur. Rejouable : relancé,
il n'ajoute aucun doublon (clé : reference_origine). Le rapport ne contient que des compteurs, la
durée et la mémoire au plus haut : jamais de texte de ticket ni d'identité.
Procédure complète : IMPORT.md à la racine du dépôt.
Codes de sortie : 0 OK, 2 configuration, 3 base injoignable, 4 erreur SQL, 5 fichier d'entrée
absent ou périmé, 6 un autre import est en cours.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import psycopg2
from dotenv import dotenv_values

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.data.pseudonymize import KEY_VARIABLE, MIN_KEY_LENGTH, Pseudonymizer  # noqa: E402
from src.db.connection import ConfigurationError, connect_as  # noqa: E402
from src.db.crypto import Cipher, EncryptionKeyError, key_from_env  # noqa: E402
from src.db.importer import (  # noqa: E402
    DEFAULT_INPUT_DIR,
    ImportBusyError,
    ImportInputError,
    run_import,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input-dir", type=Path, default=DEFAULT_INPUT_DIR)
    parser.add_argument("--env-file", default=".env")
    parser.add_argument("--limit", type=int, help="n'importer que les N premiers tickets (essai)")
    parser.add_argument(
        "--dry-run", action="store_true", help="tout exécuter puis annuler : la base ne change pas"
    )
    parser.add_argument("--seed", type=int, default=42, help="graine des clients fictifs (42)")
    parser.add_argument("--report", type=Path, help="écrire le rapport (compteurs) en JSON")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    if args.limit is not None and args.limit < 1:
        print("--limit doit être un nombre positif")
        return 2
    env = {k: v for k, v in dotenv_values(args.env_file).items() if v is not None}
    pseudonym_key = env.get(KEY_VARIABLE, "")
    if len(pseudonym_key) < MIN_KEY_LENGTH:
        print(f"{KEY_VARIABLE} absente ou trop courte dans {args.env_file}")
        return 2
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
        report = run_import(
            conn,
            Pseudonymizer(pseudonym_key),
            cipher,
            input_dir=args.input_dir,
            seed=args.seed,
            limit=args.limit,
            dry_run=args.dry_run,
        )
    except ImportInputError as error:
        print(f"Entrée invalide : {error}")
        return 5
    except ImportBusyError as error:
        print(str(error))
        return 6
    except psycopg2.Error as error:
        # Seulement le code SQL : le message de PostgreSQL peut citer une valeur
        print(f"Erreur SQL, le lot en cours est annulé : {error.pgcode} {type(error).__name__}")
        return 4
    finally:
        conn.close()

    summary = report.as_dict()
    mode = "ESSAI (rien n'est enregistré)" if report.dry_run else "import terminé"
    print(f"{mode} : {summary['duration_seconds']} s, mémoire au plus haut {report.rss_peak_mb} Mo")
    for name, count in summary["counters"].items():
        print(f"  {name} : {count}")
    if args.report:
        args.report.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
