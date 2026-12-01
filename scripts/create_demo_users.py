"""Crée les comptes de démonstration de l'API : un par rôle, dont deux clients (Issue #86).

Usage :
    uv run python scripts/create_demo_users.py

Les mots de passe sont générés au hasard et affichés UNE SEULE FOIS : les noter tout de suite
(gestionnaire de mots de passe). Ils ne sont écrits nulle part. Un compte qui existe déjà est
laissé tel quel (son mot de passe ne change pas). Les deux comptes client sont rattachés aux deux
premières entreprises de la base ; ils servent à démontrer qu'un client ne voit que ses tickets.
Les courriels (@demo.msp.example) sont fictifs.
Codes de sortie : 0 OK, 2 configuration ou données manquantes, 3 base injoignable.
"""

from __future__ import annotations

import argparse
import secrets
import sys
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.api.accounts import create_user  # noqa: E402
from src.api.database import engine_from_env  # noqa: E402
from src.api.models import (  # noqa: E402
    ROLE_ADMIN,
    ROLE_CLIENT,
    ROLE_MANAGER,
    ROLE_TECHNICIAN,
    Client,
    Equipe,
    Utilisateur,
)
from src.db.connection import ConfigurationError  # noqa: E402

DOMAIN = "demo.msp.example"
DEFAULT_TEAM = "service_desk"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--env-file", default=".env")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    env = {k: v for k, v in dotenv_values(args.env_file).items() if v is not None}
    try:
        engine = engine_from_env(env)
        created = 0
        with Session(engine) as db:
            clients = db.scalars(select(Client).order_by(Client.id_client).limit(2)).all()
            if len(clients) < 2:
                print("Il faut au moins deux entreprises en base (import des données agrégées).")
                return 2
            team = db.get(Equipe, DEFAULT_TEAM)
            accounts = [
                ("client1", "Démo client 1", ROLE_CLIENT, clients[0].id_client, None),
                ("client2", "Démo client 2", ROLE_CLIENT, clients[1].id_client, None),
                ("technicien", "Démo technicien", ROLE_TECHNICIAN, None, team and team.code),
                ("responsable", "Démo responsable", ROLE_MANAGER, None, None),
                ("administrateur", "Démo administrateur", ROLE_ADMIN, None, None),
            ]
            for local, name, role, client_id, team_code in accounts:
                email = f"{local}@{DOMAIN}"
                exists = db.scalars(
                    select(Utilisateur.id_utilisateur).where(Utilisateur.courriel_pro == email)
                ).first()
                if exists:
                    print(f"{email} : existe déjà, inchangé")
                    continue
                password = secrets.token_urlsafe(16)
                create_user(db, email, name, role, password, client_id, team_code)
                created += 1
                print(f"{email} ({role}) : mot de passe {password}")
    except ConfigurationError as error:
        print(f"Configuration invalide : {error}")
        return 2
    except OperationalError:
        print("Base injoignable (conteneur démarré ? mot de passe de triage_app ?)")
        return 3
    if created:
        print("Notez ces mots de passe maintenant : ils ne seront plus affichés.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
