"""Sessions : émission, rotation et révocation des jetons de rafraîchissement.

Principe (atelier 4 du TP Securite_JWT) : chaque connexion ouvre une **famille** de jetons. Un
rafraîchissement échange le jeton courant contre un nouveau de la même famille et marque
l'ancien comme utilisé (rotation). Si un jeton déjà utilisé (ou révoqué) revient, c'est qu'il a
fuité : on ne sait plus qui le détient, donc toute la famille est révoquée.

L'état vit en base (table ``jeton_rafraichissement``) et non en mémoire : il survit à un
redémarrage et se partage entre plusieurs processus. Seule l'empreinte SHA-256 de l'identifiant du
jeton (``jti``) est stockée, jamais le jeton lui-même.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from src.api.config import Settings
from src.api.models import JetonRafraichissement, Utilisateur
from src.api.security import (
    TYPE_REFRESH,
    InvalidTokenError,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_jti,
    new_jti,
)

LOGGER = logging.getLogger("triage.api.auth")


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int  # durée de vie du jeton d'accès, en secondes


def _issue(
    db: Session, settings: Settings, user: Utilisateur, family: uuid.UUID, now: datetime
) -> TokenPair:
    """Crée un jeton d'accès et un jeton de rafraîchissement (enregistré en base, non validé)."""
    secret = settings.api_secret_key.get_secret_value()
    jti = new_jti()
    expires_at = now + timedelta(days=settings.api_refresh_token_days)
    db.add(
        JetonRafraichissement(
            jti_hache=hash_jti(jti),
            id_famille=family,
            date_emission=now,
            date_expiration=expires_at,
            id_utilisateur=user.id_utilisateur,
        )
    )
    return TokenPair(
        access_token=create_access_token(
            user.id_utilisateur, secret, settings.api_access_token_minutes, now
        ),
        refresh_token=create_refresh_token(
            user.id_utilisateur, family, jti, secret, expires_at, now
        ),
        expires_in=settings.api_access_token_minutes * 60,
    )


def start_session(db: Session, settings: Settings, user: Utilisateur) -> TokenPair:
    """Connexion réussie : nouvelle famille, premiers jetons. Valide la transaction."""
    now = datetime.now(UTC)
    user.derniere_connexion = now
    pair = _issue(db, settings, user, uuid.uuid4(), now)
    db.commit()
    return pair


def revoke_family(db: Session, family: uuid.UUID, now: datetime) -> None:
    """Révoque tous les jetons de la famille qui ne le sont pas encore."""
    db.execute(
        update(JetonRafraichissement)
        .where(
            JetonRafraichissement.id_famille == family,
            JetonRafraichissement.date_revocation.is_(None),
        )
        .values(date_revocation=now)
    )


def revoke_user_sessions(db: Session, user_id: int, now: datetime) -> None:
    """Révoque toutes les sessions d'un compte (désactivation, changement de mot de passe)."""
    db.execute(
        update(JetonRafraichissement)
        .where(
            JetonRafraichissement.id_utilisateur == user_id,
            JetonRafraichissement.date_revocation.is_(None),
        )
        .values(date_revocation=now)
    )


class PasswordChangeRequiredError(Exception):
    """Le compte a encore son mot de passe provisoire : pas de renouvellement."""


def _read_refresh_claims(settings: Settings, token: str) -> tuple[dict, uuid.UUID]:
    claims = decode_token(token, settings.api_secret_key.get_secret_value(), TYPE_REFRESH)
    try:
        return claims, uuid.UUID(claims["family"])
    except (KeyError, ValueError) as error:
        raise InvalidTokenError from error


def rotate(db: Session, settings: Settings, token: str) -> TokenPair:
    """Échange un jeton de rafraîchissement contre une nouvelle paire.

    Lève ``InvalidTokenError`` pour tout refus (le client ne voit jamais la raison). Une
    réutilisation détectée ou un compte désactivé révoque la famille ; cette révocation est
    validée avant de lever l'erreur.
    """
    claims, family = _read_refresh_claims(settings, token)
    now = datetime.now(UTC)
    # FOR UPDATE : deux rafraîchissements simultanés avec le même jeton sont traités l'un après
    # l'autre, le second est alors vu comme une réutilisation
    stored = db.scalars(
        select(JetonRafraichissement)
        .where(JetonRafraichissement.jti_hache == hash_jti(str(claims.get("jti", ""))))
        .with_for_update()
    ).one_or_none()
    if stored is None or stored.id_famille != family or str(stored.id_utilisateur) != claims["sub"]:
        raise InvalidTokenError

    if stored.date_utilisation is not None or stored.date_revocation is not None:
        # Jeton déjà échangé ou révoqué qui revient : la famille entière est coupée
        revoke_family(db, family, now)
        db.commit()
        LOGGER.warning(
            "réutilisation d'un jeton de rafraîchissement : famille=%s utilisateur=%s",
            family,
            stored.id_utilisateur,
        )
        raise InvalidTokenError

    user = db.get(Utilisateur, stored.id_utilisateur)
    if stored.date_expiration <= now or user is None or not user.actif:
        revoke_family(db, family, now)
        db.commit()
        raise InvalidTokenError
    if user.doit_changer_mot_de_passe:
        raise PasswordChangeRequiredError  # le jeton n'est pas consommé

    stored.date_utilisation = now
    pair = _issue(db, settings, user, family, now)
    db.commit()
    return pair


def logout(db: Session, settings: Settings, token: str) -> None:
    """Déconnexion : révoque la famille du jeton présenté. Un jeton invalide lève l'erreur."""
    claims, family = _read_refresh_claims(settings, token)
    stored = db.scalars(
        select(JetonRafraichissement).where(
            JetonRafraichissement.jti_hache == hash_jti(str(claims.get("jti", "")))
        )
    ).one_or_none()
    if stored is None or stored.id_famille != family:
        raise InvalidTokenError
    revoke_family(db, family, datetime.now(UTC))
    db.commit()
