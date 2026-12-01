"""Accès à la base par SQLAlchemy 2.0, avec le rôle ``triage_app``.

``hide_parameters=True`` : quand une requête échoue, SQLAlchemy n'ajoute pas ses paramètres au
message d'erreur (donc ni courriel ni texte de ticket dans les journaux). ``echo`` reste faux.
"""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session, sessionmaker

from src.api.config import Settings
from src.db.connection import read_target, role_password

APP_ROLE = "triage_app"


def make_engine(host: str, port: int, dbname: str, password: str, user: str = APP_ROLE) -> Engine:
    """Moteur SQLAlchemy. ``URL.create`` échappe le mot de passe (pas de texte à assembler)."""
    url = URL.create(
        "postgresql+psycopg2",
        username=user,
        password=password,
        host=host,
        port=port,
        database=dbname,
    )
    return create_engine(
        url,
        hide_parameters=True,
        pool_pre_ping=True,
        connect_args={"application_name": "triage-api", "connect_timeout": 5},
    )


def engine_from_settings(settings: Settings) -> Engine:
    return make_engine(
        settings.postgres_host,
        settings.postgres_port,
        settings.postgres_db,
        settings.postgres_app_password.get_secret_value(),
    )


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    # expire_on_commit=False : on peut lire l'objet après le commit sans nouvelle requête
    return sessionmaker(bind=engine, expire_on_commit=False)


def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    """Une session par requête, toujours fermée (et annulée si rien n'a été validé)."""
    session = factory()
    try:
        yield session
    finally:
        session.close()


def engine_from_env(env) -> Engine:
    """Moteur construit comme les scripts de ``scripts/`` (variables POSTGRES_* du ``.env``),
    sans exiger les réglages de l'API (clé de signature des jetons)."""
    target = read_target(env)
    return make_engine(target.host, target.port, target.dbname, role_password(APP_ROLE, env))
