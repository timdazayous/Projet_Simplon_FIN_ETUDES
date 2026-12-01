"""Crée un compte de l'API (Issue #86). Aucune inscription publique : c'est le seul moyen.

Usage :
    uv run python scripts/create_user.py --email prenom.nom@msp.example --name "Prénom Nom" \
        --role technicien --team service_desk
    uv run python scripts/create_user.py --email contact@client.example --name "Contact" \
        --role client --client-id 12

Le mot de passe est demandé sans écho (jamais en argument : il finirait dans l'historique du
terminal), ou généré avec --generate et affiché une seule fois. Rôles : client (entreprise
obligatoire), technicien (équipe facultative), responsable, administrateur.
Codes de sortie : 0 OK, 2 demande invalide ou configuration, 3 base injoignable.
"""

from __future__ import annotations

import argparse
import getpass
import secrets
import sys
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.api.accounts import AccountError, create_user  # noqa: E402
from src.api.database import engine_from_env  # noqa: E402
from src.api.models import ROLES  # noqa: E402
from src.db.connection import ConfigurationError  # noqa: E402


def ask_password() -> str:
    password = getpass.getpass("Mot de passe (12 caractères minimum, sans écho) : ")
    if getpass.getpass("Confirmer : ") != password:
        raise AccountError("les deux mots de passe diffèrent")
    return password


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--role", required=True, choices=ROLES)
    parser.add_argument("--client-id", type=int, help="entreprise (rôle client uniquement)")
    parser.add_argument("--team", help="code d'équipe (rôle technicien uniquement)")
    parser.add_argument("--generate", action="store_true", help="générer le mot de passe")
    parser.add_argument("--env-file", default=".env")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    env = {k: v for k, v in dotenv_values(args.env_file).items() if v is not None}
    try:
        engine = engine_from_env(env)
        password = secrets.token_urlsafe(16) if args.generate else ask_password()
        with Session(engine) as db:
            create_user(db, args.email, args.name, args.role, password, args.client_id, args.team)
    except (AccountError, ConfigurationError) as error:
        print(f"Refusé : {error}")
        return 2
    except OperationalError:
        print("Base injoignable (conteneur démarré ? mot de passe de triage_app ?)")
        return 3
    print(f"Compte créé : {args.email.strip().lower()} (rôle {args.role})")
    if args.generate:
        print(f"Mot de passe (affiché une seule fois, à noter maintenant) : {password}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
