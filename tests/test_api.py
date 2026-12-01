"""Tests de tous les endpoints du socle de l'API (Issue #86), refus compris.

Ils ont besoin d'un serveur PostgreSQL de test (sautés sans lui, voir tests/conftest.py). Les
clés, mots de passe et comptes sont jetables, créés en mémoire pour chaque module.
"""

from __future__ import annotations

import logging
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.api import security
from src.api.accounts import AccountError, create_user
from src.api.config import Settings
from src.api.database import make_engine
from src.api.deps import get_client_scope, require_roles, restrict_to_client
from src.api.main import create_app
from src.api.models import (
    ROLE_ADMIN,
    ROLE_CLIENT,
    ROLE_MANAGER,
    ROLE_TECHNICIAN,
    STAFF_ROLES,
    Client,
    JetonRafraichissement,
    Utilisateur,
)

PREFIX = "/api/v1"
PASSWORD = "mot-de-passe-de-test-" + secrets.token_hex(4)  # jetable, jamais un vrai secret


# ---------------------------------------------------------------------------------- fixtures


@pytest.fixture(scope="module")
def db(api_engine):
    with Session(api_engine) as session:
        yield session


@pytest.fixture(scope="module")
def companies(db):
    """Deux entreprises : un compte client ne doit voir que la sienne."""
    rows = [
        Client(
            raison_sociale=f"Entreprise {tag}",
            date_souscription="2025-01-01",
            code_contrat="standard",
        )
        for tag in ("A", "B")
    ]
    db.add_all(rows)
    db.commit()
    return rows


@pytest.fixture(scope="module")
def accounts(db, companies):
    """Un compte par rôle, deux clients (un par entreprise), tous avec le même mot de passe."""
    specs = {
        "client_a": (ROLE_CLIENT, companies[0].id_client, None),
        "client_b": (ROLE_CLIENT, companies[1].id_client, None),
        "tech": (ROLE_TECHNICIAN, None, "service_desk"),
        "manager": (ROLE_MANAGER, None, None),
        "admin": (ROLE_ADMIN, None, None),
    }
    return {
        tag: create_user(db, f"{tag}@demo.example", f"Compte {tag}", role, PASSWORD, client, team)
        for tag, (role, client, team) in specs.items()
    }


@pytest.fixture(scope="module")
def app(api_settings, api_engine, accounts):
    return create_app(api_settings, api_engine)


@pytest.fixture(scope="module")
def client(app):
    with TestClient(app) as test_client:
        yield test_client


def login(client, tag="tech", password=PASSWORD):
    return client.post(
        f"{PREFIX}/auth/token", data={"username": f"{tag}@demo.example", "password": password}
    )


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def new_account(db, role=ROLE_ADMIN):
    """Compte à usage unique, pour les tests qui le désactivent ou le révoquent."""
    tag = f"tmp-{secrets.token_hex(4)}"
    user = create_user(db, f"{tag}@demo.example", tag, role, PASSWORD)
    return tag, user


# ---------------------------------------------------------------------------------- santé


def test_health_needs_no_authentication(client):
    response = client.get(f"{PREFIX}/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_health_reports_unavailable_database(api_settings):
    broken = make_engine("127.0.0.1", 1, "absente", "x")  # personne n'écoute sur le port 1
    with TestClient(create_app(api_settings, broken)) as test_client:
        response = test_client.get(f"{PREFIX}/health")
    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "database": "down"}


# ---------------------------------------------------------------------------------- connexion


@pytest.mark.parametrize(
    ("tag", "role"),
    [
        ("client_a", ROLE_CLIENT),
        ("tech", ROLE_TECHNICIAN),
        ("manager", ROLE_MANAGER),
        ("admin", ROLE_ADMIN),
    ],
)
def test_login_and_me_for_each_role(client, tag, role):
    response = login(client, tag)
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 15 * 60
    me = client.get(f"{PREFIX}/auth/me", headers=bearer(body["access_token"]))
    assert me.status_code == 200
    assert me.json()["role"] == role
    assert me.json()["courriel_pro"] == f"{tag}@demo.example"
    assert "mot_de_passe_hache" not in me.json()


def test_me_of_a_client_carries_its_company(client, companies):
    token = login(client, "client_b").json()["access_token"]
    me = client.get(f"{PREFIX}/auth/me", headers=bearer(token)).json()
    assert me["id_client"] == companies[1].id_client


def test_login_records_last_connection(client, db, accounts):
    user = accounts["manager"]
    login(client, "manager")
    db.refresh(user)
    assert user.derniere_connexion is not None
    assert datetime.now(UTC) - user.derniere_connexion < timedelta(minutes=1)


def test_wrong_password_and_unknown_account_get_the_same_answer(client):
    wrong = login(client, "tech", "pas-le-bon-mot-de-passe")
    unknown = login(client, "personne", "pas-le-bon-mot-de-passe")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() == {"detail": "Identifiants invalides"}


def test_unknown_account_still_spends_a_password_check(client, monkeypatch):
    """Anti-énumération par la durée : un compte inconnu déclenche quand même un calcul Argon2."""
    calls = []
    real = security.verify_dummy
    monkeypatch.setattr(
        "src.api.routers.auth.verify_dummy", lambda password: (calls.append(1), real(password))
    )
    login(client, "personne-inconnue", "peu-importe")
    assert calls == [1]


def test_deactivated_account_is_refused_like_a_wrong_password(client, db):
    tag, user = new_account(db)
    assert login(client, tag).status_code == 200
    user.actif = False
    user.date_desactivation = datetime.now(UTC)
    db.commit()
    response = login(client, tag)
    assert response.status_code == 401
    assert response.json() == {"detail": "Identifiants invalides"}


def test_anonymised_account_cannot_log_in(client, db):
    tag, user = new_account(db)
    user.mot_de_passe_hache = ""
    db.commit()
    assert login(client, tag).status_code == 401


def test_login_without_credentials_does_not_echo_the_password(client):
    secret = "le-mot-de-passe-qui-ne-doit-pas-revenir"
    response = client.post(f"{PREFIX}/auth/token", data={"password": secret})
    assert response.status_code == 422
    assert secret not in response.text


def test_failed_login_leaves_no_credentials_in_the_logs(client, caplog):
    secret = "autre-mot-de-passe-secret-1234"
    with caplog.at_level(logging.DEBUG):
        client.post(
            f"{PREFIX}/auth/token", data={"username": "fuite@demo.example", "password": secret}
        )
    assert "échec de connexion" in caplog.text
    assert secret not in caplog.text
    assert "fuite@demo.example" not in caplog.text


def test_passwords_are_stored_as_argon2id(accounts):
    assert accounts["tech"].mot_de_passe_hache.startswith("$argon2id$")
    assert PASSWORD not in accounts["tech"].mot_de_passe_hache


def test_login_rate_limit(api_settings, api_engine, accounts):
    limited = api_settings.model_copy(update={"api_login_rate_limit": "5/minute"})
    with TestClient(create_app(limited, api_engine)) as test_client:
        for _ in range(5):
            assert login(test_client, "tech", "mauvais").status_code == 401
        blocked = login(test_client, "tech", "mauvais")
        assert blocked.status_code == 429
        assert blocked.headers["Retry-After"] == "60"
        # Même le bon mot de passe est refusé pendant la minute de blocage
        assert login(test_client, "tech").status_code == 429


# ---------------------------------------------------------------------------------- accès protégé


def test_me_without_token(client):
    response = client.get(f"{PREFIX}/auth/me")
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_me_with_garbage_token(client):
    assert client.get(f"{PREFIX}/auth/me", headers=bearer("pas-un-jeton")).status_code == 401


def test_me_with_expired_token(client, api_settings, accounts):
    secret = api_settings.api_secret_key.get_secret_value()
    past = datetime.now(UTC) - timedelta(hours=1)
    token = security.create_access_token(accounts["tech"].id_utilisateur, secret, 15, now=past)
    assert client.get(f"{PREFIX}/auth/me", headers=bearer(token)).status_code == 401


def test_me_with_forged_signature(client, accounts):
    forged = security.create_access_token(accounts["admin"].id_utilisateur, "x" * 40, 15)
    assert client.get(f"{PREFIX}/auth/me", headers=bearer(forged)).status_code == 401


def test_me_with_algorithm_none(client, accounts):
    now = datetime.now(UTC)
    claims = {
        "sub": str(accounts["admin"].id_utilisateur),
        "type": "access",
        "iat": now,
        "exp": now + timedelta(minutes=15),
    }
    unsigned = jwt.encode(claims, key=None, algorithm="none")
    assert client.get(f"{PREFIX}/auth/me", headers=bearer(unsigned)).status_code == 401


def test_me_with_another_hmac_algorithm(client, api_settings, accounts):
    """Même clé, mais HS512 : l'API n'accepte que HS256."""
    now = datetime.now(UTC)
    claims = {
        "sub": str(accounts["admin"].id_utilisateur),
        "type": "access",
        "iat": now,
        "exp": now + timedelta(minutes=15),
    }
    token = jwt.encode(claims, api_settings.api_secret_key.get_secret_value(), algorithm="HS512")
    assert client.get(f"{PREFIX}/auth/me", headers=bearer(token)).status_code == 401


def test_refresh_token_cannot_be_used_as_access_token(client):
    refresh = login(client, "tech").json()["refresh_token"]
    assert client.get(f"{PREFIX}/auth/me", headers=bearer(refresh)).status_code == 401


def test_access_token_cannot_be_used_as_refresh_token(client):
    access = login(client, "tech").json()["access_token"]
    response = client.post(f"{PREFIX}/auth/refresh", json={"refresh_token": access})
    assert response.status_code == 401


def test_token_of_a_deactivated_account_stops_working_at_once(client, db):
    tag, user = new_account(db)
    token = login(client, tag).json()["access_token"]
    assert client.get(f"{PREFIX}/auth/me", headers=bearer(token)).status_code == 200
    user.actif = False
    user.date_desactivation = datetime.now(UTC)
    db.commit()
    assert client.get(f"{PREFIX}/auth/me", headers=bearer(token)).status_code == 401


def test_token_of_a_deleted_user_is_refused(client, api_settings):
    secret = api_settings.api_secret_key.get_secret_value()
    token = security.create_access_token(10**9, secret, 15)  # aucun compte n° 10^9
    assert client.get(f"{PREFIX}/auth/me", headers=bearer(token)).status_code == 401


# ------------------------------------------------------------------------ rafraîchissement


def test_refresh_rotates_the_token(client):
    first = login(client, "tech").json()
    response = client.post(f"{PREFIX}/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert response.status_code == 200
    second = response.json()
    assert second["refresh_token"] != first["refresh_token"]
    assert (
        client.get(f"{PREFIX}/auth/me", headers=bearer(second["access_token"])).status_code == 200
    )


def test_reused_refresh_token_revokes_the_whole_session(client, caplog):
    first = login(client, "tech").json()
    second = client.post(
        f"{PREFIX}/auth/refresh", json={"refresh_token": first["refresh_token"]}
    ).json()
    # Le premier jeton revient (un attaquant l'avait copié) : refus...
    with caplog.at_level(logging.WARNING):
        replay = client.post(
            f"{PREFIX}/auth/refresh", json={"refresh_token": first["refresh_token"]}
        )
    assert replay.status_code == 401
    assert "réutilisation" in caplog.text
    assert first["refresh_token"] not in caplog.text
    # ... et le jeton légitime le plus récent est révoqué avec lui
    last = client.post(f"{PREFIX}/auth/refresh", json={"refresh_token": second["refresh_token"]})
    assert last.status_code == 401


def test_logout_revokes_the_session(client):
    tokens = login(client, "tech").json()
    response = client.post(f"{PREFIX}/auth/logout", json={"refresh_token": tokens["refresh_token"]})
    assert response.status_code == 204
    again = client.post(f"{PREFIX}/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert again.status_code == 401


def test_logout_only_ends_its_own_session(client):
    one = login(client, "tech").json()
    two = login(client, "tech").json()
    client.post(f"{PREFIX}/auth/logout", json={"refresh_token": one["refresh_token"]})
    still = client.post(f"{PREFIX}/auth/refresh", json={"refresh_token": two["refresh_token"]})
    assert still.status_code == 200


def test_logout_with_invalid_token(client):
    response = client.post(f"{PREFIX}/auth/logout", json={"refresh_token": "x" * 40})
    assert response.status_code == 401


def test_refresh_with_invalid_token(client):
    response = client.post(f"{PREFIX}/auth/refresh", json={"refresh_token": "x" * 40})
    assert response.status_code == 401
    assert client.post(f"{PREFIX}/auth/refresh", json={}).status_code == 422


def test_refresh_of_a_deactivated_account_is_refused(client, db):
    tag, user = new_account(db)
    tokens = login(client, tag).json()
    user.actif = False
    user.date_desactivation = datetime.now(UTC)
    db.commit()
    response = client.post(
        f"{PREFIX}/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert response.status_code == 401


def test_expired_refresh_token_in_database_is_refused(client, db, api_settings):
    tag, user = new_account(db)
    tokens = login(client, tag).json()
    stored = db.scalars(
        select(JetonRafraichissement).where(
            JetonRafraichissement.id_utilisateur == user.id_utilisateur
        )
    ).one()
    stored.date_expiration = datetime.now(UTC) - timedelta(seconds=1)
    stored.date_emission = stored.date_expiration - timedelta(days=7)
    db.commit()
    response = client.post(
        f"{PREFIX}/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert response.status_code == 401


def test_refresh_tokens_are_stored_hashed(client, db):
    tag, user = new_account(db)
    tokens = login(client, tag).json()
    claims = jwt.decode(tokens["refresh_token"], options={"verify_signature": False})
    rows = db.scalars(
        select(JetonRafraichissement).where(
            JetonRafraichissement.id_utilisateur == user.id_utilisateur
        )
    ).all()
    assert [row.jti_hache for row in rows] == [security.hash_jti(claims["jti"])]
    assert claims["jti"] not in rows[0].jti_hache
    assert uuid.UUID(claims["family"]) == rows[0].id_famille


# ---------------------------------------------------------------------------------- durcissement


def test_cors_allows_only_the_configured_origin(client, api_settings):
    allowed = api_settings.api_cors_origin
    ok = client.options(
        f"{PREFIX}/auth/token",
        headers={"Origin": allowed, "Access-Control-Request-Method": "POST"},
    )
    assert ok.headers.get("access-control-allow-origin") == allowed
    other = client.options(
        f"{PREFIX}/auth/token",
        headers={
            "Origin": "https://site-malveillant.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert "access-control-allow-origin" not in other.headers


def test_security_headers(client):
    response = client.get(f"{PREFIX}/health")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Cache-Control"] == "no-store"
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    # Les pages de documentation chargent des scripts : pas de CSP stricte sur /docs
    assert "Content-Security-Policy" not in client.get("/docs").headers


def test_openapi_describes_the_authentication(client):
    schema = client.get("/openapi.json").json()
    for path in ("token", "refresh", "logout", "me"):
        assert f"{PREFIX}/auth/{path}" in schema["paths"]
    assert f"{PREFIX}/health" in schema["paths"]
    assert "Authentification" in schema["info"]["description"]
    assert "429" in schema["paths"][f"{PREFIX}/auth/token"]["post"]["responses"]
    assert "OAuth2PasswordBearer" in schema["components"]["securitySchemes"]


def test_docs_can_be_disabled(api_settings, api_engine):
    quiet = api_settings.model_copy(update={"api_docs_enabled": False})
    with TestClient(create_app(quiet, api_engine)) as test_client:
        assert test_client.get("/docs").status_code == 404
        assert test_client.get("/openapi.json").status_code == 404


# ---------------------------------------------------------------------------------- dépendances


@pytest.fixture(scope="module")
def guarded(api_settings, api_engine, accounts):
    """Application avec deux routes d'essai qui emploient les dépendances de l'Issue #87."""
    app = create_app(api_settings, api_engine)

    @app.get("/essai/personnel")
    def staff_only(user: Annotated[Utilisateur, Depends(require_roles(*STAFF_ROLES))]):
        return {"role": user.role}

    @app.get("/essai/portee")
    def scope(portee: Annotated[int | None, Depends(get_client_scope)]):
        return {"id_client": portee}

    with TestClient(app) as test_client:
        yield test_client


def test_required_role(guarded):
    client_token = login(guarded, "client_a").json()["access_token"]
    tech_token = login(guarded, "tech").json()["access_token"]
    assert guarded.get("/essai/personnel", headers=bearer(client_token)).status_code == 403
    assert guarded.get("/essai/personnel").status_code == 401
    ok = guarded.get("/essai/personnel", headers=bearer(tech_token))
    assert ok.status_code == 200
    assert ok.json() == {"role": ROLE_TECHNICIAN}


def test_client_scope_comes_from_the_account(guarded, companies):
    token = login(guarded, "client_a").json()["access_token"]
    assert guarded.get("/essai/portee", headers=bearer(token)).json() == {
        "id_client": companies[0].id_client
    }
    # Un paramètre ajouté par l'appelant ne change rien : le filtre vient du compte
    other = guarded.get(f"/essai/portee?id_client={companies[1].id_client}", headers=bearer(token))
    assert other.json() == {"id_client": companies[0].id_client}
    staff = login(guarded, "tech").json()["access_token"]
    assert guarded.get("/essai/portee", headers=bearer(staff)).json() == {"id_client": None}


def test_restrict_to_client(db, companies):
    everything = select(Client)
    assert len(db.scalars(restrict_to_client(everything, Client.id_client, None)).all()) >= 2
    mine = restrict_to_client(everything, Client.id_client, companies[0].id_client)
    assert [c.id_client for c in db.scalars(mine)] == [companies[0].id_client]


# ---------------------------------------------------------------------------------- configuration


def make_settings(**overrides):
    values = {
        "_env_file": None,
        "api_secret_key": "s" * 40,
        "postgres_db": "x",
        "postgres_app_password": "y",
    }
    values.update(overrides)
    return Settings(**values)


def test_short_secret_is_refused_without_echoing_it():
    with pytest.raises(ValidationError) as error:
        make_settings(api_secret_key="court-secret-visible")
    assert "court-secret-visible" not in str(error.value)


def test_wildcard_cors_origin_is_refused():
    with pytest.raises(ValidationError):
        make_settings(api_cors_origin="*")


def test_secret_key_is_required(monkeypatch):
    monkeypatch.delenv("API_SECRET_KEY", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, postgres_db="x", postgres_app_password="y")


def test_settings_do_not_print_secrets():
    text = repr(make_settings(api_secret_key="un-secret-de-test-" + "z" * 30))
    assert "un-secret-de-test" not in text


# ---------------------------------------------------------------------------------- comptes


def test_create_user_rules(db, companies):
    ok = "bonmotdepasse12"
    cases = [
        (dict(email="sans-arobase", role=ROLE_ADMIN, password=ok), "courriel"),
        (dict(email="a@demo.example", role="pirate", password=ok), "rôle"),
        (dict(email="a@demo.example", role=ROLE_ADMIN, password="court"), "mot de passe"),
        (dict(email="a@demo.example", role=ROLE_CLIENT, password=ok), "entreprise"),
        (dict(email="a@demo.example", role=ROLE_ADMIN, password=ok, client_id=1), "entreprise"),
        (
            dict(email="a@demo.example", role=ROLE_MANAGER, password=ok, team="service_desk"),
            "équipe",
        ),
        (
            dict(email="a@demo.example", role=ROLE_CLIENT, password=ok, client_id=10**9),
            "introuvable",
        ),
        (
            dict(email="a@demo.example", role=ROLE_TECHNICIAN, password=ok, team="absente"),
            "introuvable",
        ),
    ]
    for kwargs, fragment in cases:
        with pytest.raises(AccountError, match=fragment) as error:
            create_user(db, display_name="Nom", **kwargs)
        assert ok not in str(error.value)


def test_create_user_refuses_a_duplicate_email(db):
    tag, _ = new_account(db)
    with pytest.raises(AccountError, match="déjà"):
        create_user(db, f"{tag.upper()}@demo.example", "Doublon", ROLE_ADMIN, PASSWORD)


def test_email_is_case_insensitive_at_login(client, db):
    tag, _ = new_account(db)
    response = client.post(
        f"{PREFIX}/auth/token",
        data={"username": f" {tag.upper()}@demo.example ", "password": PASSWORD},
    )
    assert response.status_code == 200


def test_verify_password_edge_cases():
    hashed = security.hash_password("un-mot-de-passe-correct")
    assert security.verify_password("un-mot-de-passe-correct", hashed)
    assert not security.verify_password("autre", hashed)
    assert not security.verify_password("x", "")
    assert not security.verify_password("x", "pas-un-hache")
    assert not security.verify_password("x" * 1000, hashed)  # trop long : refusé sans calcul
