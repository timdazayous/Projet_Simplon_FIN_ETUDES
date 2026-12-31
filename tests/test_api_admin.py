"""Tests des endpoints d'administration des comptes (Issue #114), refus compris.

Ils ont besoin d'un serveur PostgreSQL de test (sautés sans lui, voir tests/conftest.py). Les
comptes et mots de passe sont jetables, créés en mémoire pour ce module.
"""

from __future__ import annotations

import logging
import re
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from src.api import accounts
from src.api.main import create_app
from src.api.models import (
    ROLE_ADMIN,
    ROLE_CLIENT,
    ROLE_MANAGER,
    ROLE_TECHNICIAN,
    Client,
    JetonRafraichissement,
    JournalAdministration,
    Utilisateur,
)

PREFIX = "/api/v1"
ADMIN = f"{PREFIX}/admin/utilisateurs"
PASSWORD = "mot-de-passe-de-test-" + secrets.token_hex(4)  # jetable, jamais un vrai secret
ACCOUNT_FIELDS = {
    "id_utilisateur",
    "courriel_pro",
    "nom_affiche",
    "role",
    "actif",
    "doit_changer_mot_de_passe",
    "date_desactivation",
    "derniere_connexion",
    "id_client",
    "code_equipe",
}


# ---------------------------------------------------------------------------------- fixtures


@pytest.fixture(scope="module")
def db(api_engine):
    with Session(api_engine) as session:
        yield session


@pytest.fixture(scope="module")
def companies(db):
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
    return [row.id_client for row in rows]


@pytest.fixture(scope="module")
def client(api_settings, api_engine, reference_data):
    with TestClient(create_app(api_settings, api_engine)) as test_client:
        yield test_client


def make_account(db, role=ROLE_ADMIN, client_id=None, team=None):
    email = f"tmp-{secrets.token_hex(6)}@demo.example"
    user = accounts.create_user(db, email, "Compte de test", role, PASSWORD, client_id, team)
    return user


def login(client, email, password=PASSWORD):
    return client.post(f"{PREFIX}/auth/token", data={"username": email, "password": password})


def headers_for(client, user, password=PASSWORD):
    response = login(client, user.courriel_pro, password)
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def admin(db):
    """Seul administrateur actif au début de chaque test (les précédents sont désactivés)."""
    db.execute(
        update(Utilisateur)
        .where(Utilisateur.role == ROLE_ADMIN, Utilisateur.actif)
        .values(actif=False, date_desactivation=datetime.now(UTC))
    )
    db.commit()
    return make_account(db)


@pytest.fixture
def auth(client, admin):
    return headers_for(client, admin)


def new_body(role=ROLE_MANAGER, **extra):
    return {
        "courriel_pro": f"new-{secrets.token_hex(6)}@demo.example",
        "nom_affiche": "Camille Martin",
        "role": role,
        **extra,
    }


def journal(db, account_id):
    db.expire_all()
    rows = db.scalars(
        select(JournalAdministration)
        .where(JournalAdministration.id_compte == account_id)
        .order_by(JournalAdministration.id_action)
    )
    return [(row.action, row.id_auteur, row.champs) for row in rows]


def reload(db, user_id):
    return db.get(Utilisateur, user_id, populate_existing=True)


ENDPOINTS = [
    ("get", "", None),
    ("get", "/{id}", None),
    ("post", "", new_body()),
    ("patch", "/{id}", {"nom_affiche": "Autre"}),
    ("post", "/{id}/desactivation", None),
]


def call(client, method, path, body, user_id, headers=None):
    kwargs = {"headers": headers or {}}
    if body is not None:
        kwargs["json"] = body
    return client.request(method.upper(), ADMIN + path.format(id=user_id), **kwargs)


# ---------------------------------------------------------------------------------- accès


@pytest.mark.parametrize(("method", "path", "body"), ENDPOINTS)
def test_without_a_valid_token_401(client, admin, method, path, body):
    assert call(client, method, path, body, admin.id_utilisateur).status_code == 401
    bad = {"Authorization": "Bearer pas-un-jeton"}
    assert call(client, method, path, body, admin.id_utilisateur, bad).status_code == 401


@pytest.mark.parametrize("role", [ROLE_CLIENT, ROLE_TECHNICIAN, ROLE_MANAGER])
@pytest.mark.parametrize(("method", "path", "body"), ENDPOINTS)
def test_other_roles_403_and_nothing_changes(
    client, db, companies, admin, role, method, path, body
):
    other = make_account(db, role, companies[0] if role == ROLE_CLIENT else None)
    headers = headers_for(client, other)
    response = call(client, method, path, body, admin.id_utilisateur, headers)
    assert response.status_code == 403
    assert reload(db, admin.id_utilisateur).actif
    assert journal(db, admin.id_utilisateur) == []


@pytest.mark.parametrize(("method", "path", "body"), [e for e in ENDPOINTS if "{id}" in e[1]])
def test_unknown_account_404_and_invalid_id_422(client, auth, method, path, body):
    assert call(client, method, path, body, 10**9, auth).status_code == 404
    for bad in (0, 2**63, "abc"):
        assert call(client, method, path, body, bad, auth).status_code == 422


def test_there_is_no_delete(client, auth, admin):
    assert client.delete(f"{ADMIN}/{admin.id_utilisateur}", headers=auth).status_code == 405


def test_cors_allows_patch_from_the_front(client, api_settings, admin):
    response = client.options(
        f"{ADMIN}/{admin.id_utilisateur}",
        headers={
            "Origin": api_settings.api_cors_origin,
            "Access-Control-Request-Method": "PATCH",
        },
    )
    assert response.status_code == 200
    assert "PATCH" in response.headers["access-control-allow-methods"]


# ---------------------------------------------------------------------------------- lecture


def test_list_and_detail(client, db, auth, admin):
    page = client.get(f"{ADMIN}?page_size=500", headers=auth).json()
    assert page["total"] >= 1 and page["page_size"] == 100
    assert all(set(item) == ACCOUNT_FIELDS for item in page["items"])
    ids = [item["id_utilisateur"] for item in page["items"]]
    assert ids == sorted(ids)
    one = client.get(f"{ADMIN}/{admin.id_utilisateur}", headers=auth)
    assert one.status_code == 200
    assert set(one.json()) == ACCOUNT_FIELDS
    assert one.json()["courriel_pro"] == admin.courriel_pro


def test_no_response_exposes_a_password_or_hash(client, db, auth, admin):
    created = client.post(ADMIN, json=new_body(), headers=auth).json()
    provisional = created["mot_de_passe_provisoire"]
    new_id = created["id_utilisateur"]
    hashed = reload(db, new_id).mot_de_passe_hache
    responses = [
        client.get(f"{ADMIN}?page_size=100", headers=auth),
        client.get(f"{ADMIN}/{new_id}", headers=auth),
        client.patch(f"{ADMIN}/{new_id}", json={"nom_affiche": "X"}, headers=auth),
        client.post(f"{ADMIN}/{new_id}/desactivation", headers=auth),
    ]
    for response in responses:
        assert response.status_code == 200
        for forbidden in (provisional, PASSWORD, "$argon2", "mot_de_passe_hache"):
            assert forbidden not in response.text
        assert "mot_de_passe_provisoire" not in response.text
    assert hashed not in str(created) and "$argon2" not in str(created)


# ---------------------------------------------------------------------------------- création


@pytest.mark.parametrize(
    ("role", "with_client", "team"),
    [
        (ROLE_CLIENT, True, None),
        (ROLE_TECHNICIAN, False, "service_desk"),
        (ROLE_TECHNICIAN, False, None),
        (ROLE_MANAGER, False, None),
        (ROLE_ADMIN, False, None),
    ],
)
def test_create_each_role(client, db, companies, auth, admin, role, with_client, team):
    body = new_body(role, id_client=companies[0] if with_client else None, code_equipe=team)
    response = client.post(ADMIN, json=body, headers=auth)
    assert response.status_code == 201
    data = response.json()
    assert set(data) == ACCOUNT_FIELDS | {"mot_de_passe_provisoire"}
    assert data["role"] == role and data["actif"] and data["doit_changer_mot_de_passe"]
    stored = reload(db, data["id_utilisateur"])
    assert stored.mot_de_passe_hache.startswith("$argon2id$")
    assert data["mot_de_passe_provisoire"] not in stored.mot_de_passe_hache
    ((action, author, fields),) = journal(db, stored.id_utilisateur)
    assert (action, author) == ("creation", admin.id_utilisateur)
    assert {"courriel_pro", "nom_affiche", "role", "mot_de_passe"} <= set(fields)


def test_provisional_passwords_are_random(client, auth):
    passwords = {
        client.post(ADMIN, json=new_body(), headers=auth).json()["mot_de_passe_provisoire"]
        for _ in range(3)
    }
    assert len(passwords) == 3 and all(len(p) >= 20 for p in passwords)


def test_duplicate_email_409_whatever_the_case(client, auth):
    body = new_body()
    assert client.post(ADMIN, json=body, headers=auth).status_code == 201
    again = {**body, "courriel_pro": f"  {body['courriel_pro'].upper()} "}
    response = client.post(ADMIN, json=again, headers=auth)
    assert response.status_code == 409
    assert body["courriel_pro"] not in response.text.lower()


def test_concurrent_duplicate_email_is_a_conflict_not_a_crash(api_engine, admin):
    email = f"double-{secrets.token_hex(4)}@demo.example"
    barrier = Barrier(2)

    def create(_):
        with Session(api_engine) as session:
            barrier.wait()
            try:
                accounts.create_user(session, email, "X", ROLE_MANAGER, PASSWORD)
                return "ok"
            except accounts.AccountConflictError:
                return "conflict"

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(create, range(2))) == ["conflict", "ok"]


INVALID_COMBINATIONS = [
    {"role": ROLE_CLIENT},  # sans entreprise
    {"role": ROLE_CLIENT, "id_client": 10**9},  # entreprise inexistante
    {"role": ROLE_CLIENT, "id_client": "company", "code_equipe": "service_desk"},
    {"role": ROLE_TECHNICIAN, "id_client": "company"},
    {"role": ROLE_MANAGER, "code_equipe": "service_desk"},
    {"role": ROLE_ADMIN, "id_client": "company"},
]


@pytest.mark.parametrize("changes", INVALID_COMBINATIONS)
def test_invalid_combinations_422_with_a_message(client, db, companies, auth, changes):
    changes = {k: companies[0] if v == "company" else v for k, v in changes.items()}
    body = new_body(changes.pop("role"), **changes)
    response = client.post(ADMIN, json=body, headers=auth)
    assert response.status_code == 422
    assert response.json()["detail"]
    email = body["courriel_pro"]
    assert db.scalar(select(Utilisateur).where(Utilisateur.courriel_pro == email)) is None


@pytest.mark.parametrize(
    "changes",
    [
        {"courriel_pro": "sans-arobase"},
        {"courriel_pro": "a\u0000b@demo.example"},
        {"nom_affiche": "   "},
        {"nom_affiche": "nul\u0000"},
        {"nom_affiche": "x" * 201},
        {"role": "pirate"},
        {"code_equipe": "absente"},
        {"id_client": True},
        {"id_client": 2**63},
        {"mot_de_passe": "choisi-par-l-appelant"},
        {"actif": False},
        {"id_utilisateur": 1},
    ],
)
def test_invalid_creation_fields_422(client, auth, changes):
    response = client.post(ADMIN, json={**new_body(), **changes}, headers=auth)
    assert response.status_code == 422, response.text


def test_lone_surrogate_is_refused_not_a_crash(client, auth):
    body = b'{"courriel_pro": "s@demo.example", "nom_affiche": "\\ud800", "role": "responsable"}'
    headers = {**auth, "Content-Type": "application/json"}
    assert client.post(ADMIN, content=body, headers=headers).status_code == 422


# ------------------------------------------------------------------- mot de passe provisoire


@pytest.fixture
def provisional(client, auth):
    data = client.post(ADMIN, json=new_body(ROLE_ADMIN), headers=auth).json()
    response = login(client, data["courriel_pro"], data["mot_de_passe_provisoire"])
    assert response.status_code == 200
    assert response.json()["doit_changer_mot_de_passe"] is True
    tokens = response.json()
    return {
        "email": data["courriel_pro"],
        "id": data["id_utilisateur"],
        "password": data["mot_de_passe_provisoire"],
        "headers": {"Authorization": f"Bearer {tokens['access_token']}"},
        "refresh": tokens["refresh_token"],
    }


def test_provisional_token_opens_no_protected_route(client, provisional):
    """Toutes les routes protégées de l'OpenAPI, y compris celles ajoutées plus tard."""
    spec = client.get("/openapi.json").json()
    checked = 0
    for path, operations in spec["paths"].items():
        if path == f"{PREFIX}/auth/mot-de-passe":
            continue
        for method, operation in operations.items():
            if not operation.get("security"):
                continue
            url = re.sub(r"\{[^}]+\}", "1", path)
            response = client.request(method.upper(), url, headers=provisional["headers"], json={})
            # 403 même si le corps ou les paramètres sont incomplets : le contrôle passe avant
            assert response.status_code == 403, (method, path, response.status_code)
            assert "Mot de passe provisoire" in response.json()["detail"]
            checked += 1
    assert checked > 20


def test_provisional_session_cannot_be_refreshed(client, provisional):
    for _ in range(2):  # le jeton n'est pas consommé : ce n'est pas une réutilisation
        response = client.post(
            f"{PREFIX}/auth/refresh", json={"refresh_token": provisional["refresh"]}
        )
        assert response.status_code == 403
        assert "access_token" not in response.text


def test_changing_the_provisional_password_unlocks_the_account(client, db, provisional):
    new = "un-nouveau-mot-de-passe-" + secrets.token_hex(4)
    response = client.post(
        f"{PREFIX}/auth/mot-de-passe",
        json={"mot_de_passe_actuel": provisional["password"], "nouveau_mot_de_passe": new},
        headers=provisional["headers"],
    )
    assert response.status_code == 204 and response.content == b""
    # Les sessions ouvertes avec le mot de passe provisoire sont mortes
    old = client.post(f"{PREFIX}/auth/refresh", json={"refresh_token": provisional["refresh"]})
    assert old.status_code == 401
    assert login(client, provisional["email"], provisional["password"]).status_code == 401
    again = login(client, provisional["email"], new)
    assert again.status_code == 200 and again.json()["doit_changer_mot_de_passe"] is False
    headers = {"Authorization": f"Bearer {again.json()['access_token']}"}
    assert client.get(ADMIN, headers=headers).status_code == 200
    actions = [row[0] for row in journal(db, provisional["id"])]
    assert actions == ["creation", "changement_mot_de_passe"]


@pytest.mark.parametrize(
    "body",
    [
        {"mot_de_passe_actuel": "faux", "nouveau_mot_de_passe": "assez-long-123456"},
        {"mot_de_passe_actuel": "current", "nouveau_mot_de_passe": "court"},
        {"mot_de_passe_actuel": "current", "nouveau_mot_de_passe": "current"},
        {"mot_de_passe_actuel": "current", "nouveau_mot_de_passe": "x" * 257},
        {"mot_de_passe_actuel": "current"},
        {"mot_de_passe_actuel": "current", "nouveau_mot_de_passe": "assez-long-123456", "a": 1},
    ],
)
def test_refused_password_changes(client, db, provisional, body):
    body = {k: provisional["password"] if v == "current" else v for k, v in body.items()}
    response = client.post(f"{PREFIX}/auth/mot-de-passe", json=body, headers=provisional["headers"])
    assert response.status_code == 422
    assert provisional["password"] not in response.text
    assert "assez-long-123456" not in response.text
    assert reload(db, provisional["id"]).doit_changer_mot_de_passe


def test_password_change_needs_a_token_and_is_rate_limited(client, db, api_settings, api_engine):
    body = {"mot_de_passe_actuel": "faux", "nouveau_mot_de_passe": "y" * 12}
    assert client.post(f"{PREFIX}/auth/mot-de-passe", json=body).status_code == 401
    user = make_account(db, ROLE_MANAGER)
    limited = api_settings.model_copy(update={"api_login_rate_limit": "3/minute"})
    with TestClient(create_app(limited, api_engine)) as test_client:
        headers = headers_for(test_client, user)
        codes = [
            test_client.post(f"{PREFIX}/auth/mot-de-passe", json=body, headers=headers).status_code
            for _ in range(4)
        ]
    # Un jeton volé ne permet pas d'essayer des mots de passe à volonté
    assert codes == [422, 422, 422, 429]


@pytest.mark.parametrize("role", [ROLE_CLIENT, ROLE_TECHNICIAN, ROLE_MANAGER])
def test_every_role_can_change_its_password(client, db, companies, role):
    user = make_account(db, role, companies[0] if role == ROLE_CLIENT else None)
    response = client.post(
        f"{PREFIX}/auth/mot-de-passe",
        json={"mot_de_passe_actuel": PASSWORD, "nouveau_mot_de_passe": "autre-" + PASSWORD},
        headers=headers_for(client, user),
    )
    assert response.status_code == 204


# ---------------------------------------------------------------------------------- modification


def test_update_name_role_team_and_company(client, db, companies, auth, admin):
    user = make_account(db, ROLE_TECHNICIAN, team="service_desk")
    url = f"{ADMIN}/{user.id_utilisateur}"
    renamed = client.patch(url, json={"nom_affiche": "  Nouveau nom "}, headers=auth)
    assert renamed.status_code == 200
    assert renamed.json()["nom_affiche"] == "Nouveau nom"
    assert renamed.json()["code_equipe"] == "service_desk"  # champ non envoyé : inchangé
    # Changer de rôle sans retirer l'équipe : 422 explicite, rien n'est modifié
    refused = client.patch(url, json={"role": ROLE_MANAGER}, headers=auth)
    assert refused.status_code == 422 and "équipe" in refused.json()["detail"]
    body = {"role": ROLE_CLIENT, "id_client": companies[0], "code_equipe": None}
    moved = client.patch(url, json=body, headers=auth)
    assert moved.status_code == 200
    assert moved.json()["id_client"] == companies[0] and moved.json()["code_equipe"] is None
    assert [(a, f) for a, _, f in journal(db, user.id_utilisateur)] == [
        ("modification", ["nom_affiche"]),
        ("modification", ["code_equipe", "id_client", "role"]),
    ]
    # Renvoyer les mêmes valeurs ne journalise rien
    assert client.patch(url, json=body, headers=auth).status_code == 200
    assert len(journal(db, user.id_utilisateur)) == 2


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"actif": False},
        {"mot_de_passe_hache": "x"},
        {"mot_de_passe_provisoire": "x"},
        {"doit_changer_mot_de_passe": False},
        {"id_utilisateur": 1},
        {"courriel_pro": "autre@demo.example"},
        {"date_desactivation": None},
        {"nom_affiche": "ok", "actif": False},
        {"nom_affiche": None},
        {"nom_affiche": ""},
        {"role": None},
        {"role": "pirate"},
        {"role": ROLE_CLIENT},
        {"id_client": 10**9},
        {"role": ROLE_CLIENT, "id_client": 10**9},
        {"code_equipe": "service_desk"},
    ],
)
def test_refused_updates_422_change_nothing(client, db, auth, body):
    user = make_account(db, ROLE_MANAGER)
    before = (user.nom_affiche, user.role, user.actif, user.mot_de_passe_hache)
    response = client.patch(f"{ADMIN}/{user.id_utilisateur}", json=body, headers=auth)
    assert response.status_code == 422, response.text
    after = reload(db, user.id_utilisateur)
    assert (after.nom_affiche, after.role, after.actif, after.mot_de_passe_hache) == before
    assert journal(db, user.id_utilisateur) == []


def test_new_role_and_company_apply_to_an_already_issued_token(client, db, companies, auth):
    user = make_account(db, ROLE_CLIENT, companies[0])
    headers = headers_for(client, user)
    assert client.get(f"{PREFIX}/clients/{companies[1]}", headers=headers).status_code == 404
    url = f"{ADMIN}/{user.id_utilisateur}"
    client.patch(url, json={"id_client": companies[1]}, headers=auth)
    assert client.get(f"{PREFIX}/clients/{companies[1]}", headers=headers).status_code == 200
    assert client.get(f"{PREFIX}/clients/{companies[0]}", headers=headers).status_code == 404
    client.patch(url, json={"role": ROLE_ADMIN, "id_client": None}, headers=auth)
    assert client.get(ADMIN, headers=headers).status_code == 200
    client.patch(url, json={"role": ROLE_MANAGER}, headers=auth)
    assert client.get(ADMIN, headers=headers).status_code == 403


def test_anonymised_account_cannot_be_renamed(client, db, auth):
    user = make_account(db, ROLE_MANAGER)
    client.post(f"{ADMIN}/{user.id_utilisateur}/desactivation", headers=auth)
    anonymous = f"{accounts.ANONYMISED_PREFIX}{user.id_utilisateur}"
    db.execute(
        update(Utilisateur)
        .where(Utilisateur.id_utilisateur == user.id_utilisateur)
        .values(courriel_pro=anonymous, nom_affiche=anonymous, mot_de_passe_hache="")
    )
    db.commit()
    url = f"{ADMIN}/{user.id_utilisateur}"
    assert client.patch(url, json={"nom_affiche": "Camille"}, headers=auth).status_code == 409
    assert client.get(url, headers=auth).status_code == 200


# ---------------------------------------------------------------------------------- désactivation


def test_deactivation_revokes_sessions_and_refuses_login(client, db, auth, admin):
    user = make_account(db, ROLE_TECHNICIAN)
    sessions = [login(client, user.courriel_pro).json() for _ in range(2)]
    url = f"{ADMIN}/{user.id_utilisateur}/desactivation"
    response = client.post(url, headers=auth)
    assert response.status_code == 200
    assert response.json()["actif"] is False and response.json()["date_desactivation"]
    for tokens in sessions:
        headers = {"Authorization": f"Bearer {tokens['access_token']}"}
        assert client.get(f"{PREFIX}/auth/me", headers=headers).status_code == 401
        refresh = {"refresh_token": tokens["refresh_token"]}
        assert client.post(f"{PREFIX}/auth/refresh", json=refresh).status_code == 401
    assert login(client, user.courriel_pro).status_code == 401
    db.expire_all()
    rows = db.scalars(
        select(JetonRafraichissement).where(
            JetonRafraichissement.id_utilisateur == user.id_utilisateur
        )
    ).all()
    assert len(rows) == 2 and all(row.date_revocation for row in rows)
    # Rejouer : la date (point de départ de la purge) et le journal ne bougent pas
    again = client.post(url, headers=auth)
    assert again.status_code == 200
    assert again.json()["date_desactivation"] == response.json()["date_desactivation"]
    assert journal(db, user.id_utilisateur) == [("desactivation", admin.id_utilisateur, ["actif"])]


# --------------------------------------------------------------------- dernier administrateur


def test_last_admin_cannot_deactivate_or_demote_itself(client, db, auth, admin):
    url = f"{ADMIN}/{admin.id_utilisateur}"
    for response in (
        client.post(f"{url}/desactivation", headers=auth),
        client.patch(url, json={"role": ROLE_MANAGER}, headers=auth),
    ):
        assert response.status_code == 409
        assert "dernier compte administrateur" in response.json()["detail"]
    after = reload(db, admin.id_utilisateur)
    assert after.actif and after.role == ROLE_ADMIN
    assert journal(db, admin.id_utilisateur) == []
    # Renommer reste permis
    assert client.patch(url, json={"nom_affiche": "Chef"}, headers=auth).status_code == 200


def test_with_two_admins_one_can_leave(client, db, auth, admin):
    make_account(db)
    response = client.patch(
        f"{ADMIN}/{admin.id_utilisateur}", json={"role": ROLE_MANAGER}, headers=auth
    )
    assert response.status_code == 200
    assert client.get(ADMIN, headers=auth).status_code == 403


def _race(api_engine, *operations):
    """Lance les opérations en même temps, chacune avec sa session ; retourne leurs issues."""
    barrier = Barrier(len(operations))

    def run(operation):
        with Session(api_engine) as session:
            session.connection()  # la connexion est ouverte avant le départ
            barrier.wait()
            try:
                operation(session)
                return "ok"
            except accounts.AccountError as error:
                return type(error).__name__

    with ThreadPoolExecutor(len(operations)) as pool:
        return sorted(pool.map(run, operations))


@pytest.mark.parametrize("attempt", range(5))
def test_two_admins_leaving_at_once_keep_one(api_engine, db, admin, attempt):
    first, second = admin.id_utilisateur, make_account(db).id_utilisateur
    outcomes = _race(
        api_engine,
        lambda s: accounts.deactivate_user(s, first, first),
        lambda s: accounts.update_user(s, second, second, {"role": ROLE_MANAGER}),
    )
    assert outcomes == ["AccountConflictError", "ok"]
    db.expire_all()
    remaining = db.scalars(
        select(Utilisateur).where(Utilisateur.role == ROLE_ADMIN, Utilisateur.actif)
    ).all()
    assert len(remaining) == 1


@pytest.mark.parametrize("attempt", range(5))
def test_two_admins_removing_each_other_keep_one(api_engine, db, admin, attempt):
    first, second = admin.id_utilisateur, make_account(db).id_utilisateur
    outcomes = _race(
        api_engine,
        lambda s: accounts.deactivate_user(s, first, second),
        lambda s: accounts.deactivate_user(s, second, first),
    )
    # Le second n'est plus administrateur quand son tour arrive
    assert outcomes == ["ActorNotAllowedError", "ok"]
    assert reload(db, first).actif != reload(db, second).actif


# ---------------------------------------------------------------------------------- journaux


def test_logs_never_contain_a_password_or_an_email(client, auth, caplog):
    body = new_body()
    with caplog.at_level(logging.DEBUG):
        created = client.post(ADMIN, json=body, headers=auth).json()
        client.post(ADMIN, json=body, headers=auth)  # 409
        password = created["mot_de_passe_provisoire"]
        token = login(client, body["courriel_pro"], password).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        for current, new in (("faux-mot-de-passe", "n" * 20), (password, "m" * 20)):
            client.post(
                f"{PREFIX}/auth/mot-de-passe",
                json={"mot_de_passe_actuel": current, "nouveau_mot_de_passe": new},
                headers=headers,
            )
        client.patch(f"{ADMIN}/{created['id_utilisateur']}", json={"a": 1}, headers=auth)
        client.post(f"{ADMIN}/{created['id_utilisateur']}/desactivation", headers=auth)
    ours = [r.getMessage() for r in caplog.records if r.name.startswith(("triage", "sqlalchemy"))]
    text = "\n".join(ours)
    assert "changement de mot de passe refusé" in text
    for secret in (password, body["courriel_pro"], "faux-mot-de-passe", "n" * 20, "m" * 20):
        assert secret not in text
