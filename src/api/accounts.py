"""Création des comptes (scripts/create_user.py et scripts/create_demo_users.py).

Aucune inscription publique : seuls ces scripts, lancés par un administrateur, créent des comptes.
Les règles du rôle (entreprise pour un client, équipe pour un technicien) sont vérifiées ici avant
la base, qui les impose aussi par des contraintes ``CHECK`` (migration 004).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.api.models import (
    ROLE_CLIENT,
    ROLE_TECHNICIAN,
    ROLES,
    Client,
    Equipe,
    Utilisateur,
)
from src.api.security import MAX_PASSWORD_LENGTH, hash_password

MIN_PASSWORD_LENGTH = 12


class AccountError(Exception):
    """Demande de création de compte invalide (le message ne contient jamais le mot de passe)."""


def create_user(
    db: Session,
    email: str,
    display_name: str,
    role: str,
    password: str,
    client_id: int | None = None,
    team: str | None = None,
) -> Utilisateur:
    """Crée un compte et valide la transaction. Le mot de passe est haché (Argon2id)."""
    email = email.strip().lower()
    if "@" not in email or len(email) > 254:
        raise AccountError("courriel invalide")
    if role not in ROLES:
        raise AccountError(f"rôle inconnu (attendu : {', '.join(ROLES)})")
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise AccountError(
            f"le mot de passe doit faire {MIN_PASSWORD_LENGTH} à {MAX_PASSWORD_LENGTH} caractères"
        )
    if (role == ROLE_CLIENT) != (client_id is not None):
        raise AccountError("une entreprise est obligatoire pour le rôle client, interdite sinon")
    if team is not None and role != ROLE_TECHNICIAN:
        raise AccountError("une équipe n'est permise que pour un technicien")
    if client_id is not None and db.get(Client, client_id) is None:
        raise AccountError("entreprise introuvable")
    if team is not None and db.get(Equipe, team) is None:
        raise AccountError("équipe introuvable")
    known = select(Utilisateur.id_utilisateur).where(Utilisateur.courriel_pro == email)
    if db.scalars(known).first():
        raise AccountError("ce courriel a déjà un compte")

    user = Utilisateur(
        courriel_pro=email,
        nom_affiche=display_name.strip(),
        mot_de_passe_hache=hash_password(password),
        role=role,
        actif=True,
        id_client=client_id,
        code_equipe=team,
    )
    db.add(user)
    db.commit()
    return user
