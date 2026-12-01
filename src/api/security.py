"""Mots de passe (Argon2id) et jetons JWT (HS256).

Choix, comme dans le TP Securite_JWT (ateliers 3 à 5) :

- PyJWT pour signer et vérifier ; la liste d'algorithmes acceptés est **fixée** (``["HS256"]``) :
  un jeton ``alg: none`` ou signé en RS256 est refusé (atelier 3, confusion d'algorithme) ;
- chaque jeton porte un ``type`` (``access`` ou ``refresh``) : un jeton de rafraîchissement ne
  peut pas servir d'accès, et inversement ;
- mots de passe hachés en Argon2id par ``pwdlib`` (le TP utilisait bcrypt : Argon2id est le choix
  acté du projet, CLAUDE.md).
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

ALGORITHM = "HS256"
TYPE_ACCESS = "access"
TYPE_REFRESH = "refresh"
MAX_PASSWORD_LENGTH = 256  # au-delà, on ne calcule pas : un Argon2 sur un texte énorme coûte cher

_password_hash = PasswordHash((Argon2Hasher(),))
# Haché « leurre » : vérifié quand le compte n'existe pas, pour que la durée de la réponse ne
# révèle pas l'existence du compte (anti-énumération, atelier 5). Fabriqué au démarrage avec les
# mêmes paramètres que les vrais hachés, à partir d'un texte aléatoire jamais conservé.
_DUMMY_HASH = _password_hash.hash(secrets.token_urlsafe(24))


def hash_password(password: str) -> str:
    return _password_hash.hash(password)


def verify_password(password: str, stored_hash: str | None) -> bool:
    """Vrai si le mot de passe correspond. Prend le même temps quel que soit le cas.

    Haché absent ou invalide (compte anonymisé, haché vide) : on vérifie le haché leurre et on
    répond faux.
    """
    if len(password) > MAX_PASSWORD_LENGTH:
        return False
    if not stored_hash:
        _password_hash.verify(password, _DUMMY_HASH)
        return False
    try:
        return _password_hash.verify(password, stored_hash)
    except Exception:  # haché illisible : même réponse qu'un mauvais mot de passe
        _password_hash.verify(password, _DUMMY_HASH)
        return False


def verify_dummy(password: str) -> None:
    """Dépense le même temps qu'une vraie vérification (compte inconnu)."""
    verify_password(password, None)


def hash_jti(jti: str) -> str:
    """Empreinte SHA-256 de l'identifiant d'un jeton : c'est elle qu'on range en base."""
    return hashlib.sha256(jti.encode("utf-8")).hexdigest()


def new_jti() -> str:
    return uuid.uuid4().hex


def _encode(claims: dict, secret: str) -> str:
    return jwt.encode(claims, secret, algorithm=ALGORITHM)


def create_access_token(
    user_id: int, secret: str, minutes: int, now: datetime | None = None
) -> str:
    now = now or datetime.now(UTC)
    return _encode(
        {
            "sub": str(user_id),
            "type": TYPE_ACCESS,
            "iat": now,
            "exp": now + timedelta(minutes=minutes),
        },
        secret,
    )


def create_refresh_token(
    user_id: int, family: uuid.UUID, jti: str, secret: str, expires_at: datetime, now: datetime
) -> str:
    return _encode(
        {
            "sub": str(user_id),
            "type": TYPE_REFRESH,
            "family": str(family),
            "jti": jti,
            "iat": now,
            "exp": expires_at,
        },
        secret,
    )


class InvalidTokenError(Exception):
    """Jeton falsifié, expiré ou du mauvais type (le détail n'est jamais donné au client)."""


def decode_token(token: str, secret: str, expected_type: str) -> dict:
    """Vérifie la signature, l'algorithme, l'expiration et le type ; retourne les revendications."""
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            options={"require": ["exp", "iat", "sub", "type"]},
        )
    except jwt.PyJWTError as error:
        raise InvalidTokenError from error
    if claims.get("type") != expected_type:
        raise InvalidTokenError
    return claims
