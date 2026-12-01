"""Fixtures PostgreSQL partagées (tests/test_database.py, tests/test_import.py).

Variables lues : TEST_POSTGRES_HOST, _PORT, _USER, _PASSWORD (compte administrateur d'un serveur
de TEST jetable) et TEST_POSTGRES_REQUIRED (en CI : un serveur absent fait échouer au lieu de
sauter). Chaque module de tests crée sa propre base temporaire, supprimée à la fin. Les rôles
``triage_*`` sont communs au serveur et leurs mots de passe sont changés : ne jamais pointer ces
variables vers le serveur qui porte les vraies données.
"""

from __future__ import annotations

import os
import secrets

import psycopg2
import pytest

from src.data.taxonomy import load_taxonomy
from src.db.connection import ROLE_PASSWORD_VARIABLES, Target, connect
from src.db.schema import initialize
from src.db.taxonomy_loader import DEFAULT_CONTRACTS_PATH, load_contracts, load_reference_data

ENV_PREFIX = "TEST_POSTGRES_"


def _admin_target(dbname: str) -> Target | None:
    host = os.environ.get(f"{ENV_PREFIX}HOST")
    if not host:
        return None
    return Target(host=host, port=int(os.environ.get(f"{ENV_PREFIX}PORT", "5432")), dbname=dbname)


def _skip_or_fail(reason: str):
    """Saute sans serveur ; en CI (TEST_POSTGRES_REQUIRED=1), un serveur absent est une erreur."""
    if os.environ.get(f"{ENV_PREFIX}REQUIRED"):
        pytest.fail(reason)
    pytest.skip(reason)


@pytest.fixture(scope="module")
def database():
    """Base temporaire initialisée avec les scripts de sql/schema/ (sautée sans serveur)."""
    target = _admin_target("postgres")
    if target is None:
        _skip_or_fail("aucun serveur PostgreSQL de test (variables TEST_POSTGRES_*)")
    user = os.environ.get(f"{ENV_PREFIX}USER", "postgres")
    password = os.environ.get(f"{ENV_PREFIX}PASSWORD", "")
    try:
        admin = connect(target, user, password)
    except psycopg2.OperationalError:
        _skip_or_fail("serveur PostgreSQL de test injoignable")
    admin.autocommit = True
    name = f"triage_test_{secrets.token_hex(4)}"
    with admin.cursor() as cursor:
        cursor.execute(f"CREATE DATABASE {name}")
    passwords = {role: secrets.token_urlsafe(24) for role in ROLE_PASSWORD_VARIABLES}
    db_target = Target(target.host, target.port, name)
    conn = connect(db_target, user, password)
    try:
        initialize(conn, passwords)
    finally:
        conn.close()
    yield {"target": db_target, "passwords": passwords, "admin_user": user, "admin_pw": password}
    with admin.cursor() as cursor:
        cursor.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
    admin.close()


@pytest.fixture
def scratch_database():
    """Base temporaire VIDE (aucune migration jouée), pour tester les migrations elles-mêmes."""
    target = _admin_target("postgres")
    if target is None:
        _skip_or_fail("aucun serveur PostgreSQL de test (variables TEST_POSTGRES_*)")
    user = os.environ.get(f"{ENV_PREFIX}USER", "postgres")
    password = os.environ.get(f"{ENV_PREFIX}PASSWORD", "")
    try:
        admin = connect(target, user, password)
    except psycopg2.OperationalError:
        _skip_or_fail("serveur PostgreSQL de test injoignable")
    admin.autocommit = True
    name = f"triage_test_{secrets.token_hex(4)}"
    with admin.cursor() as cursor:
        cursor.execute(f"CREATE DATABASE {name}")
    yield {
        "target": Target(target.host, target.port, name),
        "passwords": {role: secrets.token_urlsafe(24) for role in ROLE_PASSWORD_VARIABLES},
        "admin_user": user,
        "admin_pw": password,
    }
    with admin.cursor() as cursor:
        cursor.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
    admin.close()


def _open(database, role):
    return connect(database["target"], role, database["passwords"][role])


@pytest.fixture(scope="module")
def reference_data(database):
    """Taxonomie, routage, contrats et SLA chargés une fois (et validés) dans la base de test."""
    taxonomy = load_taxonomy()
    contracts = load_contracts(DEFAULT_CONTRACTS_PATH, taxonomy.priorities)
    conn = _open(database, "triage_app")
    try:
        load_reference_data(conn, taxonomy, contracts)
        conn.commit()
    finally:
        conn.close()
    return taxonomy, contracts


@pytest.fixture(scope="module")
def api_engine(database, reference_data):
    """Moteur SQLAlchemy (rôle triage_app) sur la base de test, comme l'API en production."""
    from src.api.database import make_engine

    target = database["target"]
    engine = make_engine(
        target.host, target.port, target.dbname, database["passwords"]["triage_app"]
    )
    yield engine
    engine.dispose()


@pytest.fixture(scope="module")
def api_settings(database):
    """Réglages de l'API pour les tests : clé jetable générée en mémoire, aucun fichier .env."""
    from src.api.config import Settings

    target = database["target"]
    return Settings(
        _env_file=None,
        api_secret_key=secrets.token_urlsafe(48),
        api_login_rate_limit="1000/minute",  # les tests se connectent souvent, depuis la même IP
        postgres_host=target.host,
        postgres_port=target.port,
        postgres_db=target.dbname,
        postgres_app_password=database["passwords"]["triage_app"],
    )
