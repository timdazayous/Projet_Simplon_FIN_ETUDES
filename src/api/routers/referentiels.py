"""Référentiels : taxonomie, contrats, produits, avis du CERT-FR, problèmes connus (Issue #87).

Données non personnelles et communes à toutes les entreprises : tous les rôles authentifiés les
lisent (``get_current_user`` au niveau du routeur). Les listes fixes (taxonomie, contrats) ont
au plus 12 lignes par construction et ne sont pas paginées ; les autres le sont.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy import select

from src.api.data_schemas import (
    AvisDetail,
    AvisSummary,
    CategorieOut,
    CodeLibelle,
    ContratSla,
    Page,
    PrioriteOut,
    ProblemeDetail,
    ProblemeSummary,
    ProduitOut,
    SlaOut,
    VersionConcernee,
    VersionProduitOut,
)
from src.api.deps import DbDep, get_current_user
from src.api.models import (
    AvisCve,
    AvisSecurite,
    AvisVersion,
    Categorie,
    Equipe,
    NiveauContrat,
    Priorite,
    ProblemeConnu,
    ProblemeVersion,
    Produit,
    Sla,
    TypeTicket,
    VersionProduit,
)
from src.api.params import OptionalPeriodDep, PageDep, count_rows, paginate
from src.api.routers.common import AUTH_RESPONSES, INVALID, NOT_FOUND, not_found

ROLES_TEXT = "**Rôles** : tous (données communes, sans information personnelle)."
CodePath = Annotated[str, Path(min_length=1, max_length=200, description="Code ou référence.")]

router = APIRouter(
    prefix="/referentiels",
    tags=["Référentiels"],
    dependencies=[Depends(get_current_user)],
    responses={**AUTH_RESPONSES, **INVALID},
)


@router.get(
    "/categories",
    response_model=list[CategorieOut],
    summary="Catégories de tickets",
    description=f"Les 12 catégories de la taxonomie. {ROLES_TEXT}",
)
def list_categories(db: DbDep):
    return db.scalars(select(Categorie).order_by(Categorie.code)).all()


@router.get(
    "/types",
    response_model=list[CodeLibelle],
    summary="Types de tickets",
    description=f"Incident, demande de service, information. {ROLES_TEXT}",
)
def list_types(db: DbDep):
    return db.scalars(select(TypeTicket).order_by(TypeTicket.code)).all()


@router.get(
    "/priorites",
    response_model=list[PrioriteOut],
    summary="Priorités",
    description=f"P1 à P4, de la plus urgente à la moins urgente. {ROLES_TEXT}",
)
def list_priorities(db: DbDep):
    return db.scalars(select(Priorite).order_by(Priorite.rang)).all()


@router.get(
    "/equipes",
    response_model=list[CodeLibelle],
    summary="Équipes",
    description=f"Les équipes du MSP vers lesquelles les tickets sont routés. {ROLES_TEXT}",
)
def list_teams(db: DbDep):
    return db.scalars(select(Equipe).order_by(Equipe.code)).all()


@router.get(
    "/contrats",
    response_model=list[ContratSla],
    summary="Niveaux de contrat et SLA",
    description=(
        "Chaque niveau de contrat avec le délai de résolution garanti (en heures) par priorité. "
        f"{ROLES_TEXT}"
    ),
)
def list_contracts(db: DbDep) -> list[ContratSla]:
    sla_rows = db.scalars(select(Sla).order_by(Sla.code_contrat, Sla.code_priorite)).all()
    by_contract: dict[str, list[SlaOut]] = {}
    for row in sla_rows:
        by_contract.setdefault(row.code_contrat, []).append(
            SlaOut(code_priorite=row.code_priorite, delai_resolution_h=row.delai_resolution_h)
        )
    contracts = db.scalars(select(NiveauContrat).order_by(NiveauContrat.code)).all()
    return [
        ContratSla(
            code=c.code,
            libelle=c.libelle,
            plage_couverture=c.plage_couverture,
            sla=by_contract.get(c.code, []),
        )
        for c in contracts
    ]


@router.get(
    "/produits",
    response_model=Page[ProduitOut],
    summary="Produits suivis",
    description=f"Produits dont les versions et fins de support sont suivies. {ROLES_TEXT}",
)
def list_products(db: DbDep, page: PageDep, famille: str | None = Query(None, max_length=100)):
    statement = select(Produit)
    if famille is not None:
        statement = statement.where(Produit.famille == famille)
    total = count_rows(db, statement)
    rows = db.scalars(paginate(statement.order_by(Produit.code), page)).all()
    return Page(
        items=[ProduitOut.model_validate(r) for r in rows],
        total=total,
        page=page.page,
        page_size=page.page_size,
    )


@router.get(
    "/produits/{code}/versions",
    response_model=Page[VersionProduitOut],
    summary="Versions d'un produit",
    description=f"Versions, dates de sortie et de fin de support. {ROLES_TEXT}",
    responses={**NOT_FOUND},
)
def list_product_versions(code: CodePath, db: DbDep, page: PageDep):
    if db.get(Produit, code) is None:
        raise not_found("Produit")
    statement = select(VersionProduit).where(VersionProduit.code_produit == code)
    total = count_rows(db, statement)
    rows = db.scalars(
        paginate(
            statement.order_by(
                VersionProduit.date_sortie.desc().nulls_last(), VersionProduit.version
            ),
            page,
        )
    ).all()
    return Page(
        items=[VersionProduitOut.model_validate(r) for r in rows],
        total=total,
        page=page.page,
        page_size=page.page_size,
    )


def _versions_of(db, link_table, key_column, key) -> list[VersionConcernee]:
    """Versions de produit reliées à un avis ou à un problème (table de liaison)."""
    rows = db.execute(
        select(VersionProduit.code_produit, VersionProduit.version)
        .join(link_table, link_table.id_version_produit == VersionProduit.id_version_produit)
        .where(key_column == key)
        .order_by(VersionProduit.code_produit, VersionProduit.version)
    ).all()
    return [VersionConcernee(code_produit=c, version=v) for c, v in rows]


@router.get(
    "/avis-securite",
    response_model=Page[AvisSummary],
    summary="Avis de sécurité du CERT-FR",
    description=(
        "Du plus récent au plus ancien. Le filtre `produit` garde les avis qui concernent une "
        f"version de ce produit. {ROLES_TEXT}"
    ),
)
def list_advisories(
    db: DbDep,
    page: PageDep,
    period: OptionalPeriodDep,
    produit: str | None = Query(None, max_length=100, description="Code produit concerné."),
):
    statement = select(AvisSecurite)
    if produit is not None:
        concerned = (
            select(AvisVersion.reference)
            .join(
                VersionProduit, VersionProduit.id_version_produit == AvisVersion.id_version_produit
            )
            .where(VersionProduit.code_produit == produit)
        )
        statement = statement.where(AvisSecurite.reference.in_(concerned))
    date_from, date_to = period
    if date_from is not None:
        statement = statement.where(AvisSecurite.date_publication >= date_from)
    if date_to is not None:
        statement = statement.where(AvisSecurite.date_publication <= date_to)
    total = count_rows(db, statement)
    rows = db.scalars(
        paginate(
            statement.order_by(
                AvisSecurite.date_publication.desc().nulls_last(), AvisSecurite.reference.desc()
            ),
            page,
        )
    ).all()
    return Page(
        items=[AvisSummary.model_validate(r) for r in rows],
        total=total,
        page=page.page,
        page_size=page.page_size,
    )


@router.get(
    "/avis-securite/{reference}",
    response_model=AvisDetail,
    summary="Détail d'un avis de sécurité",
    description=f"Résumé, CVE et versions de produits concernées. {ROLES_TEXT}",
    responses={**NOT_FOUND},
)
def get_advisory(reference: CodePath, db: DbDep) -> AvisDetail:
    advisory = db.get(AvisSecurite, reference)
    if advisory is None:
        raise not_found("Avis")
    cves = db.scalars(
        select(AvisCve.identifiant)
        .where(AvisCve.reference == reference)
        .order_by(AvisCve.identifiant)
    ).all()
    return AvisDetail(
        **AvisSummary.model_validate(advisory).model_dump(),
        resume=advisory.resume,
        cves=list(cves),
        versions=_versions_of(db, AvisVersion, AvisVersion.reference, reference),
    )


@router.get(
    "/problemes-connus",
    response_model=Page[ProblemeSummary],
    summary="Problèmes connus de Windows",
    description=f"Du plus récent au plus ancien. {ROLES_TEXT}",
)
def list_known_issues(
    db: DbDep,
    page: PageDep,
    period: OptionalPeriodDep,
    statut: str | None = Query(None, max_length=100),
):
    statement = select(ProblemeConnu)
    if statut is not None:
        statement = statement.where(ProblemeConnu.statut == statut)
    date_from, date_to = period
    if date_from is not None:
        statement = statement.where(ProblemeConnu.date_publication >= date_from)
    if date_to is not None:
        statement = statement.where(ProblemeConnu.date_publication <= date_to)
    total = count_rows(db, statement)
    rows = db.scalars(
        paginate(
            statement.order_by(
                ProblemeConnu.date_publication.desc().nulls_last(), ProblemeConnu.id_probleme
            ),
            page,
        )
    ).all()
    return Page(
        items=[ProblemeSummary.model_validate(r) for r in rows],
        total=total,
        page=page.page,
        page_size=page.page_size,
    )


@router.get(
    "/problemes-connus/{id_probleme}",
    response_model=ProblemeDetail,
    summary="Détail d'un problème connu",
    description=f"Articles de la base de connaissances et versions concernées. {ROLES_TEXT}",
    responses={**NOT_FOUND},
)
def get_known_issue(id_probleme: CodePath, db: DbDep) -> ProblemeDetail:
    issue = db.get(ProblemeConnu, id_probleme)
    if issue is None:
        raise not_found("Problème connu")
    return ProblemeDetail(
        **ProblemeSummary.model_validate(issue).model_dump(),
        kb_origine=issue.kb_origine,
        kb_correctif=issue.kb_correctif,
        versions=_versions_of(db, ProblemeVersion, ProblemeVersion.id_probleme, id_probleme),
    )
