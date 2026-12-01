"""Tests de l'import des données agrégées (Issue #82) : chiffrement, correspondances, base.

Les tests de base ont besoin d'un serveur PostgreSQL jetable (variables TEST_POSTGRES_*, voir
tests/conftest.py) et sont sautés sans lui. Aucune vraie donnée : tout est fabriqué ici, les
textes sont des phrases d'essai.
"""

from __future__ import annotations

import importlib.util
import json
import secrets
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import psycopg2
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from src.data.aggregate import PRODUCT_SCHEMA, TICKET_SCHEMA
from src.data.pseudonymize import Pseudonymizer
from src.db.connection import connect
from src.db.crypto import (
    Cipher,
    DecryptionError,
    EncryptionKeyError,
    key_from_env,
    parse_key,
)
from src.db.importer import (
    ImportInputError,
    Lookups,
    client_profiles,
    fetch_identity,
    map_status,
    map_ticket,
    pick_requester_index,
    run_import,
    windows_version_slugs,
)

ROOT = Path(__file__).resolve().parent.parent
HEX_KEY = "ab" * 32


def _utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


# ---------------------------------------------------------------------------------- chiffrement


def test_encrypt_then_decrypt_gives_the_text_back():
    cipher = Cipher(parse_key(HEX_KEY))
    blob = cipher.encrypt("Camille Vaudrelle", "nom:person-1")
    assert b"Camille" not in blob
    assert cipher.decrypt(blob, "nom:person-1") == "Camille Vaudrelle"


def test_same_text_gives_different_blobs_thanks_to_the_random_nonce():
    cipher = Cipher(parse_key(HEX_KEY))
    assert cipher.encrypt("x", "c") != cipher.encrypt("x", "c")


def test_wrong_key_wrong_context_or_tampering_fail():
    cipher = Cipher(parse_key(HEX_KEY))
    blob = cipher.encrypt("secret fictif", "courriel:person-1")
    with pytest.raises(DecryptionError):
        Cipher(parse_key("cd" * 32)).decrypt(blob, "courriel:person-1")
    with pytest.raises(DecryptionError):
        cipher.decrypt(blob, "courriel:person-2")  # recopié dans une autre ligne
    tampered = blob[:-1] + bytes([blob[-1] ^ 1])
    with pytest.raises(DecryptionError):
        cipher.decrypt(tampered, "courriel:person-1")
    with pytest.raises(DecryptionError):
        cipher.decrypt(b"trop court", "courriel:person-1")


def test_decrypt_accepts_the_memoryview_returned_by_psycopg2():
    cipher = Cipher(parse_key(HEX_KEY))
    assert cipher.decrypt(memoryview(cipher.encrypt("é", "c")), "c") == "é"


@pytest.mark.parametrize("value", [None, "", "zz" * 32, "ab" * 16, "ab" * 40])
def test_invalid_keys_are_refused_without_echoing_them(value):
    with pytest.raises(EncryptionKeyError) as error:
        parse_key(value)
    assert value is None or value == "" or value not in str(error.value)


def test_key_comes_from_the_environment_and_repr_hides_it():
    assert key_from_env({"DB_ENCRYPTION_KEY": HEX_KEY}) == bytes.fromhex(HEX_KEY)
    assert HEX_KEY not in repr(Cipher(bytes.fromhex(HEX_KEY)))
    with pytest.raises(EncryptionKeyError):
        key_from_env({})


# ---------------------------------------------------------------------------------- correspondances


def test_status_mapping_by_source():
    counters = Counter()
    assert [map_status("glpi", str(n), counters) for n in range(1, 7)] == [
        "nouveau",
        "en_cours",
        "en_cours",
        "en_attente",
        "resolu",
        "clos",
    ]
    assert map_status("bigdata", "open", counters) == "en_cours"
    assert map_status("bigdata", "resolved", counters) == "clos"
    assert map_status("generator", None, counters) == "nouveau"
    assert not counters
    assert map_status("glpi", "99", counters) == "nouveau"
    assert counters["statut_inconnu"] == 1


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("Windows 11, version 24H2", [("windows", "11-24h2")]),
        ("Windows Server 2022", [("windows-server", "2022")]),
        (
            "Windows 10, version 1809 et Windows Server 2019",
            [("windows", "10-1809"), ("windows-server", "2019")],
        ),
        ("", []),
    ],
)
def test_windows_version_labels(label, expected):
    assert windows_version_slugs(label) == expected


def test_requester_choice_is_deterministic_and_within_range():
    picks = {pick_requester_index(f"GEN-H-{n}", 6) for n in range(200)}
    assert picks <= set(range(6)) and len(picks) > 1
    assert pick_requester_index("GLPI-1", 6) == pick_requester_index("GLPI-1", 6)


def test_client_profiles_match_the_generator_clients():
    profiles = client_profiles()
    assert [p.client_id for p in profiles] == [f"C{n:03d}" for n in range(1, 61)]
    assert len({p.company.name for p in profiles}) == 60
    assert {p.contract for p in profiles} <= {"essential", "standard", "premium"}
    assert all(len(p.company.users) == 6 for p in profiles)
    assert all(p.company.users[0].email.endswith(".test") for p in profiles)
    assert client_profiles() == profiles  # reproductible


def lookups() -> Lookups:
    found = Lookups(
        categories={"printing"},
        types={"incident"},
        priorities={"P1", "P3"},
        teams={"service_desk"},
    )
    found.client_ids = {"C001": 1}
    found.client_contract = {1: "premium"}
    found.sla_hours = {("premium", "P1"): 1, ("premium", "P3"): 24}
    found.requesters = {1: [10, 11, 12]}
    return found


def aggregated_row(**fields) -> dict:
    base = {
        "id": "GEN-H-1",
        "source": "bigdata",
        "kind": "ticket",
        "created_at": _utc(2026, 5, 1, 10, 0),
        "channel": "support_email",
        "subject": "Sujet d'essai",
        "body": "Corps d'essai",
        "category": "printing",
        "type": "incident",
        "priority": "P1",
        "team": "service_desk",
        "products": [],
        "client_ref": "C001",
        "status": "resolved",
        "resolved_at": _utc(2026, 5, 1, 12, 0),
    }
    return {**base, **fields}


def test_map_ticket_status_dates_and_due_date():
    counters = Counter()
    ticket = map_ticket(aggregated_row(), lookups(), counters)
    assert (ticket.status, ticket.nature) == ("clos", "ticket")
    assert ticket.resolved == ticket.closed == _utc(2026, 5, 1, 12, 0)
    assert ticket.due == _utc(2026, 5, 1, 11, 0)  # ouverture + 1 h (P1, contrat premium)
    assert ticket.id_requester in (10, 11, 12)
    assert not counters


def test_map_ticket_open_ticket_has_no_resolution_and_alert_has_no_requester():
    open_ticket = map_ticket(aggregated_row(status="open", resolved_at=None), lookups(), Counter())
    assert (open_ticket.status, open_ticket.resolved, open_ticket.closed) == (
        "en_cours",
        None,
        None,
    )
    alert = map_ticket(aggregated_row(kind="alert", status=None), lookups(), Counter())
    assert (alert.nature, alert.id_requester, alert.status) == ("alerte", None, "nouveau")


def test_map_ticket_unknown_codes_become_null_and_are_counted():
    counters = Counter()
    ticket = map_ticket(
        aggregated_row(category="inconnue", priority=None, channel="fax"), lookups(), counters
    )
    assert (ticket.category, ticket.priority, ticket.due, ticket.channel) == (None,) * 4
    assert counters == Counter(categorie_inconnu_vide=1, canal_inconnu_vide=1)


def test_map_ticket_discards_rows_without_date_or_known_client():
    counters = Counter()
    assert map_ticket(aggregated_row(created_at=None), lookups(), counters) is None
    assert map_ticket(aggregated_row(client_ref="C999"), lookups(), counters) is None
    assert map_ticket(aggregated_row(client_ref=None), lookups(), counters) is None
    assert counters == Counter(ecarte_sans_date=1, ecarte_client_inconnu=2)


def test_map_ticket_resolution_before_opening_is_ignored():
    counters = Counter()
    ticket = map_ticket(aggregated_row(resolved_at=_utc(2026, 4, 1)), lookups(), counters)
    assert ticket.resolved is None and ticket.status == "clos"
    assert counters["resolution_avant_ouverture_ignoree"] == 1


# ---------------------------------------------------------------------------------- base


def _write_aggregated(directory: Path, glpi_client_name: str) -> None:
    """Petit agrégat fictif : 6 tickets (dont un jeu public et un client inconnu) et 1 alerte."""

    def row(identifier: str, source: str, **fields) -> dict:
        base = {
            "id": identifier,
            "source": source,
            "origin_id": identifier,
            "kind": "ticket",
            "created_at": _utc(2026, 5, 1, 10, 0),
            "channel": "support_email",
            "subject": f"Sujet {identifier}",
            "body": f"Texte d'essai {identifier}",
            "category": "printing",
            "type": "incident",
            "priority": "P3",
            "team": "service_desk",
            "products": [],
            "product_eol": [],
            "security_advisories": [],
            "known_issues": [],
            "client_ref": "C001",
            "status": None,
            "resolved_at": None,
        }
        return {**base, **fields}

    rows = [
        row(
            "GEN-H-1",
            "bigdata",
            status="resolved",
            resolved_at=_utc(2026, 5, 2, 10, 0),
            products=[
                {"product": "windows-server", "version": "2022"},
                {"product": "windows-server", "version": "2022"},  # doublon : une seule ligne
                {"product": "inconnu", "version": None},  # produit absent du référentiel
            ],
        ),
        row("GEN-H-2", "bigdata", status="open", client_ref="C002"),
        row("GEN-T-1", "generator", client_ref="C003", priority="P1"),
        row("GEN-A-1", "generator", kind="alert", channel="monitoring_email", client_ref="C003"),
        row("GLPI-1", "glpi", client_ref=glpi_client_name, status="1", channel=None),
        row("PUB-1", "public", created_at=None, channel=None, client_ref=None),
        row("GEN-H-3", "bigdata", client_ref="C999"),
    ]
    pq.write_table(pa.Table.from_pylist(rows, schema=TICKET_SCHEMA), directory / "tickets.parquet")

    def product(record_type: str, **fields) -> dict:
        base = dict.fromkeys(PRODUCT_SCHEMA.names)
        return {**base, "record_type": record_type, "source": "test", **fields}

    products = [
        product(
            "eol",
            product="windows-server",
            version="2022",
            label="2022",
            date="2021-08-18",
            end_of_support="2031-10-14",
        ),
        product(
            "eol",
            product="windows",
            version="11-24h2",
            label="11 24H2",
            date="2024-10-01",
            end_of_support="2027-10-12",
        ),
        product(
            "eol",
            product="windows",
            version="11-24h2-e",  # édition de la même version : liée aussi
            label="11 24H2 (E)",
            date="2024-10-01",
            end_of_support="2027-10-12",
        ),
        product(
            "advisory",
            product="windows",
            reference="CERTFR-2026-AVI-0001",
            title="Avis d'essai",
            date="2026-01-02",
            url="https://example.test/avis",
        ),
        product(
            "advisory",
            product="windows-server",
            reference="CERTFR-2026-AVI-0001",  # même avis, autre produit : une seule ligne
            title="Avis d'essai",
            date="2026-01-02",
            url="https://example.test/avis",
        ),
        product(
            "known_issue",
            product="windows",
            version="Windows 11, version 24H2",
            reference="windows-11-24h2:1",
            title="Problème d'essai",
            date="2026-01-03",
            status="open",
            url="https://example.test/pb",
        ),
        product(
            "known_issue",
            product="windows",
            version="Version qui n'existe pas",
            reference="inconnu:2",
            title="Autre problème",
            date="2026-01-03",
            status="open",
            url="https://example.test/pb2",
        ),
    ]
    pq.write_table(
        pa.Table.from_pylist(products, schema=PRODUCT_SCHEMA), directory / "products.parquet"
    )


@pytest.fixture
def aggregated(tmp_path) -> Path:
    directory = tmp_path / "aggregated"
    directory.mkdir()
    _write_aggregated(directory, client_profiles()[3].company.name)  # entité GLPI du client C004
    return directory


def _open(database, role):
    return connect(database["target"], role, database["passwords"][role])


# Du plus dépendant au moins dépendant : les clés étrangères sont en RESTRICT
CLEAN_ORDER = (
    "ticket_produit",
    "evenement_original",
    "evenement",
    "ticket",
    "identite_demandeur",
    "demandeur",
    "client",
    "probleme_version",
    "probleme_connu",
    "avis_securite",
    "version_produit",
    "produit",
)


@pytest.fixture
def app(database, reference_data):
    """Connexion triage_app ; les tables importées sont vidées avant chaque test."""
    conn = _open(database, "triage_app")
    with conn.cursor() as cursor:
        for table in CLEAN_ORDER:
            cursor.execute(f"DELETE FROM {table}")
    conn.commit()
    yield conn
    conn.close()


@pytest.fixture
def keys():
    return Pseudonymizer(secrets.token_hex(32)), Cipher(secrets.token_bytes(32))


def count(conn, table: str) -> int:
    with conn.cursor() as cursor:
        cursor.execute(f"SELECT count(*) FROM {table}")
        return cursor.fetchone()[0]


def test_import_small_dataset(app, keys, aggregated):
    pseudonymizer, cipher = keys
    report = run_import(app, pseudonymizer, cipher, input_dir=aggregated)
    c = report.counters
    # 5 tickets importés sur 7 lignes : le jeu public et le client inconnu sont écartés
    assert (c["ticket"], c["evenement"], c["ecarte_client_inconnu"]) == (5, 5, 1)
    assert (c["client"], c["demandeur"], c["identite_chiffree"]) == (60, 360, 360)
    assert (c["produit"], c["version_produit"], c["avis_securite"]) == (2, 3, 1)
    assert (c["probleme_connu"], c["probleme_version"], c["probleme_version_non_relie"]) == (
        2,
        2,
        1,
    )
    assert c["ticket_produit"] == 1  # doublon et produit inconnu écartés
    assert count(app, "ticket") == 5 and count(app, "evenement") == 5
    assert count(app, "evenement_original") == 0  # aucun texte original : tout est masqué
    assert report.duration_seconds > 0

    with app.cursor() as cur:
        cur.execute(
            "SELECT reference_origine, nature, statut, date_resolution, date_cloture, echeance, "
            "id_demandeur IS NOT NULL FROM ticket ORDER BY reference_origine"
        )
        tickets = {r[0]: r[1:] for r in cur.fetchall()}
    assert set(tickets) == {"GEN-A-1", "GEN-H-1", "GEN-H-2", "GEN-T-1", "GLPI-1"}
    assert "PUB-1" not in tickets  # jeux publics : pas importés
    resolved = _utc(2026, 5, 2, 10, 0)
    assert tickets["GEN-H-1"][:4] == ("ticket", "clos", resolved, resolved)
    assert tickets["GEN-H-2"][1:4] == ("en_cours", None, None)
    assert tickets["GLPI-1"][1] == "nouveau"
    assert tickets["GEN-A-1"][0] == "alerte" and tickets["GEN-A-1"][5] is False
    assert tickets["GEN-H-1"][4] is not None  # P3 : échéance posée par le SLA

    with app.cursor() as cur:
        cur.execute(
            "SELECT e.nature FROM evenement e JOIN ticket t USING (id_ticket) "
            "WHERE t.reference_origine = 'GEN-A-1'"
        )
        assert cur.fetchone() == ("alerte",)
        cur.execute("SELECT count(*) FROM probleme_version")
        assert cur.fetchone()[0] == 2


def test_replay_adds_nothing(app, keys, aggregated):
    pseudonymizer, cipher = keys
    run_import(app, pseudonymizer, cipher, input_dir=aggregated)
    before = {t: count(app, t) for t in CLEAN_ORDER}
    again = run_import(app, pseudonymizer, cipher, input_dir=aggregated)
    assert {t: count(app, t) for t in CLEAN_ORDER} == before
    assert again.counters["ticket"] == 0 and again.counters["deja_presents"] == 5
    assert again.counters["client"] == 0 and again.counters["demandeur"] == 0


def test_dry_run_changes_nothing_but_reports_the_same_counters(app, keys, aggregated):
    pseudonymizer, cipher = keys
    dry = run_import(app, pseudonymizer, cipher, input_dir=aggregated, dry_run=True)
    assert all(count(app, table) == 0 for table in CLEAN_ORDER)
    real = run_import(app, pseudonymizer, cipher, input_dir=aggregated)
    assert dry.counters == real.counters and dry.dry_run


def test_limit_imports_only_the_first_tickets(app, keys, aggregated):
    pseudonymizer, cipher = keys
    report = run_import(app, pseudonymizer, cipher, input_dir=aggregated, limit=2)
    assert report.counters["ticket"] == 2 and count(app, "ticket") == 2


def test_identities_are_encrypted_and_readable_only_with_the_key(app, keys, aggregated):
    pseudonymizer, cipher = keys
    run_import(app, pseudonymizer, cipher, input_dir=aggregated)
    first = client_profiles()[0].company.users[0]
    pseudonym = pseudonymizer.pseudonym(first.email)
    with app.cursor() as cur:
        cur.execute(
            "SELECT d.pseudonyme, i.nom, i.prenom, i.courriel, i.telephone FROM demandeur d "
            "JOIN identite_demandeur i USING (id_demandeur) WHERE d.pseudonyme = %s",
            (pseudonym,),
        )
        _, last_name, first_name, email, phone = cur.fetchone()
    # En base : des octets, sans le moindre fragment en clair
    for blob, clear in ((last_name, first.last_name), (email, first.email), (phone, first.phone)):
        assert clear.encode() not in bytes(blob)
    # L'application, avec la clé, retrouve l'identité fictive
    assert cipher.decrypt(email, f"courriel:{pseudonym}") == first.email
    with app.cursor() as cur:
        assert fetch_identity(cur, cipher, pseudonym) == {
            "nom": first.last_name,
            "prenom": first.first_name,
            "courriel": first.email,
            "telephone": first.phone,
        }
        assert fetch_identity(cur, cipher, "personne-inconnue") is None
    assert first.email.endswith(".test")  # identité fictive reconnaissable
    # Une autre clé échoue
    with pytest.raises(DecryptionError):
        Cipher(secrets.token_bytes(32)).decrypt(email, f"courriel:{pseudonym}")
    # Le pseudonyme est un HMAC : ni le courriel ni le nom n'apparaissent en clair
    assert first.email.split("@")[0] not in pseudonym


def test_read_only_role_cannot_read_identities_but_reads_tickets(app, database, keys, aggregated):
    pseudonymizer, cipher = keys
    run_import(app, pseudonymizer, cipher, input_dir=aggregated)
    readonly = _open(database, "triage_readonly")
    try:
        with readonly.cursor() as cur:
            cur.execute("SELECT count(*) FROM ticket")
            assert cur.fetchone()[0] == 5
            with pytest.raises(psycopg2.errors.InsufficientPrivilege):
                cur.execute("SELECT * FROM identite_demandeur")
    finally:
        readonly.close()


def test_a_failing_batch_leaves_nothing_behind(app, keys, aggregated, monkeypatch):
    from src.db import importer

    def boom(*args, **kwargs):
        raise psycopg2.DataError("panne simulée")

    monkeypatch.setattr(importer, "copy_rows", boom)
    with pytest.raises(psycopg2.DataError):
        run_import(app, *keys, input_dir=aggregated)
    assert count(app, "ticket") == 0
    monkeypatch.undo()
    run_import(app, *keys, input_dir=aggregated)  # relancé : tout passe
    assert count(app, "ticket") == 5


def test_missing_or_outdated_input_is_reported(app, keys, tmp_path, aggregated):
    with pytest.raises(ImportInputError):
        run_import(app, *keys, input_dir=tmp_path / "absent")
    # Un agrégat d'avant l'Issue #82 n'a pas les colonnes client_ref, status, resolved_at
    old = pq.read_table(aggregated / "tickets.parquet").drop_columns(
        ["client_ref", "status", "resolved_at"]
    )
    pq.write_table(old, aggregated / "tickets.parquet")
    with pytest.raises(ImportInputError, match="client_ref"):
        run_import(app, *keys, input_dir=aggregated)


def test_report_and_output_contain_only_counters(app, keys, aggregated):
    report = run_import(app, *keys, input_dir=aggregated)
    text = json.dumps(report.as_dict(), ensure_ascii=False)
    assert "Texte d'essai" not in text and "Sujet" not in text and ".test" not in text


# ---------------------------------------------------------------------------------- script


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "import_aggregated", ROOT / "scripts" / "import_aggregated.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_script_refuses_missing_keys_and_bad_limit(tmp_path, monkeypatch, capsys):
    script = _load_script()
    env_file = tmp_path / "env"
    env_file.write_text(f"PSEUDONYMIZATION_KEY={'a' * 40}\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["import_aggregated.py", "--env-file", str(env_file)])
    assert script.main() == 2  # DB_ENCRYPTION_KEY absente
    assert "DB_ENCRYPTION_KEY" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["import_aggregated.py", "--limit", "0"])
    assert script.main() == 2
    monkeypatch.setattr(
        sys, "argv", ["import_aggregated.py", "--env-file", str(tmp_path / "absent")]
    )
    assert script.main() == 2  # clé de pseudonymisation absente
