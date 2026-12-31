"""Comptes : création, modification, désactivation et changement de mot de passe.

Utilisé par les scripts (``create_user.py``, ``create_demo_users.py``) et par les endpoints
d'administration (Issue #114). Les règles du rôle (entreprise pour un client, équipe pour un
technicien) sont vérifiées ici avant la base, qui les impose aussi par des contraintes ``CHECK``
(migration 004). Les actions faites par l'API sont inscrites au ``journal_administration`` dans la
même transaction que la modification : pas de changement sans trace.

Les messages d'erreur ne contiennent jamais de valeur reçue (ni courriel ni mot de passe).
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.api.models import (
    ROLE_ADMIN,
    ROLE_CLIENT,
    ROLE_TECHNICIAN,
    ROLES,
    Client,
    Equipe,
    JournalAdministration,
    Utilisateur,
)
from src.api.security import MAX_PASSWORD_LENGTH, hash_password, verify_password
from src.api.sessions import revoke_user_sessions

MIN_PASSWORD_LENGTH = 12
# Nom et courriel posés par la purge RGPD (src/db/purge.py) sur un compte anonymisé
ANONYMISED_PREFIX = "Utilisateur supprimé n° "

ACTION_CREATE = "creation"
ACTION_UPDATE = "modification"
ACTION_DEACTIVATE = "desactivation"
ACTION_PASSWORD = "changement_mot_de_passe"


class AccountError(Exception):
    """Demande invalide (le message ne contient jamais le mot de passe)."""


class AccountConflictError(AccountError):
    """La demande est valide mais contredit l'état actuel (courriel pris, dernier admin...)."""


class AccountNotFoundError(AccountError):
    """Aucun compte avec cet identifiant."""


class ActorNotAllowedError(AccountError):
    """L'appelant a perdu son rôle d'administrateur entre-temps."""


EMAIL_TAKEN = "ce courriel a déjà un compte"
LAST_ADMIN = (
    "action refusée : c'est le dernier compte administrateur actif. Créez ou désignez d'abord "
    "un autre administrateur"
)


def check_role_rules(db: Session, role: str, client_id: int | None, team: str | None) -> None:
    """Vérifie la combinaison rôle, entreprise, équipe et l'existence des deux dernières."""
    if role not in ROLES:
        raise AccountError(f"rôle inconnu (attendu : {', '.join(ROLES)})")
    if (role == ROLE_CLIENT) != (client_id is not None):
        raise AccountError("une entreprise est obligatoire pour le rôle client, interdite sinon")
    if team is not None and role != ROLE_TECHNICIAN:
        raise AccountError("une équipe n'est permise que pour un technicien")
    if client_id is not None and db.get(Client, client_id) is None:
        raise AccountError("entreprise introuvable")
    if team is not None and db.get(Equipe, team) is None:
        raise AccountError("équipe introuvable")


def _check_password_length(password: str) -> None:
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise AccountError(
            f"le mot de passe doit faire {MIN_PASSWORD_LENGTH} à {MAX_PASSWORD_LENGTH} caractères"
        )


def _log_action(
    db: Session, action: str, author_id: int, account_id: int, fields: list[str]
) -> None:
    """Ajoute la ligne du journal (noms des champs seulement), sans valider la transaction."""
    db.add(
        JournalAdministration(
            action=action, id_auteur=author_id, id_compte=account_id, champs=sorted(fields)
        )
    )


def create_user(
    db: Session,
    email: str,
    display_name: str,
    role: str,
    password: str,
    client_id: int | None = None,
    team: str | None = None,
    must_change_password: bool = False,
    author_id: int | None = None,
) -> Utilisateur:
    """Crée un compte et valide la transaction. Le mot de passe est haché (Argon2id).

    ``author_id`` : administrateur qui crée le compte par l'API ; la création est alors
    journalisée. Les scripts, lancés sur le serveur, n'en ont pas.
    """
    email = email.strip().lower()
    if "@" not in email or len(email) > 254:
        raise AccountError("courriel invalide")
    _check_password_length(password)
    check_role_rules(db, role, client_id, team)
    known = select(Utilisateur.id_utilisateur).where(Utilisateur.courriel_pro == email)
    if db.scalars(known).first():
        raise AccountConflictError(EMAIL_TAKEN)

    user = Utilisateur(
        courriel_pro=email,
        nom_affiche=display_name.strip(),
        mot_de_passe_hache=hash_password(password),
        role=role,
        actif=True,
        doit_changer_mot_de_passe=must_change_password,
        id_client=client_id,
        code_equipe=team,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError as error:
        # Deux créations simultanées avec le même courriel : la contrainte UNIQUE tranche
        db.rollback()
        if error.orig.diag.constraint_name == "utilisateur_courriel_pro_key":
            raise AccountConflictError(EMAIL_TAKEN) from None
        raise
    if author_id is not None:
        fields = ["courriel_pro", "nom_affiche", "role", "mot_de_passe"]
        fields += ["id_client"] if client_id is not None else []
        fields += ["code_equipe"] if team is not None else []
        _log_action(db, ACTION_CREATE, author_id, user.id_utilisateur, fields)
    db.commit()
    return user


def generate_password() -> str:
    """Mot de passe provisoire : 22 caractères tirés au hasard (128 bits)."""
    return secrets.token_urlsafe(16)


def _lock_active_admins(db: Session, author_id: int) -> set[int]:
    """Verrouille les administrateurs actifs jusqu'à la fin de la transaction.

    C'est ce qui protège le « dernier administrateur » : deux demandes simultanées passent l'une
    après l'autre, et la seconde relit la liste à jour. ``FOR NO KEY UPDATE`` (``key_share``)
    n'empêche pas les insertions qui référencent ces comptes (jetons, journaux). Toujours dans
    l'ordre des identifiants, pour éviter un interblocage.
    """
    admins = set(
        db.scalars(
            select(Utilisateur.id_utilisateur)
            .where(Utilisateur.role == ROLE_ADMIN, Utilisateur.actif)
            .order_by(Utilisateur.id_utilisateur)
            .with_for_update(key_share=True)
        )
    )
    if author_id not in admins:
        raise ActorNotAllowedError("Droits insuffisants")
    return admins


def _lock_user(db: Session, user_id: int) -> Utilisateur:
    """Compte relu en base (et non dans le cache de la session) et verrouillé."""
    user = db.get(Utilisateur, user_id, populate_existing=True, with_for_update={"key_share": True})
    if user is None:
        raise AccountNotFoundError("compte introuvable")
    return user


def update_user(db: Session, author_id: int, user_id: int, changes: dict) -> Utilisateur:
    """Modifie nom affiché, rôle, équipe ou entreprise (seules les clés présentes changent)."""
    admins = _lock_active_admins(db, author_id)
    user = _lock_user(db, user_id)
    if user.courriel_pro == f"{ANONYMISED_PREFIX}{user.id_utilisateur}":
        # Réécrire un nom sur un compte anonymisé y remettrait une donnée personnelle
        raise AccountConflictError("ce compte est anonymisé : il ne peut plus être modifié")

    after = {name: getattr(user, name) for name in ("role", "id_client", "code_equipe")}
    after.update(changes)
    check_role_rules(db, after["role"], after["id_client"], after["code_equipe"])
    if admins == {user_id} and after["role"] != ROLE_ADMIN:
        raise AccountConflictError(LAST_ADMIN)

    changed = [name for name, value in changes.items() if getattr(user, name) != value]
    if changed:
        for name in changed:
            setattr(user, name, changes[name])
        _log_action(db, ACTION_UPDATE, author_id, user_id, changed)
    db.commit()
    return user


def deactivate_user(db: Session, author_id: int, user_id: int) -> Utilisateur:
    """Désactive un compte et révoque ses sessions. Le compte n'est jamais supprimé.

    Rejouable : un compte déjà désactivé garde sa date (la purge RGPD compte à partir d'elle).
    """
    admins = _lock_active_admins(db, author_id)
    user = _lock_user(db, user_id)
    if admins == {user_id}:
        raise AccountConflictError(LAST_ADMIN)
    now = datetime.now(UTC)
    if user.actif:
        user.actif = False
        user.date_desactivation = now
        _log_action(db, ACTION_DEACTIVATE, author_id, user_id, ["actif"])
    revoke_user_sessions(db, user_id, now)
    db.commit()
    return user


def change_password(db: Session, user_id: int, current: str, new: str) -> None:
    """L'utilisateur change son mot de passe : toutes ses sessions sont révoquées."""
    user = _lock_user(db, user_id)
    if not verify_password(current, user.mot_de_passe_hache):
        raise AccountError("mot de passe actuel incorrect")
    _check_password_length(new)
    if new == current:
        raise AccountError("le nouveau mot de passe doit être différent de l'actuel")
    user.mot_de_passe_hache = hash_password(new)
    user.doit_changer_mot_de_passe = False
    _log_action(db, ACTION_PASSWORD, user_id, user_id, ["mot_de_passe"])
    revoke_user_sessions(db, user_id, datetime.now(UTC))
    db.commit()
