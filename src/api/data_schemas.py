"""Modèles de réponse des endpoints de données (Issue #87).

Chaque réponse est décrite par un modèle qui **liste** les champs autorisés (OWASP API3) : un champ
ajouté plus tard à la table ne sort pas tout seul. Ne figurent jamais ici : haché de mot de passe,
pseudonyme, nom d'hôte pseudonymisé, valeur chiffrée, contenu original, clé de corrélation.
``from_attributes=True`` permet de construire un modèle directement depuis un objet ORM.
"""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, computed_field


class FromOrm(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page[T](BaseModel):
    """Une page d'une liste : au plus 100 éléments (OWASP API4)."""

    items: list[T]
    total: int = Field(description="Nombre d'éléments après filtres, toutes pages confondues.")
    page: int = Field(description="Numéro de la page, à partir de 1.")
    page_size: int = Field(
        description=(
            "Taille de page appliquée (100 au plus : une demande plus grande est ramenée à 100)."
        )
    )

    @computed_field(description="Nombre total de pages, avec cette taille de page.")
    @property
    def pages(self) -> int:
        return -(-self.total // self.page_size)  # division arrondie au supérieur


# ------------------------------------------------------------------------------------ tickets


class TicketSummary(FromOrm):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [
                {
                    "id_ticket": 1042,
                    "reference_origine": "glpi-3881",
                    "nature": "ticket",
                    "canal": "support_email",
                    "objet": "Impossible d'ouvrir la boîte de [NAME]",
                    "statut": "en_cours",
                    "date_ouverture": "2026-03-14T09:30:00Z",
                    "date_resolution": None,
                    "date_cloture": None,
                    "echeance": "2026-03-14T21:30:00Z",
                    "id_client": 7,
                    "code_categorie": "messaging",
                    "code_type": "incident",
                    "code_priorite": "P2",
                    "code_equipe": "cloud_collab",
                }
            ]
        },
    )

    id_ticket: int
    reference_origine: str | None = Field(description="Identifiant dans l'outil d'origine.")
    nature: str = Field(description="`ticket` ou `alerte`.")
    canal: str | None
    objet: str = Field(description="Texte déjà masqué à l'import (balises `[NAME]`, `[SECRET]`).")
    statut: str
    date_ouverture: datetime
    date_resolution: datetime | None
    date_cloture: datetime | None
    echeance: datetime | None = Field(description="Date limite du SLA, calculée à l'ouverture.")
    id_client: int
    code_categorie: str | None
    code_type: str | None
    code_priorite: str | None
    code_equipe: str | None


class EvenementOut(FromOrm):
    id_evenement: int
    nature: str = Field(description="`message_client`, `reponse_technicien`, `note` ou `alerte`.")
    date: datetime
    contenu: str = Field(description="Texte déjà masqué à l'import.")
    outil_supervision: str | None
    gravite_origine: str | None
    etat_alerte: str | None


class ProduitCite(BaseModel):
    code_produit: str
    libelle: str
    version_citee: str | None


class TicketDetail(TicketSummary):
    id_demandeur: int | None = Field(
        description="Identifiant interne du demandeur. Toujours `null` pour un compte client."
    )
    nombre_evenements: int = Field(description="Événements visibles par l'appelant, au total.")
    evenements: list[EvenementOut] = Field(
        description="Les 100 premiers, du plus ancien au plus récent ; la suite est paginée dans "
        "`/tickets/{id_ticket}/evenements`."
    )
    produits: list[ProduitCite]


# ------------------------------------------------------------------------------------ clients


class ContratOut(BaseModel):
    code: str
    libelle: str
    plage_couverture: str


class ClientOut(FromOrm):
    id_client: int
    raison_sociale: str
    secteur: str | None
    date_souscription: date
    actif: bool
    code_contrat: str


class ClientDetail(ClientOut):
    contrat: ContratOut


# ------------------------------------------------------------------------------- référentiels


class CategorieOut(FromOrm):
    code: str
    libelle: str
    description: str | None


class CodeLibelle(FromOrm):
    code: str
    libelle: str


class PrioriteOut(CodeLibelle):
    rang: int = Field(description="1 = la plus urgente.")


class SlaOut(BaseModel):
    code_priorite: str
    delai_resolution_h: int = Field(description="Délai de résolution garanti, en heures.")


class ContratSla(ContratOut):
    sla: list[SlaOut]


class ProduitOut(FromOrm):
    code: str
    libelle: str
    famille: str | None


class VersionProduitOut(FromOrm):
    version: str
    libelle: str | None
    date_sortie: date | None
    fin_support_actif: date | None
    fin_support_securite: date | None
    lts: bool


class VersionConcernee(BaseModel):
    code_produit: str
    version: str


class AvisSummary(FromOrm):
    reference: str = Field(examples=["CERTFR-2026-AVI-0123"])
    titre: str
    date_publication: date | None
    url: str | None


class AvisDetail(AvisSummary):
    resume: str | None
    cves: list[str]
    versions: list[VersionConcernee]


class ProblemeSummary(FromOrm):
    id_probleme: str
    titre: str
    statut: str | None
    date_publication: date | None
    url: str | None


class ProblemeDetail(ProblemeSummary):
    kb_origine: str | None
    kb_correctif: str | None
    versions: list[VersionConcernee]


# ----------------------------------------------------------------------------- statistiques


class VolumeItem(BaseModel):
    cle: str = Field(description="Mois (`2026-03`), code de catégorie ou de priorité, id client.")
    libelle: str | None = Field(description="Libellé lisible de la clé, s'il existe.")
    nombre: int


class VolumeResponse(BaseModel):
    group_by: str
    date_from: date
    date_to: date
    total: int = Field(description="Somme des nombres de la liste.")
    items: list[VolumeItem]


class DelaiItem(BaseModel):
    cle: str | None = Field(description="`null` pour le résultat global.")
    libelle: str | None
    nombre_tickets: int = Field(description="Tickets résolus pris en compte.")
    delai_moyen_heures: float | None


class DelaiResponse(BaseModel):
    group_by: str | None
    date_from: date
    date_to: date
    items: list[DelaiItem]


class SlaItem(BaseModel):
    code_priorite: str | None
    nombre_tickets: int = Field(description="Tickets résolus ayant une échéance.")
    respectes: int = Field(description="Résolus avant leur échéance.")
    taux_respect: float | None = Field(description="Entre 0 et 1 ; `null` si aucun ticket.")


class SlaResponse(BaseModel):
    date_from: date
    date_to: date
    items: list[SlaItem]


# ------------------------------------------------------------------------------------ identité


class IdentiteOut(BaseModel):
    """Données personnelles en clair : réservé aux rôles responsable et administrateur."""

    id_demandeur: int
    nom: str | None
    prenom: str | None
    courriel: str | None
    telephone: str | None
