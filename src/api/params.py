"""Paramètres de requête partagés : pagination, périodes, listes fixes (Issue #87).

Tout est validé ici, avant d'atteindre la base : une valeur hors liste ou une plage trop grande
répond ``422`` (OWASP API4 : on borne ce qu'un appelant peut demander).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Query, Response
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from src.data.taxonomy import load_taxonomy

MAX_PAGE_SIZE = 100
# En-tête ajouté quand la taille demandée dépasse MAX_PAGE_SIZE et a été ramenée à 100
PAGE_SIZE_ADJUSTED_HEADER = "X-Page-Size-Adjusted"
DEFAULT_PAGE_SIZE = 20
MAX_PAGE = 10_000
# Environ trois ans : la profondeur de l'historique (docs/donnees/bigdata.md)
MAX_PERIOD_DAYS = 1100
DEFAULT_PERIOD_DAYS = 365

# Les listes fixes viennent de config/taxonomy.yaml, la référence unique (jamais recopiées ici).
# Literal[tuple] : FastAPI en fait une liste de valeurs permises, visible dans /docs.
_TAXONOMY = load_taxonomy()
CategoryCode = Literal[tuple(_TAXONOMY.categories)]  # type: ignore[valid-type]
TypeCode = Literal[tuple(_TAXONOMY.types)]  # type: ignore[valid-type]
PriorityCode = Literal[tuple(_TAXONOMY.priorities)]  # type: ignore[valid-type]
TeamCode = Literal[tuple(_TAXONOMY.teams)]  # type: ignore[valid-type]
StatusCode = Literal["nouveau", "en_cours", "en_attente", "resolu", "clos"]
NatureCode = Literal["ticket", "alerte"]
ContractCode = Literal["essential", "standard", "premium"]


@dataclass(frozen=True)
class PageParams:
    page: int
    page_size: int

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


def page_params(
    response: Response,
    page: Annotated[int, Query(ge=1, le=MAX_PAGE, description="Numéro de page, dès 1.")] = 1,
    page_size: Annotated[
        int,
        Query(
            ge=1,
            description=(
                "Éléments par page. Au-delà de 100, la taille est ramenée à 100 : la réponse "
                "l'indique (`page_size`, `pages`) et porte l'en-tête `X-Page-Size-Adjusted: 100`."
            ),
        ),
    ] = DEFAULT_PAGE_SIZE,
) -> PageParams:
    # OWASP API4 : on ne renvoie jamais plus de 100 éléments. Plutôt que de refuser (422), on
    # ramène la taille à 100 et on le signale : l'appelant reçoit des données et sait, par
    # `pages`, combien de pages demander ensuite. Décision du développeur du 2026-12-02.
    if page_size > MAX_PAGE_SIZE:
        response.headers[PAGE_SIZE_ADJUSTED_HEADER] = str(MAX_PAGE_SIZE)
        page_size = MAX_PAGE_SIZE
    return PageParams(page=page, page_size=page_size)


PageDep = Annotated[PageParams, Depends(page_params)]


def count_rows(db: Session, statement: Select) -> int:
    """Nombre de lignes d'une requête, calculé par la base (``SELECT count(*) FROM (...)``)."""
    return db.scalar(select(func.count()).select_from(statement.order_by(None).subquery())) or 0


def paginate(statement: Select, page: PageParams) -> Select:
    return statement.limit(page.page_size).offset(page.offset)


@dataclass(frozen=True)
class Period:
    date_from: date
    date_to: date

    @property
    def start(self) -> datetime:
        """Premier instant (inclus), à minuit UTC."""
        return datetime.combine(self.date_from, datetime.min.time(), tzinfo=UTC)

    @property
    def end(self) -> datetime:
        """Premier instant du lendemain de ``date_to`` (exclu) : le dernier jour est inclus."""
        return datetime.combine(self.date_to + timedelta(days=1), datetime.min.time(), tzinfo=UTC)


def _check_order(date_from: date | None, date_to: date | None) -> None:
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, detail="date_from doit précéder date_to")


def optional_period(
    date_from: Annotated[
        date | None, Query(description="Premier jour inclus (date d'ouverture).")
    ] = None,
    date_to: Annotated[
        date | None, Query(description="Dernier jour inclus (date d'ouverture).")
    ] = None,
) -> tuple[date | None, date | None]:
    """Période libre pour une liste (sans plafond : la pagination borne déjà la réponse)."""
    _check_order(date_from, date_to)
    return date_from, date_to


def bounded_period(
    date_from: Annotated[
        date | None, Query(description="Premier jour inclus. Défaut : 365 jours avant `date_to`.")
    ] = None,
    date_to: Annotated[
        date | None, Query(description="Dernier jour inclus. Défaut : aujourd'hui (UTC).")
    ] = None,
) -> Period:
    """Période d'une statistique : 1 100 jours au plus (OWASP API4)."""
    date_to = date_to or datetime.now(UTC).date()
    date_from = date_from or date_to - timedelta(days=DEFAULT_PERIOD_DAYS)
    _check_order(date_from, date_to)
    if (date_to - date_from).days > MAX_PERIOD_DAYS:
        raise HTTPException(
            422,
            detail=f"période limitée à {MAX_PERIOD_DAYS} jours",
        )
    return Period(date_from, date_to)


OptionalPeriodDep = Annotated[tuple[date | None, date | None], Depends(optional_period)]
BoundedPeriodDep = Annotated[Period, Depends(bounded_period)]
