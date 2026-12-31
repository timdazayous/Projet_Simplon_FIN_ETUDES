"""Tests de tous les endpoints de données de l'API (Issue #87), refus compris.

Un petit jeu **fictif** est créé pour le module : deux entreprises (A et B) avec des tickets aux
chiffres connus (les statistiques se vérifient à la main), une troisième (C) qui porte 105 tickets
pour tester le plafond de pagination, des identités chiffrées avec une clé jetable. Sautés sans
serveur PostgreSQL de test (voir tests/conftest.py).
"""

from __future__ import annotations

import json
import logging
import secrets
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from src.api.accounts import create_user
from src.api.main import create_app
from src.api.models import (
    ROLE_ADMIN,
    ROLE_CLIENT,
    ROLE_MANAGER,
    ROLE_TECHNICIAN,
    AvisCve,
    AvisSecurite,
    AvisVersion,
    Client,
    Cve,
    Demandeur,
    Evenement,
    IdentiteDemandeur,
    JournalAccesIdentite,
    ProblemeConnu,
    ProblemeVersion,
    Produit,
    Ticket,
    TicketProduit,
    VersionProduit,
)
from src.db.crypto import Cipher, parse_key

PREFIX = "/api/v1"
PASSWORD = "mot-de-passe-de-test-" + secrets.token_hex(4)  # jetable
ENCRYPTION_KEY = secrets.token_hex(32)  # clé jetable, jamais celle du poste
CLEAR_IDENTITY = {
    "nom": "Durandtest",
    "prenom": "Camilletest",
    "courriel": "camille.durandtest@client-a.example",
    "telephone": "0100000000",
}
TAGS = ("client_a", "client_b", "tech", "manager", "admin")
STAFF = ("tech", "manager", "admin")


def utc(year, month, day, hour=9):
    return datetime(year, month, day, hour, tzinfo=UTC)


# ---------------------------------------------------------------------------------- jeu fictif


@pytest.fixture(scope="module")
def data(api_engine):
    """Entreprises, comptes, demandeurs, tickets, événements, produits, avis et problèmes."""
    cipher = Cipher(parse_key(ENCRYPTION_KEY))
    with Session(api_engine) as db:
        company = {}
        for tag in ("A", "B", "C"):
            row = Client(
                raison_sociale=f"Entreprise {tag}",
                date_souscription=date(2025, 1, 1),
                code_contrat="standard" if tag != "C" else "premium",
            )
            db.add(row)
            company[tag] = row
        db.flush()

        specs = {
            "client_a": (ROLE_CLIENT, company["A"].id_client, None),
            "client_b": (ROLE_CLIENT, company["B"].id_client, None),
            "tech": (ROLE_TECHNICIAN, None, "service_desk"),
            "manager": (ROLE_MANAGER, None, None),
            "admin": (ROLE_ADMIN, None, None),
        }
        users = {
            tag: create_user(db, f"{tag}@demo.example", f"Compte {tag}", role, PASSWORD, cid, team)
            for tag, (role, cid, team) in specs.items()
        }

        pseudonym = "p-" + secrets.token_hex(8)
        requester = Demandeur(pseudonyme=pseudonym, id_client=company["A"].id_client)
        orphan = Demandeur(pseudonyme="p-" + secrets.token_hex(8), id_client=company["A"].id_client)
        db.add_all([requester, orphan])
        db.flush()
        db.add(
            IdentiteDemandeur(
                id_demandeur=requester.id_demandeur,
                **{
                    column: cipher.encrypt(value, f"{column}:{pseudonym}")
                    for column, value in CLEAR_IDENTITY.items()
                },
            )
        )  # `orphan` n'a pas d'identité (purgée)

        def ticket(client_id, tag, opened, **fields):
            row = Ticket(
                reference_origine=f"ref-{tag}",
                nature=fields.pop("nature", "ticket"),
                objet=f"Objet masqué {tag}",
                date_ouverture=opened,
                id_client=client_id,
                **fields,
            )
            db.add(row)
            db.flush()
            return row

        a1 = ticket(
            company["A"].id_client,
            "a1",
            utc(2026, 3, 10, 9),
            statut="resolu",
            date_resolution=utc(2026, 3, 10, 13),
            echeance=utc(2026, 3, 10, 12),
            code_categorie="messaging",
            code_type="incident",
            code_priorite="P1",
            code_equipe="cloud_collab",
            id_demandeur=requester.id_demandeur,
            canal="support_email",
        )  # résolu en 4 h, échéance dépassée
        a2 = ticket(
            company["A"].id_client,
            "a2",
            utc(2026, 3, 12, 8),
            statut="clos",
            date_resolution=utc(2026, 3, 12, 14),
            echeance=utc(2026, 3, 12, 20),
            code_categorie="network",
            code_type="incident",
            code_priorite="P2",
            code_equipe="systems_network",
        )  # résolu en 6 h, dans les temps
        a3 = ticket(
            company["A"].id_client,
            "a3",
            utc(2026, 4, 2, 6),
            nature="alerte",
            statut="nouveau",
            code_categorie="network",
            code_type="incident",
            code_priorite="P2",
            code_equipe="systems_network",
            canal="monitoring_connector",
        )  # alerte, sans échéance
        b1 = ticket(
            company["B"].id_client,
            "b1",
            utc(2026, 3, 20, 9),
            statut="resolu",
            date_resolution=utc(2026, 3, 20, 11),
            echeance=utc(2026, 3, 20, 13),
            code_categorie="printing",
            code_type="service_request",
            code_priorite="P1",
            code_equipe="service_desk",
        )  # résolu en 2 h, dans les temps
        b2 = ticket(
            company["B"].id_client,
            "b2",
            utc(2026, 5, 1, 9),
            statut="en_cours",
            code_categorie="printing",
            code_type="incident",
            code_priorite="P3",
            code_equipe="service_desk",
        )

        # Plafond de pagination : 105 tickets de l'entreprise C, hors période des statistiques
        db.execute(
            insert(Ticket),
            [
                {
                    "nature": "ticket",
                    "objet": f"Lot {i}",
                    "date_ouverture": utc(2025, 6, 1) + timedelta(minutes=i),
                    "id_client": company["C"].id_client,
                }
                for i in range(105)
            ],
        )

        db.add_all(
            [
                Evenement(
                    nature="message_client",
                    date=utc(2026, 3, 10, 9),
                    id_ticket=a1.id_ticket,
                    contenu="Message masqué du client",
                ),
                Evenement(
                    nature="note",
                    date=utc(2026, 3, 10, 10),
                    id_ticket=a1.id_ticket,
                    contenu="NOTE INTERNE du technicien",
                ),
                Evenement(
                    nature="reponse_technicien",
                    date=utc(2026, 3, 10, 11),
                    id_ticket=a1.id_ticket,
                    contenu="Réponse masquée",
                    cle_correlation="cle-interne-secrete",
                ),
                Evenement(
                    nature="alerte",
                    date=utc(2026, 4, 2, 6),
                    id_ticket=a3.id_ticket,
                    contenu="Disque presque plein",
                    outil_supervision="zabbix",
                    gravite_origine="High",
                    etat_alerte="probleme",
                ),
            ]
        )

        product = Produit(code="windows-server", libelle="Windows Server", famille="os")
        db.add(product)
        db.flush()
        version = VersionProduit(
            version="2022",
            libelle="Windows Server 2022",
            date_sortie=date(2021, 8, 18),
            fin_support_securite=date(2031, 10, 14),
            code_produit="windows-server",
        )
        db.add_all([version, VersionProduit(version="2019", code_produit="windows-server")])
        db.flush()
        db.add_all(
            [
                TicketProduit(
                    id_ticket=a1.id_ticket, code_produit="windows-server", version_citee="2022"
                ),
                AvisSecurite(
                    reference="CERTFR-2026-AVI-0001",
                    titre="Vulnérabilité fictive",
                    resume="Résumé fictif",
                    date_publication=date(2026, 2, 1),
                    url="https://example.invalid/avis/1",
                ),
                AvisSecurite(
                    reference="CERTFR-2025-AVI-0002",
                    titre="Autre avis fictif",
                    date_publication=date(2025, 6, 1),
                ),
                Cve(identifiant="CVE-2026-0001"),
                ProblemeConnu(
                    id_probleme="WS2022-KI-1",
                    titre="Problème fictif",
                    statut="Confirmé",
                    kb_origine="KB0000001",
                    kb_correctif="KB0000002",
                    date_publication=date(2026, 1, 15),
                ),
                ProblemeConnu(
                    id_probleme="WS2022-KI-2",
                    titre="Ancien problème fictif",
                    statut="Résolu",
                    date_publication=date(2025, 1, 1),
                ),
            ]
        )
        db.flush()
        db.add_all(
            [
                AvisCve(reference="CERTFR-2026-AVI-0001", identifiant="CVE-2026-0001"),
                AvisVersion(
                    reference="CERTFR-2026-AVI-0001", id_version_produit=version.id_version_produit
                ),
                ProblemeVersion(
                    id_probleme="WS2022-KI-1", id_version_produit=version.id_version_produit
                ),
            ]
        )
        db.commit()
        return {
            "company": {tag: row.id_client for tag, row in company.items()},
            "users": {tag: row.id_utilisateur for tag, row in users.items()},
            "tickets": {
                "a1": a1.id_ticket,
                "a2": a2.id_ticket,
                "a3": a3.id_ticket,
                "b1": b1.id_ticket,
                "b2": b2.id_ticket,
            },
            "requester": requester.id_demandeur,
            "orphan": orphan.id_demandeur,
            "pseudonym": pseudonym,
        }


@pytest.fixture(scope="module")
def client(api_settings, api_engine, data):
    settings = api_settings.model_copy(update={"db_encryption_key": SecretStr(ENCRYPTION_KEY)})
    with TestClient(create_app(settings, api_engine)) as test_client:
        yield test_client


@pytest.fixture(scope="module")
def headers(client, data):
    """En-têtes d'authentification de chaque compte (une connexion par compte)."""
    result = {}
    for tag in TAGS:
        response = client.post(
            f"{PREFIX}/auth/token", data={"username": f"{tag}@demo.example", "password": PASSWORD}
        )
        assert response.status_code == 200
        result[tag] = {"Authorization": f"Bearer {response.json()['access_token']}"}
    return result


@pytest.fixture(scope="module")
def db(api_engine):
    with Session(api_engine) as session:
        yield session


def get(client, headers, tag, path, **params):
    return client.get(f"{PREFIX}{path}", headers=headers[tag] if tag else {}, params=params)


# ------------------------------------------------------------------ authentification, partout

ALL_ROUTES = [
    "/tickets",
    "/tickets/1",
    "/tickets/1/evenements",
    "/clients",
    "/clients/1",
    "/referentiels/categories",
    "/referentiels/types",
    "/referentiels/priorites",
    "/referentiels/equipes",
    "/referentiels/contrats",
    "/referentiels/produits",
    "/referentiels/produits/windows-server/versions",
    "/referentiels/avis-securite",
    "/referentiels/avis-securite/CERTFR-2026-AVI-0001",
    "/referentiels/problemes-connus",
    "/referentiels/problemes-connus/WS2022-KI-1",
    "/statistiques/volumes?group_by=mois",
    "/statistiques/delais-resolution",
    "/statistiques/sla",
    "/demandeurs/1/identite",
]


@pytest.mark.parametrize("path", ALL_ROUTES)
def test_every_data_route_requires_a_token(client, path):
    assert client.get(f"{PREFIX}{path}").status_code == 401
    bad = client.get(f"{PREFIX}{path}", headers={"Authorization": "Bearer pas-un-jeton"})
    assert bad.status_code == 401


def test_the_api_is_read_only(client, headers):
    for method in ("post", "put", "patch", "delete"):
        response = getattr(client, method)(f"{PREFIX}/tickets", headers=headers["admin"])
        assert response.status_code == 405


# ------------------------------------------------------------------------------------- tickets


def test_staff_lists_every_ticket_newest_first(client, headers, data):
    body = get(client, headers, "tech", "/tickets", page_size=100).json()
    assert body["total"] == 5 + 105
    assert body["page"] == 1 and body["page_size"] == 100
    opened = [item["date_ouverture"] for item in body["items"]]
    assert opened == sorted(opened, reverse=True)
    assert body["items"][0]["id_ticket"] == data["tickets"]["b2"]  # le plus récent de 2026


def test_ticket_summary_fields(client, headers, data):
    body = get(client, headers, "tech", "/tickets", id_client=data["company"]["A"]).json()
    first = next(i for i in body["items"] if i["id_ticket"] == data["tickets"]["a1"])
    assert set(first) == {
        "id_ticket",
        "reference_origine",
        "nature",
        "canal",
        "objet",
        "statut",
        "date_ouverture",
        "date_resolution",
        "date_cloture",
        "echeance",
        "id_client",
        "code_categorie",
        "code_type",
        "code_priorite",
        "code_equipe",
    }
    assert first["code_priorite"] == "P1" and first["statut"] == "resolu"


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"statut": "en_cours"}, {"b2"}),
        ({"statut": "resolu"}, {"a1", "b1"}),
        ({"categorie": "network"}, {"a2", "a3"}),
        ({"type": "service_request"}, {"b1"}),
        ({"priorite": "P1"}, {"a1", "b1"}),
        ({"equipe": "service_desk"}, {"b1", "b2"}),
        ({"nature": "alerte"}, {"a3"}),
        ({"date_from": "2026-03-12", "date_to": "2026-03-20"}, {"a2", "b1"}),
        ({"date_from": "2026-04-01"}, {"a3", "b2"}),
        ({"priorite": "P2", "categorie": "network", "nature": "ticket"}, {"a2"}),
    ],
)
def test_ticket_filters(client, headers, data, params, expected):
    # Sans date_from, les 105 tickets de 2025 de l'entreprise C s'ajouteraient aux résultats
    body = get(
        client, headers, "admin", "/tickets", page_size=100, **{"date_from": "2026-01-01", **params}
    ).json()
    names = {name: ident for name, ident in data["tickets"].items()}
    assert {i["id_ticket"] for i in body["items"]} == {names[n] for n in expected}
    assert body["total"] == len(expected)


def test_pagination_walks_through_all_pages_without_overlap(client, headers):
    seen = []
    for page in (1, 2, 3):
        body = get(
            client, headers, "tech", "/tickets", page=page, page_size=2, date_from="2026-01-01"
        ).json()
        assert body["total"] == 5 and len(body["items"]) == (2 if page < 3 else 1)
        seen += [i["id_ticket"] for i in body["items"]]
    assert len(seen) == len(set(seen)) == 5
    assert (
        get(
            client, headers, "tech", "/tickets", page=4, page_size=2, date_from="2026-01-01"
        ).json()["items"]
        == []
    )


def test_a_too_large_page_size_is_reduced_to_100_and_signalled(client, headers):
    response = get(client, headers, "tech", "/tickets", page_size=5000)
    body = response.json()
    assert response.status_code == 200
    assert len(body["items"]) == 100 and body["page_size"] == 100
    assert body["pages"] == -(-body["total"] // 100)
    assert response.headers["X-Page-Size-Adjusted"] == "100"
    normal = get(client, headers, "tech", "/tickets", page_size=100)
    assert "X-Page-Size-Adjusted" not in normal.headers


def test_a_page_never_exceeds_100_items(client, headers):
    assert len(get(client, headers, "tech", "/tickets", page_size=100).json()["items"]) == 100
    assert get(client, headers, "tech", "/tickets", page_size=101).status_code == 200
    assert get(client, headers, "tech", "/tickets", page_size=0).status_code == 422
    assert get(client, headers, "tech", "/tickets", page=0).status_code == 422
    assert get(client, headers, "tech", "/tickets", page=10_001).status_code == 422


@pytest.mark.parametrize(
    "params",
    [
        {"statut": "inconnu"},
        {"categorie": "pirate"},
        {"priorite": "P9"},
        {"equipe": "x"},
        {"nature": "autre"},
        {"date_from": "pas-une-date"},
        {"date_from": "2026-05-01", "date_to": "2026-01-01"},
        {"id_client": "abc"},
        {"id_client": 0},
    ],
)
def test_invalid_ticket_filters_are_refused_without_echo(client, headers, params):
    response = get(client, headers, "tech", "/tickets", **params)
    assert response.status_code == 422
    # L'erreur donne le champ et le motif, jamais la valeur reçue
    detail = response.json()["detail"]
    assert isinstance(detail, str) or all(set(error) == {"loc", "msg"} for error in detail)


def test_sql_injection_attempt_is_a_plain_validation_error(client, headers):
    response = get(client, headers, "tech", "/tickets", statut="x'; DROP TABLE ticket;--")
    assert response.status_code == 422
    assert get(client, headers, "tech", "/tickets").status_code == 200  # la table existe toujours


def test_client_account_only_lists_its_own_tickets(client, headers, data):
    body = get(client, headers, "client_a", "/tickets", page_size=100).json()
    assert {i["id_ticket"] for i in body["items"]} == {
        data["tickets"][n] for n in ("a1", "a2", "a3")
    }
    assert body["total"] == 3
    assert {i["id_client"] for i in body["items"]} == {data["company"]["A"]}


def test_client_account_cannot_filter_on_another_company(client, headers, data):
    own = get(client, headers, "client_a", "/tickets", id_client=data["company"]["A"])
    assert own.status_code == 200 and own.json()["total"] == 3
    other = get(client, headers, "client_a", "/tickets", id_client=data["company"]["B"])
    assert other.status_code == 404


def test_ticket_detail_with_events_and_products(client, headers, data):
    response = get(client, headers, "tech", f"/tickets/{data['tickets']['a1']}")
    assert response.status_code == 200
    body = response.json()
    assert body["id_demandeur"] == data["requester"]
    assert body["nombre_evenements"] == 3
    assert [e["nature"] for e in body["evenements"]] == [
        "message_client",
        "note",
        "reponse_technicien",
    ]
    assert set(body["evenements"][0]) == {
        "id_evenement",
        "nature",
        "date",
        "contenu",
        "outil_supervision",
        "gravite_origine",
        "etat_alerte",
    }
    assert body["produits"] == [
        {"code_produit": "windows-server", "libelle": "Windows Server", "version_citee": "2022"}
    ]


def test_ticket_detail_of_an_alert(client, headers, data):
    body = get(client, headers, "tech", f"/tickets/{data['tickets']['a3']}").json()
    assert body["nature"] == "alerte" and body["echeance"] is None
    event = body["evenements"][0]
    assert (event["outil_supervision"], event["gravite_origine"], event["etat_alerte"]) == (
        "zabbix",
        "High",
        "probleme",
    )


def test_client_detail_hides_internal_notes_and_the_requester(client, headers, data):
    body = get(client, headers, "client_a", f"/tickets/{data['tickets']['a1']}").json()
    assert body["id_demandeur"] is None
    assert body["nombre_evenements"] == 2
    assert [e["nature"] for e in body["evenements"]] == ["message_client", "reponse_technicien"]
    assert "NOTE INTERNE" not in json.dumps(body)


@pytest.mark.parametrize("owner", ["a1", "a2", "a3"])
def test_client_b_gets_404_on_a_ticket_of_company_a(client, headers, data, owner):
    """OWASP API1 : mêmes réponse et même message qu'un ticket qui n'existe pas."""
    ident = data["tickets"][owner]
    foreign = get(client, headers, "client_b", f"/tickets/{ident}")
    missing = get(client, headers, "client_b", "/tickets/999999999")
    assert foreign.status_code == 404
    assert foreign.json() == missing.json()
    assert get(client, headers, "client_b", f"/tickets/{ident}/evenements").status_code == 404
    # Le personnel, lui, le voit
    assert get(client, headers, "tech", f"/tickets/{ident}").status_code == 200


def test_ticket_events_are_paginated(client, headers, data):
    body = get(
        client, headers, "tech", f"/tickets/{data['tickets']['a1']}/evenements", page_size=2
    ).json()
    assert body["total"] == 3 and len(body["items"]) == 2
    rest = get(
        client, headers, "tech", f"/tickets/{data['tickets']['a1']}/evenements", page=2, page_size=2
    ).json()
    assert [e["nature"] for e in rest["items"]] == ["reponse_technicien"]
    assert (
        get(client, headers, "client_a", f"/tickets/{data['tickets']['a1']}/evenements").json()[
            "total"
        ]
        == 2
    )


def test_unknown_or_malformed_ticket_identifiers(client, headers):
    assert get(client, headers, "tech", "/tickets/999999999").status_code == 404
    assert get(client, headers, "tech", "/tickets/abc").status_code == 422
    assert get(client, headers, "tech", "/tickets/0").status_code == 422
    assert get(client, headers, "tech", f"/tickets/{2**70}").status_code == 422


# ------------------------------------------------------------------------------------- clients


def test_staff_lists_clients_and_filters(client, headers, data):
    body = get(client, headers, "tech", "/clients").json()
    assert body["total"] == 3
    assert [c["raison_sociale"] for c in body["items"]] == [
        "Entreprise A",
        "Entreprise B",
        "Entreprise C",
    ]
    assert set(body["items"][0]) == {
        "id_client",
        "raison_sociale",
        "secteur",
        "date_souscription",
        "actif",
        "code_contrat",
    }
    premium = get(client, headers, "tech", "/clients", code_contrat="premium").json()
    assert [c["raison_sociale"] for c in premium["items"]] == ["Entreprise C"]
    assert get(client, headers, "tech", "/clients", actif="false").json()["total"] == 0
    assert get(client, headers, "tech", "/clients", code_contrat="gold").status_code == 422


def test_client_account_only_sees_its_own_company(client, headers, data):
    body = get(client, headers, "client_a", "/clients").json()
    assert body["total"] == 1 and body["items"][0]["id_client"] == data["company"]["A"]
    own = get(client, headers, "client_a", f"/clients/{data['company']['A']}")
    assert own.status_code == 200
    assert own.json()["contrat"]["code"] == "standard"
    assert own.json()["contrat"]["plage_couverture"]


def test_client_b_gets_404_on_company_a(client, headers, data):
    foreign = get(client, headers, "client_b", f"/clients/{data['company']['A']}")
    missing = get(client, headers, "client_b", "/clients/999999999")
    assert foreign.status_code == 404 and foreign.json() == missing.json()
    assert get(client, headers, "tech", f"/clients/{data['company']['A']}").status_code == 200


# ---------------------------------------------------------------------------------- référentiels


def test_taxonomy_referentials(client, headers):
    categories = get(client, headers, "client_a", "/referentiels/categories").json()
    assert len(categories) == 12 and {"code", "libelle", "description"} == set(categories[0])
    assert len(get(client, headers, "tech", "/referentiels/types").json()) == 3
    priorities = get(client, headers, "tech", "/referentiels/priorites").json()
    assert [p["code"] for p in priorities] == ["P1", "P2", "P3", "P4"]
    assert [p["rang"] for p in priorities] == [1, 2, 3, 4]
    assert len(get(client, headers, "tech", "/referentiels/equipes").json()) == 6


def test_contracts_with_sla(client, headers):
    contracts = {
        c["code"]: c for c in get(client, headers, "tech", "/referentiels/contrats").json()
    }
    assert set(contracts) == {"essential", "standard", "premium"}
    assert {s["code_priorite"]: s["delai_resolution_h"] for s in contracts["premium"]["sla"]} == {
        "P1": 1,
        "P2": 4,
        "P3": 24,
        "P4": 72,
    }


def test_products_and_versions(client, headers):
    products = get(client, headers, "tech", "/referentiels/produits").json()
    assert products["total"] == 1 and products["items"][0]["code"] == "windows-server"
    assert get(client, headers, "tech", "/referentiels/produits", famille="os").json()["total"] == 1
    assert get(client, headers, "tech", "/referentiels/produits", famille="x").json()["total"] == 0
    versions = get(client, headers, "tech", "/referentiels/produits/windows-server/versions").json()
    assert [v["version"] for v in versions["items"]] == ["2022", "2019"]
    assert set(versions["items"][0]) == {
        "version",
        "libelle",
        "date_sortie",
        "fin_support_actif",
        "fin_support_securite",
        "lts",
    }
    assert (
        get(client, headers, "tech", "/referentiels/produits/inconnu/versions").status_code == 404
    )


def test_security_advisories(client, headers):
    listing = get(client, headers, "client_a", "/referentiels/avis-securite").json()
    assert [a["reference"] for a in listing["items"]] == [
        "CERTFR-2026-AVI-0001",
        "CERTFR-2025-AVI-0002",
    ]
    only_recent = get(
        client, headers, "tech", "/referentiels/avis-securite", date_from="2026-01-01"
    ).json()
    assert only_recent["total"] == 1
    by_product = get(
        client, headers, "tech", "/referentiels/avis-securite", produit="windows-server"
    ).json()
    assert [a["reference"] for a in by_product["items"]] == ["CERTFR-2026-AVI-0001"]
    detail = get(client, headers, "tech", "/referentiels/avis-securite/CERTFR-2026-AVI-0001").json()
    assert detail["resume"] == "Résumé fictif" and detail["cves"] == ["CVE-2026-0001"]
    assert detail["versions"] == [{"code_produit": "windows-server", "version": "2022"}]
    assert get(client, headers, "tech", "/referentiels/avis-securite/NOPE").status_code == 404


def test_known_issues(client, headers):
    listing = get(client, headers, "tech", "/referentiels/problemes-connus").json()
    assert [p["id_probleme"] for p in listing["items"]] == ["WS2022-KI-1", "WS2022-KI-2"]
    assert (
        get(client, headers, "tech", "/referentiels/problemes-connus", statut="Résolu").json()[
            "total"
        ]
        == 1
    )
    detail = get(client, headers, "tech", "/referentiels/problemes-connus/WS2022-KI-1").json()
    assert detail["kb_correctif"] == "KB0000002"
    assert detail["versions"] == [{"code_produit": "windows-server", "version": "2022"}]
    assert get(client, headers, "tech", "/referentiels/problemes-connus/NOPE").status_code == 404


# ----------------------------------------------------------------------------------- statistiques

YEAR = {"date_from": "2026-01-01", "date_to": "2026-12-31"}


def test_volumes_by_month(client, headers):
    body = get(client, headers, "tech", "/statistiques/volumes", group_by="mois", **YEAR).json()
    assert [(i["cle"], i["nombre"]) for i in body["items"]] == [
        ("2026-03", 3),
        ("2026-04", 1),
        ("2026-05", 1),
    ]
    assert body["total"] == 5 and body["group_by"] == "mois"


def test_volumes_by_category_priority_and_client(client, headers, data):
    by_category = get(
        client, headers, "tech", "/statistiques/volumes", group_by="categorie", **YEAR
    ).json()
    assert {i["cle"]: i["nombre"] for i in by_category["items"]} == {
        "messaging": 1,
        "network": 2,
        "printing": 2,
    }
    assert next(i for i in by_category["items"] if i["cle"] == "printing")["libelle"]
    by_priority = get(
        client, headers, "tech", "/statistiques/volumes", group_by="priorite", **YEAR
    ).json()
    assert [(i["cle"], i["nombre"]) for i in by_priority["items"]] == [
        ("P1", 2),
        ("P2", 2),
        ("P3", 1),
    ]
    by_client = get(
        client, headers, "tech", "/statistiques/volumes", group_by="client", **YEAR
    ).json()
    assert {i["libelle"]: i["nombre"] for i in by_client["items"]} == {
        "Entreprise A": 3,
        "Entreprise B": 2,
    }


def test_volumes_period_filters_the_lot_of_105(client, headers):
    body = get(
        client,
        headers,
        "tech",
        "/statistiques/volumes",
        group_by="mois",
        date_from="2025-06-01",
        date_to="2025-06-30",
    ).json()
    assert body["total"] == 105


def test_client_account_statistics_are_limited_to_its_company(client, headers, data):
    body = get(client, headers, "client_a", "/statistiques/volumes", group_by="mois", **YEAR).json()
    assert [(i["cle"], i["nombre"]) for i in body["items"]] == [("2026-03", 2), ("2026-04", 1)]
    by_client = get(
        client, headers, "client_a", "/statistiques/volumes", group_by="client", **YEAR
    ).json()
    assert [i["libelle"] for i in by_client["items"]] == ["Entreprise A"]
    assert get(client, headers, "client_a", "/statistiques/sla", **YEAR).json()["items"] == [
        {"code_priorite": "P1", "nombre_tickets": 1, "respectes": 0, "taux_respect": 0.0},
        {"code_priorite": "P2", "nombre_tickets": 1, "respectes": 1, "taux_respect": 1.0},
    ]


@pytest.mark.parametrize(
    "path", ["/statistiques/volumes", "/statistiques/delais-resolution", "/statistiques/sla"]
)
def test_client_gets_404_for_statistics_of_another_company(client, headers, data, path):
    params = {"group_by": "mois"} if path.endswith("volumes") else {}
    other = get(client, headers, "client_a", path, id_client=data["company"]["B"], **params)
    assert other.status_code == 404
    own = get(client, headers, "client_a", path, id_client=data["company"]["A"], **params)
    assert own.status_code == 200
    staff = get(client, headers, "tech", path, id_client=data["company"]["B"], **params)
    assert staff.status_code == 200


def test_resolution_delays(client, headers):
    overall = get(client, headers, "tech", "/statistiques/delais-resolution", **YEAR).json()
    assert overall["items"] == [
        {"cle": None, "libelle": None, "nombre_tickets": 3, "delai_moyen_heures": 4.0}
    ]
    by_priority = get(
        client, headers, "tech", "/statistiques/delais-resolution", group_by="priorite", **YEAR
    ).json()
    assert [
        (i["cle"], i["nombre_tickets"], i["delai_moyen_heures"]) for i in by_priority["items"]
    ] == [("P1", 2, 3.0), ("P2", 1, 6.0)]
    by_category = get(
        client, headers, "tech", "/statistiques/delais-resolution", group_by="categorie", **YEAR
    ).json()
    assert {i["cle"]: i["delai_moyen_heures"] for i in by_category["items"]} == {
        "messaging": 4.0,
        "network": 6.0,
        "printing": 2.0,
    }


def test_resolution_delay_without_data_has_no_average(client, headers):
    body = get(
        client,
        headers,
        "tech",
        "/statistiques/delais-resolution",
        date_from="2020-01-01",
        date_to="2020-01-31",
    ).json()
    assert body["items"] == [
        {"cle": None, "libelle": None, "nombre_tickets": 0, "delai_moyen_heures": None}
    ]


def test_sla_compliance(client, headers):
    body = get(client, headers, "tech", "/statistiques/sla", **YEAR).json()
    assert body["items"] == [
        {"code_priorite": "P1", "nombre_tickets": 2, "respectes": 1, "taux_respect": 0.5},
        {"code_priorite": "P2", "nombre_tickets": 1, "respectes": 1, "taux_respect": 1.0},
    ]


@pytest.mark.parametrize(
    "params",
    [
        {"group_by": "annee"},
        {"group_by": "mois", "date_from": "2020-01-01", "date_to": "2026-12-31"},  # plus de 1 100 j
        {"group_by": "mois", "date_from": "2026-06-01", "date_to": "2026-01-01"},
        {"group_by": "mois", "date_from": "hier"},
        {},  # group_by obligatoire pour les volumes
    ],
)
def test_statistics_validate_period_and_grouping(client, headers, params):
    assert get(client, headers, "tech", "/statistiques/volumes", **params).status_code == 422


def test_statistics_period_limit_comes_from_the_settings(api_settings, api_engine, data):
    settings = api_settings.model_copy(update={"stats_max_period_days": 60})
    with TestClient(create_app(settings, api_engine)) as limited:
        token = limited.post(
            f"{PREFIX}/auth/token", data={"username": "tech@demo.example", "password": PASSWORD}
        ).json()["access_token"]
        auth = {"Authorization": f"Bearer {token}"}
        url = f"{PREFIX}/statistiques/volumes"
        ok = {"group_by": "mois", "date_from": "2026-01-01", "date_to": "2026-02-28"}
        too_long = {"group_by": "mois", "date_from": "2026-01-01", "date_to": "2026-06-30"}
        assert limited.get(url, params=ok, headers=auth).status_code == 200
        refused = limited.get(url, params=too_long, headers=auth)
        assert refused.status_code == 422 and "60 jours" in refused.json()["detail"]


def test_statistics_default_period_is_the_last_365_days(client, headers):
    body = get(client, headers, "tech", "/statistiques/sla").json()
    end = date.fromisoformat(body["date_to"])
    assert end == datetime.now(UTC).date()
    assert (end - date.fromisoformat(body["date_from"])).days == 365


def test_statistics_are_computed_by_the_database(client, headers, api_engine):
    """Une seule requête d'agrégation par appel, et aucun ticket lu (le résultat est un agrégat)."""
    from sqlalchemy import event

    statements = []

    def record(conn, cursor, statement, *args):
        statements.append(statement)

    event.listen(api_engine, "before_cursor_execute", record)
    try:
        get(client, headers, "tech", "/statistiques/volumes", group_by="categorie", **YEAR)
    finally:
        event.remove(api_engine, "before_cursor_execute", record)
    selects = [s for s in statements if "FROM ticket" in s]
    assert len(selects) == 1 and "GROUP BY" in selects[0] and "count(" in selects[0]


# ----------------------------------------------------------------------------------- identités


def test_manager_and_admin_read_identity_and_each_read_is_logged(client, headers, data, db):
    before = db.scalar(select(JournalAccesIdentite).order_by(JournalAccesIdentite.id_acces.desc()))
    last = before.id_acces if before else 0
    for tag in ("manager", "admin"):
        response = get(client, headers, tag, f"/demandeurs/{data['requester']}/identite")
        assert response.status_code == 200
        assert response.json() == {"id_demandeur": data["requester"], **CLEAR_IDENTITY}
    db.expire_all()
    rows = db.scalars(
        select(JournalAccesIdentite)
        .where(JournalAccesIdentite.id_acces > last)
        .order_by(JournalAccesIdentite.id_acces)
    ).all()
    assert [(r.id_utilisateur, r.id_demandeur) for r in rows] == [
        (data["users"]["manager"], data["requester"]),
        (data["users"]["admin"], data["requester"]),
    ]
    assert all(r.date is not None for r in rows)
    # Le journal n'a aucune colonne qui puisse contenir la valeur lue
    assert {c.name for c in JournalAccesIdentite.__table__.columns} == {
        "id_acces",
        "date",
        "id_utilisateur",
        "id_demandeur",
    }


@pytest.mark.parametrize("tag", ["tech", "client_a", "client_b"])
def test_other_roles_cannot_read_identities_and_leave_no_trace(client, headers, data, db, tag):
    count = len(db.scalars(select(JournalAccesIdentite.id_acces)).all())
    response = get(client, headers, tag, f"/demandeurs/{data['requester']}/identite")
    assert response.status_code == 403
    assert CLEAR_IDENTITY["nom"] not in response.text
    db.expire_all()
    assert len(db.scalars(select(JournalAccesIdentite.id_acces)).all()) == count


def test_identity_of_unknown_or_purged_requester_is_404_and_not_logged(client, headers, data, db):
    count = len(db.scalars(select(JournalAccesIdentite.id_acces)).all())
    assert (
        get(client, headers, "manager", f"/demandeurs/{data['orphan']}/identite").status_code == 404
    )
    assert get(client, headers, "manager", "/demandeurs/999999999/identite").status_code == 404
    assert get(client, headers, "manager", "/demandeurs/abc/identite").status_code == 422
    db.expire_all()
    assert len(db.scalars(select(JournalAccesIdentite.id_acces)).all()) == count


def test_identity_is_unavailable_without_the_encryption_key(api_settings, api_engine, data):
    settings = api_settings.model_copy(update={"db_encryption_key": None})
    with TestClient(create_app(settings, api_engine)) as no_key:
        token = no_key.post(
            f"{PREFIX}/auth/token", data={"username": "manager@demo.example", "password": PASSWORD}
        ).json()["access_token"]
        response = no_key.get(
            f"{PREFIX}/demandeurs/{data['requester']}/identite",
            headers={"Authorization": f"Bearer {token}"},
        )
    assert response.status_code == 503


def test_identity_with_the_wrong_key_is_unavailable_and_not_logged(
    api_settings, api_engine, data, db, caplog
):
    wrong = api_settings.model_copy(update={"db_encryption_key": SecretStr(secrets.token_hex(32))})
    count = len(db.scalars(select(JournalAccesIdentite.id_acces)).all())
    with TestClient(create_app(wrong, api_engine)) as other:
        token = other.post(
            f"{PREFIX}/auth/token", data={"username": "manager@demo.example", "password": PASSWORD}
        ).json()["access_token"]
        with caplog.at_level(logging.DEBUG):
            response = other.get(
                f"{PREFIX}/demandeurs/{data['requester']}/identite",
                headers={"Authorization": f"Bearer {token}"},
            )
    assert response.status_code == 503
    assert CLEAR_IDENTITY["nom"] not in caplog.text + response.text
    db.expire_all()
    assert len(db.scalars(select(JournalAccesIdentite.id_acces)).all()) == count


# ------------------------------------------------------------- aucune donnée interdite (API3)

FORBIDDEN_KEYS = {
    "pseudonyme",
    "mot_de_passe_hache",
    "cle_correlation",
    "nom_hote",
    "contenu_original",
    "jti_hache",
    "refresh_token",
}


def _keys(node):
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield from _keys(value)
    elif isinstance(node, list):
        for value in node:
            yield from _keys(value)


def test_no_response_contains_a_forbidden_field_or_value(client, headers, data):
    paths = [
        p.replace("/tickets/1", f"/tickets/{data['tickets']['a1']}").replace(
            "/clients/1", f"/clients/{data['company']['A']}"
        )
        for p in ALL_ROUTES
        if not p.startswith("/demandeurs")
    ]
    for tag in STAFF + ("client_a",):
        for path in paths:
            response = client.get(f"{PREFIX}{path}", headers=headers[tag])
            assert response.status_code == 200, (tag, path)
            assert not set(_keys(response.json())) & FORBIDDEN_KEYS, (tag, path)
            assert data["pseudonym"] not in response.text
            assert "cle-interne-secrete" not in response.text
            for value in CLEAR_IDENTITY.values():
                assert value not in response.text, (tag, path)
    # Les identités n'apparaissent que dans la route dédiée, jamais dans le compte lui-même
    me = client.get(f"{PREFIX}/auth/me", headers=headers["manager"])
    assert "mot_de_passe" not in me.text


def test_logs_never_contain_ticket_text_or_identities(client, headers, data, caplog):
    with caplog.at_level(logging.DEBUG):
        for path in (f"/tickets/{data['tickets']['a1']}", "/tickets", "/clients"):
            get(client, headers, "tech", path)
        get(client, headers, "manager", f"/demandeurs/{data['requester']}/identite")
        get(client, headers, "client_b", f"/tickets/{data['tickets']['a1']}")
    text = caplog.text
    for secret in ("Objet masqué", "Message masqué", "NOTE INTERNE", *CLEAR_IDENTITY.values()):
        assert secret not in text


def test_openapi_documents_every_data_route(client):
    spec = client.get("/openapi.json").json()
    data_operations = [
        (method, path, operation)
        for path, methods in spec["paths"].items()
        # les routes d'administration ont leurs propres tests (tests/test_api_admin.py)
        if not path.startswith((f"{PREFIX}/auth", f"{PREFIX}/health", f"{PREFIX}/admin"))
        for method, operation in methods.items()
    ]
    assert len(data_operations) == len(ALL_ROUTES)  # une opération documentée par route prévue
    for method, path, operation in data_operations:
        assert method == "get", path  # lecture seule
        assert operation["summary"] and operation["description"], path
        assert {"401", "403", "422"} <= set(operation["responses"]), path
        assert "Rôles" in operation["description"] or "Rôle" in operation["description"], path
