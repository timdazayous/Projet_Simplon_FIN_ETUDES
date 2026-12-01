"""Clients : liste et détail (Issue #87)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select

from src.api.data_schemas import ClientDetail, ClientOut, ContratOut, Page
from src.api.deps import DbDep, get_client_scope, restrict_to_client
from src.api.models import Client, NiveauContrat
from src.api.params import ContractCode, PageDep, count_rows, paginate
from src.api.routers.common import AUTH_RESPONSES, INVALID, NOT_FOUND, IdPath, not_found

ScopeDep = Annotated[int | None, Depends(get_client_scope)]

router = APIRouter(prefix="/clients", tags=["Clients"], responses={**AUTH_RESPONSES, **INVALID})


@router.get(
    "",
    response_model=Page[ClientOut],
    summary="Lister les clients",
    description=(
        "Entreprises clientes du MSP, paginées, triées par raison sociale. **Rôles** : tous ; "
        "un compte `client` ne reçoit que **son** entreprise."
    ),
)
def list_clients(
    scope: ScopeDep,
    db: DbDep,
    page: PageDep,
    actif: bool | None = None,
    code_contrat: ContractCode | None = None,
) -> Page[ClientOut]:
    statement = restrict_to_client(select(Client), Client.id_client, scope)
    if actif is not None:
        statement = statement.where(Client.actif == actif)
    if code_contrat is not None:
        statement = statement.where(Client.code_contrat == code_contrat)
    total = count_rows(db, statement)
    rows = db.scalars(paginate(statement.order_by(Client.raison_sociale, Client.id_client), page))
    return Page(
        items=[ClientOut.model_validate(row) for row in rows],
        total=total,
        page=page.page,
        page_size=page.page_size,
    )


@router.get(
    "/{id_client}",
    response_model=ClientDetail,
    summary="Détail d'un client",
    description=(
        "L'entreprise et son niveau de contrat. **Rôles** : tous ; un compte `client` qui "
        "demande une autre entreprise que la sienne reçoit 404."
    ),
    responses={**NOT_FOUND},
)
def get_client(id_client: IdPath, scope: ScopeDep, db: DbDep) -> ClientDetail:
    statement = restrict_to_client(
        select(Client).where(Client.id_client == id_client), Client.id_client, scope
    )
    client = db.scalars(statement).one_or_none()
    if client is None:
        raise not_found("Client")
    contract = db.get(NiveauContrat, client.code_contrat)
    return ClientDetail(
        **ClientOut.model_validate(client).model_dump(),
        contrat=ContratOut(
            code=contract.code, libelle=contract.libelle, plage_couverture=contract.plage_couverture
        ),
    )
