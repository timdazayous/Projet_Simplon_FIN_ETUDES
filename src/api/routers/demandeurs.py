"""Identité d'un demandeur, déchiffrée à la demande (Issue #87).

Seul endpoint qui sort des données personnelles. Deux garde-fous :

1. réservé aux rôles responsable et administrateur (403 pour les autres) ;
2. chaque lecture réussie est inscrite dans ``journal_acces_identite`` (qui, quand, quel
   demandeur, jamais la valeur), dans la même transaction que la réponse : pas de lecture sans
   trace.
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from src.api.data_schemas import IdentiteOut
from src.api.deps import DbDep, SettingsDep, require_roles
from src.api.models import (
    ROLE_ADMIN,
    ROLE_MANAGER,
    Demandeur,
    IdentiteDemandeur,
    JournalAccesIdentite,
    Utilisateur,
)
from src.api.routers.common import AUTH_RESPONSES, INVALID, NOT_FOUND, IdPath, not_found
from src.api.schemas import ErrorResponse
from src.db.crypto import Cipher, DecryptionError, EncryptionKeyError, parse_key

LOGGER = logging.getLogger("triage.api.identite")
IDENTITY_COLUMNS = ("nom", "prenom", "courriel", "telephone")

router = APIRouter(
    prefix="/demandeurs", tags=["Identités"], responses={**AUTH_RESPONSES, **INVALID}
)

PrivilegedUser = Annotated[Utilisateur, Depends(require_roles(ROLE_MANAGER, ROLE_ADMIN))]


@router.get(
    "/{id_demandeur}/identite",
    response_model=IdentiteOut,
    summary="Identité d'un demandeur (données personnelles)",
    description=(
        "Nom, prénom, courriel et téléphone déchiffrés. **Rôles** : `responsable` et "
        "`administrateur` seulement (403 pour un technicien ou un client). Chaque lecture est "
        "inscrite au journal des accès (qui, quand, quel demandeur ; jamais la valeur). "
        "503 si la clé de déchiffrement n'est pas configurée."
    ),
    responses={
        **NOT_FOUND,
        503: {"model": ErrorResponse, "description": "Clé de déchiffrement non configurée"},
    },
)
def read_identity(
    id_demandeur: IdPath, user: PrivilegedUser, db: DbDep, settings: SettingsDep
) -> IdentiteOut:
    if settings.db_encryption_key is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="Déchiffrement indisponible"
        )
    try:
        cipher = Cipher(parse_key(settings.db_encryption_key.get_secret_value()))
    except EncryptionKeyError as error:
        LOGGER.error("clé de déchiffrement invalide")  # jamais la clé
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="Déchiffrement indisponible"
        ) from error

    requester = db.get(Demandeur, id_demandeur)
    identity = db.get(IdentiteDemandeur, id_demandeur)
    if requester is None or identity is None:
        raise not_found("Identité")
    try:
        # Le pseudonyme est le « contexte » authentifié du chiffrement (src/db/crypto.py)
        values = {
            column: None
            if getattr(identity, column) is None
            else cipher.decrypt(getattr(identity, column), f"{column}:{requester.pseudonyme}")
            for column in IDENTITY_COLUMNS
        }
    except DecryptionError as error:
        LOGGER.error("identité illisible pour le demandeur %s", id_demandeur)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="Déchiffrement indisponible"
        ) from error

    # Trace d'abord, réponse ensuite : si l'écriture échoue, rien n'est renvoyé
    db.add(JournalAccesIdentite(id_utilisateur=user.id_utilisateur, id_demandeur=id_demandeur))
    db.commit()
    return IdentiteOut(id_demandeur=id_demandeur, **values)
