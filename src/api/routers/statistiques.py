"""Statistiques : volumes, délais de résolution, respect des SLA (Issue #87).

Tout est calculé **dans la base** : chaque route envoie une seule requête d'agrégation
(``GROUP BY``, ``count``, ``avg``) et ne lit que les lignes du résultat, jamais les tickets. Les
requêtes et leurs plans d'exécution sont documentés dans docs/api/requetes.md.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Select, Text, cast, func, select

from src.api.data_schemas import (
    DelaiItem,
    DelaiResponse,
    SlaItem,
    SlaResponse,
    VolumeItem,
    VolumeResponse,
)
from src.api.deps import DbDep, get_client_scope, restrict_to_client
from src.api.models import Categorie, Client, Priorite, Ticket
from src.api.params import BoundedPeriodDep, Period
from src.api.routers.common import AUTH_RESPONSES, INVALID, NOT_FOUND, check_client_filter

ScopeDep = Annotated[int | None, Depends(get_client_scope)]
ClientFilter = Annotated[
    int | None,
    Query(ge=1, description="Entreprise (un compte client ne peut donner que la sienne)."),
]
MAX_VOLUME_ROWS = 100  # le regroupement par client est coupé à 100 lignes (OWASP API4)

router = APIRouter(
    prefix="/statistiques", tags=["Statistiques"], responses={**AUTH_RESPONSES, **INVALID}
)


def scoped(statement: Select, period: Period, scope: int | None, id_client: int | None) -> Select:
    """Période (sur la date d'ouverture) et entreprise : ce que toute statistique partage."""
    check_client_filter(id_client, scope)
    statement = statement.where(
        Ticket.date_ouverture >= period.start, Ticket.date_ouverture < period.end
    )
    statement = restrict_to_client(statement, Ticket.id_client, scope)
    if id_client is not None:
        statement = statement.where(Ticket.id_client == id_client)
    return statement


@router.get(
    "/volumes",
    response_model=VolumeResponse,
    summary="Volumes de tickets",
    description=(
        "Nombre de tickets ouverts sur la période, par mois, catégorie, priorité ou client. "
        "Période de 1 100 jours au plus (défaut : 365 derniers jours). **Rôles** : tous ; un "
        "compte `client` ne compte que les tickets de son entreprise."
    ),
    responses={**NOT_FOUND},
)
def volumes(
    group_by: Annotated[Literal["mois", "categorie", "priorite", "client"], Query()],
    period: BoundedPeriodDep,
    scope: ScopeDep,
    db: DbDep,
    id_client: ClientFilter = None,
) -> VolumeResponse:
    number = func.count().label("nombre")
    if group_by == "mois":
        # Mois en UTC, pour que le résultat ne dépende pas du fuseau de la session
        key = func.to_char(func.timezone("UTC", Ticket.date_ouverture), "YYYY-MM")
        statement = select(key.label("cle"), cast(None, Text).label("libelle"), number)
        statement = statement.group_by(key).order_by(key)
    elif group_by == "categorie":
        key = func.coalesce(Ticket.code_categorie, "non_classe")
        statement = (
            select(key.label("cle"), Categorie.libelle.label("libelle"), number)
            .outerjoin(Categorie, Categorie.code == Ticket.code_categorie)
            .group_by(key, Categorie.libelle)
            .order_by(key)
        )
    elif group_by == "priorite":
        key = func.coalesce(Ticket.code_priorite, "non_classe")
        statement = (
            select(key.label("cle"), Priorite.libelle.label("libelle"), number)
            .outerjoin(Priorite, Priorite.code == Ticket.code_priorite)
            .group_by(key, Priorite.libelle, Priorite.rang)
            .order_by(Priorite.rang.nulls_last(), key)
        )
    else:
        statement = (
            select(
                cast(Ticket.id_client, Text).label("cle"),
                Client.raison_sociale.label("libelle"),
                number,
            )
            .join(Client, Client.id_client == Ticket.id_client)
            .group_by(Ticket.id_client, Client.raison_sociale)
            .order_by(number.desc(), Ticket.id_client)
            .limit(MAX_VOLUME_ROWS)
        )
    statement = scoped(statement, period, scope, id_client)
    items = [
        VolumeItem(cle=r.cle, libelle=r.libelle, nombre=r.nombre) for r in db.execute(statement)
    ]
    return VolumeResponse(
        group_by=group_by,
        date_from=period.date_from,
        date_to=period.date_to,
        total=sum(item.nombre for item in items),
        items=items,
    )


@router.get(
    "/delais-resolution",
    response_model=DelaiResponse,
    summary="Délai moyen de résolution",
    description=(
        "Durée moyenne, en heures, entre l'ouverture et la résolution des tickets **résolus** "
        "ouverts sur la période, au total ou par priorité ou catégorie. **Rôles** : tous ; un "
        "compte `client` ne compte que son entreprise."
    ),
    responses={**NOT_FOUND},
)
def resolution_delays(
    period: BoundedPeriodDep,
    scope: ScopeDep,
    db: DbDep,
    group_by: Annotated[Literal["priorite", "categorie"] | None, Query()] = None,
    id_client: ClientFilter = None,
) -> DelaiResponse:
    hours = func.avg(func.extract("epoch", Ticket.date_resolution - Ticket.date_ouverture)) / 3600
    columns = [func.count().label("nombre"), hours.label("heures")]
    if group_by == "priorite":
        statement = (
            select(Ticket.code_priorite.label("cle"), Priorite.libelle.label("libelle"), *columns)
            .outerjoin(Priorite, Priorite.code == Ticket.code_priorite)
            .group_by(Ticket.code_priorite, Priorite.libelle, Priorite.rang)
            .order_by(Priorite.rang.nulls_last())
        )
    elif group_by == "categorie":
        statement = (
            select(Ticket.code_categorie.label("cle"), Categorie.libelle.label("libelle"), *columns)
            .outerjoin(Categorie, Categorie.code == Ticket.code_categorie)
            .group_by(Ticket.code_categorie, Categorie.libelle)
            .order_by(Ticket.code_categorie)
        )
    else:
        statement = select(
            cast(None, Text).label("cle"), cast(None, Text).label("libelle"), *columns
        )
    statement = scoped(
        statement.where(Ticket.date_resolution.is_not(None)), period, scope, id_client
    )
    items = [
        DelaiItem(
            cle=r.cle,
            libelle=r.libelle,
            nombre_tickets=r.nombre,
            delai_moyen_heures=None if r.heures is None else round(float(r.heures), 2),
        )
        for r in db.execute(statement)
    ]
    return DelaiResponse(
        group_by=group_by, date_from=period.date_from, date_to=period.date_to, items=items
    )


@router.get(
    "/sla",
    response_model=SlaResponse,
    summary="Respect des SLA",
    description=(
        "Pour chaque priorité, part des tickets résolus avant leur échéance (`date_resolution` "
        "au plus égale à `echeance`). Les tickets sans échéance ou non résolus ne sont pas "
        "comptés. **Rôles** : tous ; un compte `client` ne compte que son entreprise."
    ),
    responses={**NOT_FOUND},
)
def sla_compliance(
    period: BoundedPeriodDep, scope: ScopeDep, db: DbDep, id_client: ClientFilter = None
) -> SlaResponse:
    kept = func.count().filter(Ticket.date_resolution <= Ticket.echeance)
    statement = (
        select(Ticket.code_priorite.label("code"), func.count().label("nombre"), kept.label("ok"))
        .outerjoin(Priorite, Priorite.code == Ticket.code_priorite)
        .where(Ticket.date_resolution.is_not(None), Ticket.echeance.is_not(None))
        .group_by(Ticket.code_priorite, Priorite.rang)
        .order_by(Priorite.rang.nulls_last())
    )
    statement = scoped(statement, period, scope, id_client)
    items = [
        SlaItem(
            code_priorite=r.code,
            nombre_tickets=r.nombre,
            respectes=r.ok,
            taux_respect=round(r.ok / r.nombre, 4) if r.nombre else None,
        )
        for r in db.execute(statement)
    ]
    return SlaResponse(date_from=period.date_from, date_to=period.date_to, items=items)
