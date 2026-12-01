"""Chiffrement réversible AES-GCM des données personnelles, côté application (Issue #82).

Les colonnes chiffrées de la base (``identite_demandeur`` et ``evenement_original``) sont de type
``BYTEA`` : PostgreSQL ne voit que des octets illisibles. La clé n'est jamais en base : elle vient
de la variable d'environnement ``DB_ENCRYPTION_KEY`` (fichier ``.env``). Sans elle, un vol de la
base ne révèle aucune identité.

Format d'une valeur chiffrée : ``nonce (12 octets) || texte chiffré || étiquette d'authentification
(16 octets)``. Le nonce est tiré au hasard à chaque chiffrement et stocké avec le chiffré : il
n'est pas secret, mais il ne doit jamais servir deux fois avec la même clé.

Les « données associées » (AAD) lient le chiffré à son emplacement (colonne et pseudonyme du
demandeur) : recopier un chiffré dans une autre ligne fait échouer le déchiffrement.

Alternative écartée : ``pgcrypto`` (chiffrement dans PostgreSQL). La clé et le texte en clair
passeraient alors dans les requêtes SQL, donc dans les journaux du serveur ; avec AES-GCM côté
application, la base ne les voit jamais.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEY_VARIABLE = "DB_ENCRYPTION_KEY"
KEY_BYTES = 32  # AES-256
NONCE_BYTES = 12  # taille recommandée pour GCM
TAG_BYTES = 16
KEY_COMMAND = 'uv run python -c "import secrets; print(secrets.token_hex(32))"'


class EncryptionKeyError(Exception):
    """Clé absente ou invalide (le message ne contient jamais la clé)."""


class DecryptionError(Exception):
    """Déchiffrement impossible : mauvaise clé, données modifiées ou autre emplacement."""


def parse_key(value: str | None) -> bytes:
    """Clé de 256 bits à partir de ses 64 caractères hexadécimaux."""
    if not value:
        raise EncryptionKeyError(f"{KEY_VARIABLE} est vide (génération : {KEY_COMMAND})")
    try:
        key = bytes.fromhex(value.strip())
    except ValueError as error:
        raise EncryptionKeyError(f"{KEY_VARIABLE} doit être de l'hexadécimal") from error
    if len(key) != KEY_BYTES:
        raise EncryptionKeyError(f"{KEY_VARIABLE} doit faire {KEY_BYTES * 2} caractères hexa")
    return key


def key_from_env(env: Mapping[str, str] | None = None) -> bytes:
    env = os.environ if env is None else env
    return parse_key(env.get(KEY_VARIABLE))


class Cipher:
    """Chiffre et déchiffre des textes avec AES-256-GCM. La clé est masquée dans ``repr``."""

    def __init__(self, key: bytes) -> None:
        if len(key) != KEY_BYTES:
            raise EncryptionKeyError(f"la clé doit faire {KEY_BYTES} octets")
        self._aead = AESGCM(key)

    def __repr__(self) -> str:
        return "Cipher(key=<hidden>)"

    def encrypt(self, text: str, context: str) -> bytes:
        """Texte chiffré ; ``context`` (ex. ``courriel:p-ab12``) est authentifié, non chiffré."""
        nonce = os.urandom(NONCE_BYTES)
        return nonce + self._aead.encrypt(nonce, text.encode("utf-8"), context.encode("utf-8"))

    def decrypt(self, blob: bytes, context: str) -> str:
        """Texte en clair ; ``DecryptionError`` si la clé, le contexte ou les octets diffèrent."""
        blob = bytes(blob)  # psycopg2 renvoie un memoryview pour BYTEA
        if len(blob) < NONCE_BYTES + TAG_BYTES:
            raise DecryptionError("valeur chiffrée trop courte")
        nonce, encrypted = blob[:NONCE_BYTES], blob[NONCE_BYTES:]
        try:
            plain = self._aead.decrypt(nonce, encrypted, context.encode("utf-8"))
        except InvalidTag as error:
            raise DecryptionError("clé, contexte ou données invalides") from error
        return plain.decode("utf-8")
