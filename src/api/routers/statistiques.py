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
        "Période bornée (1 100 jours, réglable ; défaut : 365 derniers jours). "
        "**Rôles** : tous ; un compte `client` ne compte que les tickets de son entreprise."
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
    # Principe commun : on COMPTE d'abord (sous-requête sur la seule table ticket), puis on joint
    # les libellés aux quelques lignes obtenues. Joindre avant de compter ferait trier des
    # centaines de milliers de lignes (mesures dans docs/api/requetes.md).
    if group_by == "mois":
        # Mois en UTC, pour que le résultat ne dépende pas du fuseau de la session
        key = func.to_char(func.timezone("UTC", Ticket.date_ouverture), "YYYY-MM")
    elif group_by == "categorie":
        key = func.coalesce(Ticket.code_categorie, "non_classe")
    elif group_by == "priorite":
        key = func.coalesce(Ticket.code_priorite, "non_classe")
    else:
        key = cast(Ticket.id_client, Text)
    counted = scoped(
        select(key.label("cle"), func.count().label("nombre")).group_by(key),
        period,
        scope,
        id_client,
    ).subquery()
    label = None
    if group_by == "categorie":
        label = (Categorie, Categorie.code, Categorie.libelle, counted.c.cle)
    elif group_by == "priorite":
        label = (Priorite, Priorite.code, Priorite.libelle, counted.c.cle)
    elif group_by == "client":
        label = (Client, cast(Client.id_client, Text), Client.raison_sociale, counted.c.cle)
    if label is None:
        statement = select(counted.c.cle, cast(None, Text).label("libelle"), counted.c.nombre)
        statement = statement.order_by(counted.c.cle)
    else:
        table, code, name, cle = label
        statement = select(counted.c.cle, name.label("libelle"), counted.c.nombre).outerjoin(
            table, code == cle
        )
        if group_by == "priorite":
            statement = statement.order_by(Priorite.rang.nulls_last(), counted.c.cle)
        elif group_by == "client":
            # Les plus gros volumes d'abord, coupés à 100 lignes (OWASP API4)
            statement = statement.order_by(counted.c.nombre.desc(), counted.c.cle).limit(
                MAX_VOLUME_ROWS
            )
        else:
            statement = statement.order_by(counted.c.cle)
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
    key = {"priorite": Ticket.code_priorite, "categorie": Ticket.code_categorie}.get(group_by)
    columns = [func.count().label("nombre"), hours.label("heures")]
    inner = select(*columns).where(Ticket.date_resolution.is_not(None))
    if key is not None:
        inner = inner.add_columns(key.label("cle")).group_by(key)
    counted = scoped(inner, period, scope, id_client).subquery()
    cle = counted.c.cle if key is not None else cast(None, Text)
    statement = select(
        cle.label("cle"), cast(None, Text).label("libelle"), counted.c.nombre, counted.c.heures
    )
    if group_by == "priorite":
        statement = (
            statement.add_columns(Priorite.libelle.label("name"))
            .outerjoin(Priorite, Priorite.code == cle)
            .order_by(Priorite.rang.nulls_last())
        )
    elif group_by == "categorie":
        statement = (
            statement.add_columns(Categorie.libelle.label("name"))
            .outerjoin(Categorie, Categorie.code == cle)
            .order_by(cle)
        )
    items = [
        DelaiItem(
            cle=r.cle,
            libelle=getattr(r, "name", None),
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
    counted = scoped(
        select(Ticket.code_priorite.label("code"), func.count().label("nombre"), kept.label("ok"))
        .where(Ticket.date_resolution.is_not(None), Ticket.echeance.is_not(None))
        .group_by(Ticket.code_priorite),
        period,
        scope,
        id_client,
    ).subquery()
    statement = (
        select(counted.c.code, counted.c.nombre, counted.c.ok)
        .outerjoin(Priorite, Priorite.code == counted.c.code)
        .order_by(Priorite.rang.nulls_last())
    )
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
