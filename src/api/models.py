"""Classes ORM (SQLAlchemy 2.0) qui DÉCRIVENT les tables créées par ``sql/schema/``.

Le schéma reste écrit en SQL (une seule source de vérité, documentée dans le MPD) : on n'appelle
jamais ``create_all``. Un test (tests/test_api_models.py) vérifie que chaque classe correspond à
la table réelle (colonnes, types, nullabilité). Seules les tables utilisées par le socle sont
décrites ; les modèles des données métier s'ajoutent avec l'Issue #87.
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
    Text,
    Uuid,
    func,
)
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
    id_demandeur: Mapped[int] = mapped_column(BigInteger)
