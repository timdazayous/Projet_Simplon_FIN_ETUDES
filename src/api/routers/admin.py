"""Administration des comptes (Issue #114, partie API de l'US-14).

Réservée au rôle ``administrateur`` (OWASP API5 : contrôle d'accès par fonction). Il n'y a pas de
``DELETE`` : un compte se désactive, puis la purge RGPD l'anonymise un an après. Le supprimer
casserait la trace de ses décisions et de ses actions.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select

from src.api import accounts
from src.api.data_schemas import Page
from src.api.deps import DbDep, require_roles
from src.api.models import ROLE_ADMIN, Utilisateur
from src.api.params import PageDep, count_rows, paginate
from src.api.routers.common import AUTH_RESPONSES, IdPath, not_found
from src.api.schemas import (
    AccountCreate,
    AccountCreated,
    AccountOut,
    AccountUpdate,
    ErrorResponse,
)

AdminUser = Annotated[Utilisateur, Depends(require_roles(ROLE_ADMIN))]

ROLES_NOTE = (
    " **Rôle** : `administrateur` seulement (403 pour `client`, `technicien`, `responsable`)."
)
NOT_FOUND_ACCOUNT = {404: {"model": ErrorResponse, "description": "Compte inexistant"}}
INVALID_BODY = {
    422: {
        "description": "Champ absent, inconnu ou invalide, combinaison rôle, équipe et "
        "entreprise interdite, équipe ou entreprise introuvable"
    }
}

router = APIRouter(prefix="/admin/utilisateurs", tags=["Administration"], responses=AUTH_RESPONSES)


def _http_error(error: accounts.AccountError) -> HTTPException:
    if isinstance(error, accounts.AccountNotFoundError):
        return not_found("Compte")
    if isinstance(error, accounts.ActorNotAllowedError):
        return HTTPException(status.HTTP_403_FORBIDDEN, detail=str(error))
    if isinstance(error, accounts.AccountConflictError):
        return HTTPException(status.HTTP_409_CONFLICT, detail=str(error))
    return HTTPException(422, detail=str(error))


@router.get(
    "",
    response_model=Page[AccountOut],
    summary="Liste des comptes",
    description="Liste paginée, par identifiant, sans aucun mot de passe ni haché." + ROLES_NOTE,
    responses={422: {"description": "Pagination invalide"}},
)
def list_accounts(_: AdminUser, db: DbDep, page: PageDep):
    statement = select(Utilisateur).order_by(Utilisateur.id_utilisateur)
    return Page[AccountOut](
        items=db.scalars(paginate(statement, page)).all(),
        total=count_rows(db, statement),
        page=page.page,
        page_size=page.page_size,
    )


@router.get(
    "/{id_utilisateur}",
    response_model=AccountOut,
    summary="Détail d'un compte",
    description="Un compte, sans mot de passe ni haché." + ROLES_NOTE,
    responses={**NOT_FOUND_ACCOUNT, 422: {"description": "Identifiant invalide"}},
)
def read_account(id_utilisateur: IdPath, _: AdminUser, db: DbDep):
    user = db.get(Utilisateur, id_utilisateur)
    if user is None:
        raise not_found("Compte")
    return user


@router.post(
    "",
    response_model=AccountCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Créer un compte",
    description=(
        "Crée un compte avec un mot de passe provisoire tiré au hasard, **renvoyé une seule "
        "fois** dans cette réponse (seul son haché Argon2id est gardé). Tant qu'il n'est pas "
        "changé (`POST /api/v1/auth/mot-de-passe`), le compte n'ouvre rien d'autre. Entreprise "
        "obligatoire pour un `client` et interdite sinon ; équipe permise au seul `technicien`. "
        "La création est journalisée." + ROLES_NOTE
    ),
    responses={
        409: {"model": ErrorResponse, "description": "Courriel déjà utilisé"},
        **INVALID_BODY,
    },
)
def create_account(body: AccountCreate, admin: AdminUser, db: DbDep) -> AccountCreated:
    password = accounts.generate_password()
    try:
        user = accounts.create_user(
            db,
            body.courriel_pro,
            body.nom_affiche,
            body.role,
            password,
            client_id=body.id_client,
            team=body.code_equipe,
            must_change_password=True,
            author_id=admin.id_utilisateur,
        )
    except accounts.AccountError as error:
        raise _http_error(error) from None
    return AccountCreated(
        **AccountOut.model_validate(user).model_dump(), mot_de_passe_provisoire=password
    )


@router.patch(
    "/{id_utilisateur}",
    response_model=AccountOut,
    summary="Modifier un compte",
    description=(
        "Modifie le nom affiché, le rôle, l'équipe ou l'entreprise ; seuls les champs envoyés "
        "changent, et tout autre champ est refusé (422). En changeant de rôle, envoyer "
        "`code_equipe` ou `id_client` à `null` s'ils ne sont plus permis. Le changement "
        "s'applique dès la requête suivante du compte, même avec un jeton déjà émis. "
        "La modification est journalisée (noms des champs, jamais les valeurs)." + ROLES_NOTE
    ),
    responses={
        **NOT_FOUND_ACCOUNT,
        409: {
            "model": ErrorResponse,
            "description": "Dernier administrateur actif, ou compte anonymisé",
        },
        **INVALID_BODY,
    },
)
def update_account(id_utilisateur: IdPath, body: AccountUpdate, admin: AdminUser, db: DbDep):
    try:
        return accounts.update_user(
            db, admin.id_utilisateur, id_utilisateur, body.model_dump(exclude_unset=True)
        )
    except accounts.AccountError as error:
        raise _http_error(error) from None


@router.post(
    "/{id_utilisateur}/desactivation",
    response_model=AccountOut,
    summary="Désactiver un compte",
    description=(
        "La connexion est refusée et toutes les sessions sont révoquées. Le compte n'est "
        "**jamais supprimé** : la purge RGPD l'anonymise un an après. Rejouable sans effet "
        "sur un compte déjà désactivé. La désactivation est journalisée." + ROLES_NOTE
    ),
    responses={
        **NOT_FOUND_ACCOUNT,
        409: {"model": ErrorResponse, "description": "Dernier administrateur actif"},
        422: {"description": "Identifiant invalide"},
    },
)
def deactivate_account(id_utilisateur: IdPath, admin: AdminUser, db: DbDep):
    try:
        return accounts.deactivate_user(db, admin.id_utilisateur, id_utilisateur)
    except accounts.AccountError as error:
        raise _http_error(error) from None
