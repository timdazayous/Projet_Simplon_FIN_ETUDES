"""Classes ORM (SQLAlchemy 2.0) qui DÉCRIVENT les tables créées par ``sql/schema/``.

Le schéma reste écrit en SQL (une seule source de vérité, documentée dans le MPD) : on n'appelle
jamais ``create_all``. Un test (tests/test_api_models.py) vérifie que chaque classe correspond à
la table réelle (colonnes, types, nullabilité). Seules les tables que l'API lit ou écrit sont
décrites : le socle (comptes, sessions) et les données de l'Issue #87 (tickets, clients,
référentiels, identités). Les tables de l'IA (prédictions, décisions) viendront avec les blocs
suivants.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Integer,
    LargeBinary,
    Text,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

ROLE_CLIENT = "client"
ROLE_TECHNICIAN = "technicien"
ROLE_MANAGER = "responsable"
ROLE_ADMIN = "administrateur"
ROLES = (ROLE_CLIENT, ROLE_TECHNICIAN, ROLE_MANAGER, ROLE_ADMIN)
STAFF_ROLES = (ROLE_TECHNICIAN, ROLE_MANAGER, ROLE_ADMIN)


class Base(DeclarativeBase):
    pass


class Equipe(Base):
    __tablename__ = "equipe"

    code: Mapped[str] = mapped_column(Text, primary_key=True)
    libelle: Mapped[str] = mapped_column(Text)


class Client(Base):
    __tablename__ = "client"

    id_client: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    raison_sociale: Mapped[str] = mapped_column(Text)
    secteur: Mapped[str | None] = mapped_column(Text)
    date_souscription: Mapped[date] = mapped_column(Date)
    actif: Mapped[bool] = mapped_column(Boolean, server_default="true")
    code_contrat: Mapped[str] = mapped_column(Text)


class Utilisateur(Base):
    __tablename__ = "utilisateur"

    id_utilisateur: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    courriel_pro: Mapped[str] = mapped_column(Text, unique=True)
    nom_affiche: Mapped[str] = mapped_column(Text)
    mot_de_passe_hache: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text)
    actif: Mapped[bool] = mapped_column(Boolean, server_default="true")
    doit_changer_mot_de_passe: Mapped[bool] = mapped_column(Boolean, server_default="false")
    date_desactivation: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    derniere_connexion: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    code_equipe: Mapped[str | None] = mapped_column(ForeignKey("equipe.code"))
    id_client: Mapped[int | None] = mapped_column(ForeignKey("client.id_client"))


class JetonRafraichissement(Base):
    __tablename__ = "jeton_rafraichissement"

    id_jeton: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    jti_hache: Mapped[str] = mapped_column(Text, unique=True)
    id_famille: Mapped[uuid.UUID] = mapped_column(Uuid)
    date_emission: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    date_expiration: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    date_utilisation: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    date_revocation: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    id_utilisateur: Mapped[int] = mapped_column(ForeignKey("utilisateur.id_utilisateur"))


class JournalAccesIdentite(Base):
    """Une ligne par lecture d'une identité déchiffrée (jamais la valeur lue)."""

    __tablename__ = "journal_acces_identite"

    id_acces: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    date: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    id_utilisateur: Mapped[int] = mapped_column(ForeignKey("utilisateur.id_utilisateur"))
    id_demandeur: Mapped[int] = mapped_column(ForeignKey("demandeur.id_demandeur"))


class JournalAdministration(Base):
    """Une ligne par action sur un compte : noms des champs, jamais leurs valeurs (Issue #114)."""

    __tablename__ = "journal_administration"

    id_action: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    date: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    action: Mapped[str] = mapped_column(Text)
    champs: Mapped[list[str]] = mapped_column(ARRAY(Text))
    id_auteur: Mapped[int] = mapped_column(ForeignKey("utilisateur.id_utilisateur"))
    id_compte: Mapped[int] = mapped_column(ForeignKey("utilisateur.id_utilisateur"))


# ----------------------------------------------------------------------- référentiels (Issue #87)


class Categorie(Base):
    __tablename__ = "categorie"

    code: Mapped[str] = mapped_column(Text, primary_key=True)
    libelle: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)


class TypeTicket(Base):
    __tablename__ = "type_ticket"

    code: Mapped[str] = mapped_column(Text, primary_key=True)
    libelle: Mapped[str] = mapped_column(Text)


class Priorite(Base):
    __tablename__ = "priorite"

    code: Mapped[str] = mapped_column(Text, primary_key=True)
    libelle: Mapped[str] = mapped_column(Text)
    rang: Mapped[int] = mapped_column(Integer)


class NiveauContrat(Base):
    __tablename__ = "niveau_contrat"

    code: Mapped[str] = mapped_column(Text, primary_key=True)
    libelle: Mapped[str] = mapped_column(Text)
    plage_couverture: Mapped[str] = mapped_column(Text)


class Sla(Base):
    __tablename__ = "sla"

    code_contrat: Mapped[str] = mapped_column(ForeignKey("niveau_contrat.code"), primary_key=True)
    code_priorite: Mapped[str] = mapped_column(ForeignKey("priorite.code"), primary_key=True)
    delai_resolution_h: Mapped[int] = mapped_column(Integer)


class Produit(Base):
    __tablename__ = "produit"

    code: Mapped[str] = mapped_column(Text, primary_key=True)
    libelle: Mapped[str] = mapped_column(Text)
    famille: Mapped[str | None] = mapped_column(Text)


class VersionProduit(Base):
    __tablename__ = "version_produit"

    id_version_produit: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True
    )
    version: Mapped[str] = mapped_column(Text)
    libelle: Mapped[str | None] = mapped_column(Text)
    date_sortie: Mapped[date | None] = mapped_column(Date)
    fin_support_actif: Mapped[date | None] = mapped_column(Date)
    fin_support_securite: Mapped[date | None] = mapped_column(Date)
    lts: Mapped[bool] = mapped_column(Boolean, server_default="false")
    code_produit: Mapped[str] = mapped_column(ForeignKey("produit.code"))


class AvisSecurite(Base):
    __tablename__ = "avis_securite"

    reference: Mapped[str] = mapped_column(Text, primary_key=True)
    titre: Mapped[str] = mapped_column(Text)
    resume: Mapped[str | None] = mapped_column(Text)
    date_publication: Mapped[date | None] = mapped_column(Date)
    url: Mapped[str | None] = mapped_column(Text)


class Cve(Base):
    __tablename__ = "cve"

    identifiant: Mapped[str] = mapped_column(Text, primary_key=True)
    url: Mapped[str | None] = mapped_column(Text)


class ProblemeConnu(Base):
    __tablename__ = "probleme_connu"

    id_probleme: Mapped[str] = mapped_column(Text, primary_key=True)
    titre: Mapped[str] = mapped_column(Text)
    statut: Mapped[str | None] = mapped_column(Text)
    kb_origine: Mapped[str | None] = mapped_column(Text)
    kb_correctif: Mapped[str | None] = mapped_column(Text)
    date_publication: Mapped[date | None] = mapped_column(Date)
    url: Mapped[str | None] = mapped_column(Text)


class AvisVersion(Base):
    __tablename__ = "avis_version"

    reference: Mapped[str] = mapped_column(ForeignKey("avis_securite.reference"), primary_key=True)
    id_version_produit: Mapped[int] = mapped_column(
        ForeignKey("version_produit.id_version_produit"), primary_key=True
    )


class AvisCve(Base):
    __tablename__ = "avis_cve"

    reference: Mapped[str] = mapped_column(ForeignKey("avis_securite.reference"), primary_key=True)
    identifiant: Mapped[str] = mapped_column(ForeignKey("cve.identifiant"), primary_key=True)


class ProblemeVersion(Base):
    __tablename__ = "probleme_version"

    id_probleme: Mapped[str] = mapped_column(
        ForeignKey("probleme_connu.id_probleme"), primary_key=True
    )
    id_version_produit: Mapped[int] = mapped_column(
        ForeignKey("version_produit.id_version_produit"), primary_key=True
    )


# -------------------------------------------------------------- demandeurs et tickets (Issue #87)


class Demandeur(Base):
    """Le pseudonyme n'est jamais renvoyé par l'API : il sert seulement de contexte au
    déchiffrement de l'identité (voir ``src/api/routers/demandeurs.py``)."""

    __tablename__ = "demandeur"

    id_demandeur: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    pseudonyme: Mapped[str] = mapped_column(Text, unique=True)
    actif: Mapped[bool] = mapped_column(Boolean, server_default="true")
    id_client: Mapped[int] = mapped_column(ForeignKey("client.id_client"))
    date_creation: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class IdentiteDemandeur(Base):
    """Colonnes chiffrées (AES-GCM) : des octets illisibles sans la clé de l'environnement."""

    __tablename__ = "identite_demandeur"

    id_demandeur: Mapped[int] = mapped_column(
        ForeignKey("demandeur.id_demandeur"), primary_key=True
    )
    nom: Mapped[bytes | None] = mapped_column(LargeBinary)
    prenom: Mapped[bytes | None] = mapped_column(LargeBinary)
    courriel: Mapped[bytes | None] = mapped_column(LargeBinary)
    telephone: Mapped[bytes | None] = mapped_column(LargeBinary)


class Ticket(Base):
    __tablename__ = "ticket"

    id_ticket: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    reference_origine: Mapped[str | None] = mapped_column(Text)
    nature: Mapped[str] = mapped_column(Text)
    canal: Mapped[str | None] = mapped_column(Text)
    objet: Mapped[str] = mapped_column(Text)
    statut: Mapped[str] = mapped_column(Text, server_default="nouveau")
    date_ouverture: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    date_resolution: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    date_cloture: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    echeance: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    id_client: Mapped[int] = mapped_column(ForeignKey("client.id_client"))
    id_demandeur: Mapped[int | None] = mapped_column(ForeignKey("demandeur.id_demandeur"))
    id_equipement: Mapped[int | None] = mapped_column(BigInteger)  # table equipement non décrite
    code_categorie: Mapped[str | None] = mapped_column(ForeignKey("categorie.code"))
    code_type: Mapped[str | None] = mapped_column(ForeignKey("type_ticket.code"))
    code_priorite: Mapped[str | None] = mapped_column(ForeignKey("priorite.code"))
    code_equipe: Mapped[str | None] = mapped_column(ForeignKey("equipe.code"))


class Evenement(Base):
    __tablename__ = "evenement"

    id_evenement: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    nature: Mapped[str] = mapped_column(Text)
    date: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    contenu: Mapped[str] = mapped_column(Text)
    outil_supervision: Mapped[str | None] = mapped_column(Text)
    gravite_origine: Mapped[str | None] = mapped_column(Text)
    etat_alerte: Mapped[str | None] = mapped_column(Text)
    cle_correlation: Mapped[str | None] = mapped_column(Text)
    id_ticket: Mapped[int] = mapped_column(ForeignKey("ticket.id_ticket"))
    id_demandeur: Mapped[int | None] = mapped_column(ForeignKey("demandeur.id_demandeur"))
    id_equipement: Mapped[int | None] = mapped_column(BigInteger)


class TicketProduit(Base):
    __tablename__ = "ticket_produit"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    id_ticket: Mapped[int] = mapped_column(ForeignKey("ticket.id_ticket"))
    code_produit: Mapped[str] = mapped_column(ForeignKey("produit.code"))
    version_citee: Mapped[str | None] = mapped_column(Text)
