"""Tickets : liste, détail et événements (Issue #87, spécification dans docs/api/specifications.md).

Règle de la section « compte client » : le filtre sur l'entreprise vient du compte (``scope``),
jamais d'un paramètre. Un ticket d'une autre entreprise répond 404, comme un ticket absent.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from src.api.data_schemas import (
    EvenementOut,
    Page,
    ProduitCite,
    TicketDetail,
    TicketSummary,
)
from src.api.deps import DbDep, get_client_scope, restrict_to_client
from src.api.models import Evenement, Produit, Ticket, TicketProduit
from src.api.params import (
    CategoryCode,
    NatureCode,
    OptionalPeriodDep,
    PageDep,
    PriorityCode,
    StatusCode,
    TeamCode,
    TypeCode,
    count_rows,
    paginate,
)
from src.api.routers.common import (
    AUTH_RESPONSES,
    INVALID,
    NOT_FOUND,
    IdPath,
    check_client_filter,
    not_found,
)

# Entreprise du compte client, ou None pour le personnel du MSP (authentifie aussi l'appelant)
ScopeDep = Annotated[int | None, Depends(get_client_scope)]
DETAIL_EVENTS = 100  # événements inclus dans le détail d'un ticket

router = APIRouter(prefix="/tickets", tags=["Tickets"], responses={**AUTH_RESPONSES, **INVALID})


def visible_ticket(db: Session, id_ticket: int, scope: int | None) -> Ticket:
    """Le ticket, s'il existe ET si l'appelant a le droit de le voir ; sinon 404."""
    statement = restrict_to_client(
        select(Ticket).where(Ticket.id_ticket == id_ticket), Ticket.id_client, scope
    )
    ticket = db.scalars(statement).one_or_none()
    if ticket is None:
        raise not_found("Ticket")
    return ticket


def visible_events(id_ticket: int, scope: int | None) -> Select:
    """Événements d'un ticket. Un client ne voit pas les notes internes des techniciens."""
    statement = select(Evenement).where(Evenement.id_ticket == id_ticket)
    if scope is not None:
        statement = statement.where(Evenement.nature != "note")
    return statement.order_by(Evenement.date, Evenement.id_evenement)


@router.get(
    "",
    response_model=Page[TicketSummary],
    summary="Lister les tickets",
    description=(
        "Liste paginée (100 au plus par page), du plus récent au plus ancien. "
        "**Rôles** : tous ; un compte `client` ne reçoit que les tickets de son entreprise "
        "(l'entreprise vient du compte : `id_client` ne peut que la confirmer, sinon 404)."
    ),
    responses={**NOT_FOUND},
)
def list_tickets(
    scope: ScopeDep,
    db: DbDep,
    page: PageDep,
    period: OptionalPeriodDep,
    statut: StatusCode | None = None,
    categorie: CategoryCode | None = None,
    type: TypeCode | None = None,  # noqa: A002 (nom public défini par la spécification)
    priorite: PriorityCode | None = None,
    equipe: TeamCode | None = None,
    nature: NatureCode | None = None,
    id_client: Annotated[
        int | None, Query(ge=1, description="Entreprise (personnel du MSP).")
    ] = None,
) -> Page[TicketSummary]:
    check_client_filter(id_client, scope)
    statement = restrict_to_client(select(Ticket), Ticket.id_client, scope)
    filters = {
        Ticket.statut: statut,
        Ticket.code_categorie: categorie,
        Ticket.code_type: type,
        Ticket.code_priorite: priorite,
        Ticket.code_equipe: equipe,
        Ticket.nature: nature,
        Ticket.id_client: id_client,
    }
    for column, value in filters.items():
        if value is not None:
            statement = statement.where(column == value)
    date_from, date_to = period
    if date_from is not None:
        statement = statement.where(Ticket.date_ouverture >= date_from)
    if date_to is not None:
        # « jusqu'au jour inclus » : strictement avant minuit le lendemain
        statement = statement.where(Ticket.date_ouverture < date_to + timedelta(days=1))
    total = count_rows(db, statement)
    rows = db.scalars(
        paginate(statement.order_by(Ticket.date_ouverture.desc(), Ticket.id_ticket.desc()), page)
    ).all()
    return Page(
        items=[TicketSummary.model_validate(row) for row in rows],
        total=total,
        page=page.page,
        page_size=page.page_size,
    )


@router.get(
    "/{id_ticket}",
    response_model=TicketDetail,
    summary="Détail d'un ticket",
    description=(
        "Le ticket, ses 100 premiers événements (du plus ancien au plus récent) et les produits "
        "cités. **Rôles** : tous ; un ticket d'une autre entreprise que celle du compte `client` "
        "répond 404, comme un ticket inexistant. Un client ne voit ni les notes internes ni "
        "l'identifiant du demandeur."
    ),
    responses={**NOT_FOUND},
)
def get_ticket(id_ticket: IdPath, scope: ScopeDep, db: DbDep) -> TicketDetail:
    ticket = visible_ticket(db, id_ticket, scope)
    events_query = visible_events(id_ticket, scope)
    events = db.scalars(events_query.limit(DETAIL_EVENTS)).all()
    products = db.execute(
        select(TicketProduit.code_produit, Produit.libelle, TicketProduit.version_citee)
        .join(Produit, Produit.code == TicketProduit.code_produit)
        .where(TicketProduit.id_ticket == id_ticket)
        .order_by(TicketProduit.code_produit, TicketProduit.version_citee)
    ).all()
    detail = TicketDetail(
        **TicketSummary.model_validate(ticket).model_dump(),
        # Le demandeur n'est jamais montré à un compte client
        id_demandeur=None if scope is not None else ticket.id_demandeur,
        nombre_evenements=count_rows(db, events_query),
        evenements=[EvenementOut.model_validate(event) for event in events],
        produits=[ProduitCite(code_produit=c, libelle=n, version_citee=v) for c, n, v in products],
    )
    return detail


@router.get(
    "/{id_ticket}/evenements",
    response_model=Page[EvenementOut],
    summary="Événements d'un ticket",
    description=(
        "Messages, réponses, notes et alertes du ticket, du plus ancien au plus récent, paginés. "
        "**Rôles** : tous ; mêmes règles d'accès que le détail (404 hors de l'entreprise du "
        "compte `client`, notes internes masquées pour lui)."
    ),
    responses={**NOT_FOUND},
)
def list_ticket_events(
    id_ticket: IdPath, scope: ScopeDep, db: DbDep, page: PageDep
) -> Page[EvenementOut]:
    visible_ticket(db, id_ticket, scope)  # 404 si absent ou d'une autre entreprise
    statement = visible_events(id_ticket, scope)
    total = count_rows(db, statement)
    rows = db.scalars(paginate(statement, page)).all()
    return Page(
        items=[EvenementOut.model_validate(row) for row in rows],
        total=total,
        page=page.page,
        page_size=page.page_size,
    )
