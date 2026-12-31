"""Tests de la base PostgreSQL (Issue #76) : schéma, contraintes, droits, taxonomie, purge.

Ces tests ont besoin d'un serveur PostgreSQL, ils sont **sautés** sans lui. Variables lues :
TEST_POSTGRES_HOST, TEST_POSTGRES_PORT, TEST_POSTGRES_USER, TEST_POSTGRES_PASSWORD (compte
administrateur d'un serveur de TEST : en CI le conteneur de service, en local le conteneur de
infra/postgres/). Les tests créent leur propre base temporaire (``triage_test_...``) et la
suppriment ; ils reposent sur les rôles ``triage_*`` du serveur et **changent leurs mots de
passe** : ne jamais les pointer vers le serveur qui porte les vraies données.
"""

from __future__ import annotations

import importlib.util
import os
import secrets
import sys
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from psycopg2 import errors

from src.db.connection import Target, connect
from src.db.purge import purge
from src.db.schema import EXPECTED_TABLES, count_tables, initialize
from src.db.taxonomy_loader import (
    InvalidContractsError,
    describe_rule,
    load_contracts,
    load_reference_data,
)

ROOT = Path(__file__).resolve().parent.parent
ENV_PREFIX = "TEST_POSTGRES_"


def _open(database, role):
    return connect(database["target"], role, database["passwords"][role])


@pytest.fixture
def app(database, reference_data):
    """Connexion triage_app dont tout ce qui est écrit est annulé en fin de test."""
    conn = _open(database, "triage_app")
    yield conn
    conn.rollback()
    conn.close()


@pytest.fixture
def cur(app):
    with app.cursor() as cursor:
        yield cursor


def expect_error(conn, error_type, statement, params=()):
    """Vérifie qu'une instruction est refusée, sans abîmer la transaction du test."""
    with conn.cursor() as cursor:
        cursor.execute("SAVEPOINT avant_erreur")
        with pytest.raises(error_type):
            cursor.execute(statement, params)
        cursor.execute("ROLLBACK TO SAVEPOINT avant_erreur")


def insert(cursor, table, **values):
    """INSERT ... RETURNING de la première colonne de clé, pour construire des jeux d'essai."""
    columns = ", ".join(values)
    marks = ", ".join(["%s"] * len(values))
    cursor.execute(
        f"INSERT INTO {table} ({columns}) VALUES ({marks}) RETURNING 1", tuple(values.values())
    )


def new_id(cursor, table, id_column, **values):
    columns = ", ".join(values)
    marks = ", ".join(["%s"] * len(values))
    cursor.execute(
        f"INSERT INTO {table} ({columns}) VALUES ({marks}) RETURNING {id_column}",
        tuple(values.values()),
    )
    return cursor.fetchone()[0]


def make_client(cursor, tag="a"):
    return new_id(
        cursor,
        "client",
        "id_client",
        raison_sociale=f"Client {tag}",
        date_souscription="2025-01-01",
        code_contrat="standard",
    )


def make_requester(cursor, client_id, tag="a", with_identity=True):
    requester_id = new_id(
        cursor,
        "demandeur",
        "id_demandeur",
        pseudonyme=f"pseudo-{tag}-{secrets.token_hex(4)}",
        id_client=client_id,
    )
    if with_identity:
        insert(
            cursor,
            "identite_demandeur",
            id_demandeur=requester_id,
            nom=b"nom-chiffre",
            prenom=b"prenom-chiffre",
            courriel=b"courriel-chiffre",
            telephone=b"tel-chiffre",
        )
    return requester_id


def make_ticket(cursor, client_id, requester_id=None, status="nouveau", opened=None, closed=None):
    opened = opened or datetime.now(UTC)
    return new_id(
        cursor,
        "ticket",
        "id_ticket",
        nature="ticket",
        canal="support_email",
        objet="Objet de test",
        statut=status,
        date_ouverture=opened,
        date_cloture=closed,
        id_client=client_id,
        id_demandeur=requester_id,
    )


def make_event(cursor, ticket_id, original=True):
    event_id = new_id(
        cursor,
        "evenement",
        "id_evenement",
        nature="message_client",
        date=datetime.now(UTC),
        contenu="Contenu masqué",
        id_ticket=ticket_id,
    )
    if original:
        insert(cursor, "evenement_original", id_evenement=event_id, contenu=b"original-chiffre")
    return event_id


def make_prediction(cursor, ticket_id):
    version_id = new_id(
        cursor,
        "version_modele",
        "id_version",
        numero=f"v-{secrets.token_hex(4)}",
        algorithme="tfidf-logreg",
        date_entrainement=datetime.now(UTC),
    )
    return new_id(
        cursor,
        "prediction",
        "id_prediction",
        date=datetime.now(UTC),
        mode="automatique",
        id_ticket=ticket_id,
        id_version=version_id,
        code_categorie="network",
        confiance_categorie=0.9,
        code_type="incident",
        confiance_type=0.9,
        code_priorite="P3",
        confiance_priorite=0.8,
    )


def make_user(cursor, tag, active=True, deactivated=None):
    return new_id(
        cursor,
        "utilisateur",
        "id_utilisateur",
        courriel_pro=f"{tag}@msp.example",
        nom_affiche=f"Nom {tag}",
        mot_de_passe_hache="$argon2id$exemple",
        role="technicien",
        actif=active,
        date_desactivation=deactivated,
    )


# ---------------------------------------------------------------------------------- schéma


def test_schema_has_35_tables(database, app):
    # 31 du modèle initial, plus migration_jouee, jeton_rafraichissement, journal_acces_identite
    # et journal_administration
    assert EXPECTED_TABLES == 35
    assert count_tables(app) == 35


def test_every_foreign_key_has_an_index(cur):
    cur.execute("SELECT conrelid, conkey, conname FROM pg_constraint WHERE contype = 'f'")
    foreign_keys = cur.fetchall()
    assert len(foreign_keys) > 40
    cur.execute("SELECT indrelid, indkey::int2[] FROM pg_index")
    indexes = cur.fetchall()
    for table_oid, columns, name in foreign_keys:
        wanted = set(columns)
        covered = any(
            indrelid == table_oid and set(indkey[: len(columns)]) == wanted
            for indrelid, indkey in indexes
        )
        assert covered, f"clé étrangère sans index : {name}"


def test_required_indexes_exist(cur):
    cur.execute("SELECT indexdef FROM pg_indexes WHERE schemaname = 'public'")
    definitions = " ".join(row[0] for row in cur.fetchall())
    assert "ON public.ticket USING btree (statut, date_ouverture)" in definitions
    assert "(cle_correlation) WHERE (cle_correlation IS NOT NULL)" in definitions
    # Migration 005 : tri de la liste des tickets (global et par entreprise)
    assert "ON public.ticket USING btree (date_ouverture DESC, id_ticket DESC)" in definitions
    assert (
        "ON public.ticket USING btree (id_client, date_ouverture DESC, id_ticket DESC)"
        in definitions
    )
    assert "idx_ticket_client " not in definitions  # remplacé par l'index composite


def test_init_is_replayable(database):
    """Rejouer l'initialisation ne recrée pas le schéma et ne casse rien."""
    admin = connect(
        Target(database["target"].host, database["target"].port, database["target"].dbname),
        database["admin_user"],
        database["admin_pw"],
    )
    try:
        report = initialize(admin, database["passwords"])
    finally:
        admin.close()
    assert not report.schema_created
    assert report.migrations_applied == []
    assert report.tables == 35


# ---------------------------------------------------------------------------------- contraintes


def test_decision_partition_xt(cur, app):
    client = make_client(cur)
    ticket = make_ticket(cur, client)
    prediction = make_prediction(cur, ticket)
    event = make_event(cur, ticket)
    proposition = new_id(
        cur,
        "proposition_priorite",
        "id_proposition",
        date=datetime.now(UTC),
        fournisseur="groq",
        id_evenement=event,
        code_priorite="P2",
    )
    user = make_user(cur, "xt")
    now = datetime.now(UTC)
    base = "INSERT INTO decision (date, action, id_utilisateur, id_prediction, id_proposition)"
    expect_error(
        app, errors.CheckViolation, f"{base} VALUES (%s, 'accepte', %s, NULL, NULL)", (now, user)
    )
    expect_error(
        app,
        errors.CheckViolation,
        f"{base} VALUES (%s, 'accepte', %s, %s, %s)",
        (now, user, prediction, proposition),
    )
    # Exactement une des deux : accepté
    cur.execute(f"{base} VALUES (%s, 'accepte', %s, %s, NULL)", (now, user, prediction))
    cur.execute(f"{base} VALUES (%s, 'refuse', %s, NULL, %s)", (now, user, proposition))


def test_proposition_unique_per_event(cur, app):
    ticket = make_ticket(cur, make_client(cur))
    event = make_event(cur, ticket)
    statement = (
        "INSERT INTO proposition_priorite (date, fournisseur, id_evenement, code_priorite) "
        "VALUES (now(), 'ollama', %s, 'P2')"
    )
    cur.execute(statement, (event,))
    expect_error(app, errors.UniqueViolation, statement, (event,))


def test_ticket_produit_nulls_not_distinct(cur, app):
    ticket = make_ticket(cur, make_client(cur))
    cur.execute("INSERT INTO produit (code, libelle) VALUES ('windows', 'Windows')")
    statement = (
        "INSERT INTO ticket_produit (id_ticket, code_produit, version_citee) "
        "VALUES (%s, 'windows', %s)"
    )
    cur.execute(statement, (ticket, None))
    # Deux citations sans version : doublon (NULL traité comme une valeur)
    expect_error(app, errors.UniqueViolation, statement, (ticket, None))
    # Deux versions différentes du même produit : autorisé
    cur.execute(statement, (ticket, "10"))
    cur.execute(statement, (ticket, "11"))


def test_restrict_when_deleting_a_client_with_tickets(cur, app):
    client = make_client(cur)
    make_ticket(cur, client)
    expect_error(
        app, errors.RestrictViolation, "DELETE FROM client WHERE id_client = %s", (client,)
    )


def test_cascade_identity_with_requester(cur):
    client = make_client(cur)
    requester = make_requester(cur, client)
    cur.execute("DELETE FROM demandeur WHERE id_demandeur = %s", (requester,))
    cur.execute("SELECT count(*) FROM identite_demandeur WHERE id_demandeur = %s", (requester,))
    assert cur.fetchone()[0] == 0


def test_cascade_original_content_with_event(cur):
    ticket = make_ticket(cur, make_client(cur))
    event = make_event(cur, ticket)
    cur.execute("DELETE FROM evenement WHERE id_evenement = %s", (event,))
    cur.execute("SELECT count(*) FROM evenement_original WHERE id_evenement = %s", (event,))
    assert cur.fetchone()[0] == 0


def test_no_cascade_other_than_the_two_personal_tables(cur):
    cur.execute(
        "SELECT conrelid::regclass::text FROM pg_constraint "
        "WHERE contype = 'f' AND confdeltype = 'c'"
    )
    assert sorted(row[0] for row in cur.fetchall()) == ["evenement_original", "identite_demandeur"]


@pytest.mark.parametrize(
    ("statement", "params"),
    [
        ("INSERT INTO regle_routage (ordre, code_equipe) VALUES (1, 'service_desk')", ()),
        ("INSERT INTO priorite (code, libelle, rang) VALUES ('P9', 'Autre', 1)", ()),
        ("INSERT INTO version_produit (version, code_produit) VALUES ('1', 'windows')", ()),
    ],
)
def test_unique_constraints_on_referentials(cur, app, statement, params):
    cur.execute("INSERT INTO produit (code, libelle) VALUES ('windows', 'Windows')")
    cur.execute("INSERT INTO version_produit (version, code_produit) VALUES ('1', 'windows')")
    expect_error(app, errors.UniqueViolation, statement, params)


def test_unique_pseudonym_and_work_email(cur, app):
    client = make_client(cur)
    cur.execute("INSERT INTO demandeur (pseudonyme, id_client) VALUES ('p1', %s)", (client,))
    expect_error(
        app,
        errors.UniqueViolation,
        "INSERT INTO demandeur (pseudonyme, id_client) VALUES ('p1', %s)",
        (client,),
    )
    make_user(cur, "doublon")
    expect_error(
        app,
        errors.UniqueViolation,
        "INSERT INTO utilisateur (courriel_pro, nom_affiche, mot_de_passe_hache, role) "
        "VALUES ('doublon@msp.example', 'x', 'x', 'technicien')",
    )


def test_fixed_lists_are_checked(cur, app):
    client = make_client(cur)
    expect_error(
        app,
        errors.CheckViolation,
        "INSERT INTO ticket (nature, objet, statut, date_ouverture, id_client) "
        "VALUES ('ticket', 'x', 'inconnu', now(), %s)",
        (client,),
    )
    expect_error(
        app,
        errors.CheckViolation,
        "INSERT INTO utilisateur (courriel_pro, nom_affiche, mot_de_passe_hache, role) "
        "VALUES ('r@msp.example', 'x', 'x', 'pirate')",
    )


# ---------------------------------------------------------------------------------- droits


def test_readonly_cannot_read_personal_tables(database, cur):
    client = make_client(cur)
    requester = make_requester(cur, client)
    ticket = make_ticket(cur, client, requester)
    make_event(cur, ticket)
    # triage_app lit les deux tables personnelles
    cur.execute("SELECT count(*) FROM identite_demandeur")
    assert cur.fetchone()[0] >= 1
    cur.connection.commit()  # visible pour la deuxième connexion ; nettoyé en fin de test
    try:
        readonly = _open(database, "triage_readonly")
        readonly.autocommit = True
        try:
            with readonly.cursor() as ro:
                ro.execute("SELECT count(*) FROM ticket")  # lecture normale autorisée
                for table in ("identite_demandeur", "evenement_original"):
                    with pytest.raises(errors.InsufficientPrivilege):
                        ro.execute(f"SELECT * FROM {table}")
                with pytest.raises(errors.InsufficientPrivilege):
                    ro.execute("SELECT mot_de_passe_hache FROM utilisateur")
                ro.execute("SELECT id_utilisateur, courriel_pro FROM utilisateur")
                with pytest.raises(errors.InsufficientPrivilege):
                    ro.execute("DELETE FROM ticket")
        finally:
            readonly.close()
    finally:
        cur.execute("DELETE FROM evenement_original")
        cur.execute("DELETE FROM evenement")
        cur.execute("DELETE FROM ticket")
        cur.execute("DELETE FROM identite_demandeur")
        cur.execute("DELETE FROM demandeur")
        cur.execute("DELETE FROM client")
        cur.connection.commit()


def test_readonly_reads_every_other_table(database):
    readonly = _open(database, "triage_readonly")
    readonly.autocommit = True
    try:
        with readonly.cursor() as cursor:
            cursor.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
            )
            tables = {row[0] for row in cursor.fetchall()}
    finally:
        readonly.close()
    # information_schema ne montre que les tables accessibles : les deux tables personnelles
    # manquent
    assert "identite_demandeur" not in tables
    assert "evenement_original" not in tables
    assert "jeton_rafraichissement" not in tables
    assert len(tables) == 32


# ---------------------------------------------------------------------------------- taxonomie


def _snapshot(cursor):
    state = {}
    for table in (
        "categorie",
        "type_ticket",
        "priorite",
        "equipe",
        "niveau_contrat",
        "sla",
        "regle_routage",
        "regle_categorie",
        "regle_type",
        "regle_priorite",
    ):
        cursor.execute(f"SELECT * FROM {table} ORDER BY 1, 2")
        state[table] = cursor.fetchall()
    return state


def test_taxonomy_is_loaded_as_in_the_yaml(cur, reference_data):
    taxonomy, contracts = reference_data
    snapshot = _snapshot(cur)
    assert len(snapshot["categorie"]) == len(taxonomy.categories) == 12
    assert len(snapshot["type_ticket"]) == 3
    assert {row[0]: row[2] for row in snapshot["priorite"]} == {"P1": 1, "P2": 2, "P3": 3, "P4": 4}
    assert len(snapshot["equipe"]) == 6
    assert len(snapshot["regle_routage"]) == len(taxonomy.routing)
    assert len(snapshot["sla"]) == len(contracts) * 4
    # La règle par défaut (dernière) n'a aucune condition
    cur.execute(
        "SELECT count(*) FROM regle_routage r WHERE ordre = %s AND NOT EXISTS ("
        "SELECT 1 FROM regle_categorie WHERE id_regle = r.id_regle) AND NOT EXISTS ("
        "SELECT 1 FROM regle_type WHERE id_regle = r.id_regle) AND NOT EXISTS ("
        "SELECT 1 FROM regle_priorite WHERE id_regle = r.id_regle)",
        (len(taxonomy.routing),),
    )
    assert cur.fetchone()[0] == 1


def test_taxonomy_load_is_idempotent(app, cur, reference_data):
    taxonomy, contracts = reference_data
    before = _snapshot(cur)
    changes = load_reference_data(app, taxonomy, contracts)
    assert sum(changes.values()) == 0
    assert _snapshot(cur) == before


def test_taxonomy_reload_follows_the_yaml(app, cur, reference_data):
    """Une règle retirée du YAML disparaît de la base ; le même chargement la remet ensuite."""
    taxonomy, contracts = reference_data
    shorter = replace(taxonomy, routing=taxonomy.routing[:-2])
    changes = load_reference_data(app, shorter, contracts)
    assert changes["regle_routage"] == 2
    cur.execute("SELECT count(*) FROM regle_routage")
    assert cur.fetchone()[0] == len(taxonomy.routing) - 2
    load_reference_data(app, taxonomy, contracts)
    cur.execute("SELECT count(*) FROM regle_routage")
    assert cur.fetchone()[0] == len(taxonomy.routing)


def test_describe_rule_is_in_french():
    assert describe_rule({"team": "service_desk"}) == "règle par défaut -> équipe service_desk"
    assert "catégorie dans (security)" in describe_rule(
        {"category": ["security"], "team": "security"}
    )


def test_contracts_file_is_validated(tmp_path):
    bad = tmp_path / "contracts.yaml"
    bad.write_text(
        "contracts:\n  x: {label: X, coverage: Y, sla_hours: {P1: 1}}\n", encoding="utf-8"
    )
    with pytest.raises(InvalidContractsError):
        load_contracts(bad, ("P1", "P2"))


def test_load_taxonomy_script_reports_missing_yaml(tmp_path, capsys):
    script = _load_script("load_taxonomy")
    sys.argv = ["load_taxonomy.py", "--taxonomy", str(tmp_path / "absent.yaml")]
    assert script.main() == 2
    assert "YAML" in capsys.readouterr().out


# ---------------------------------------------------------------------------------- purge

PURGE_NOW = datetime(2026, 12, 1, tzinfo=UTC)


def _years_ago(years):
    return PURGE_NOW - timedelta(days=365 * years + 5)


def _seed_purge(cursor):
    """Quatre demandeurs, deux événements, trois utilisateurs. Retourne les identifiants utiles."""
    client = make_client(cursor)
    old = make_requester(cursor, client, "old")
    recent = make_requester(cursor, client, "recent")
    mixed = make_requester(cursor, client, "mixed")
    nobody = make_requester(cursor, client, "nobody")
    old_ticket = make_ticket(
        cursor, client, old, "clos", opened=_years_ago(4), closed=_years_ago(3.5)
    )
    make_ticket(cursor, client, recent, "clos", opened=_years_ago(1), closed=_years_ago(1))
    make_ticket(cursor, client, mixed, "clos", opened=_years_ago(5), closed=_years_ago(4))
    make_ticket(cursor, client, mixed, "en_cours", opened=_years_ago(4))  # encore ouvert
    recent_ticket = make_ticket(
        cursor, client, recent, "clos", opened=_years_ago(1), closed=_years_ago(1)
    )
    old_event = make_event(cursor, old_ticket)
    recent_event = make_event(cursor, recent_ticket)
    gone = make_user(cursor, "parti", active=False, deactivated=PURGE_NOW - timedelta(days=400))
    fresh = make_user(cursor, "recent", active=False, deactivated=PURGE_NOW - timedelta(days=100))
    active = make_user(cursor, "actif")
    return {
        "old": old,
        "recent": recent,
        "mixed": mixed,
        "nobody": nobody,
        "old_event": old_event,
        "recent_event": recent_event,
        "gone": gone,
        "fresh": fresh,
        "active": active,
    }


def _identity_owners(cursor):
    cursor.execute("SELECT id_demandeur FROM identite_demandeur")
    return {row[0] for row in cursor.fetchall()}


def test_purge_touches_only_the_right_rows(app, cur):
    ids = _seed_purge(cur)
    counts = purge(app, now=PURGE_NOW)
    assert counts == Counter(
        identites_supprimees=1, contenus_originaux_supprimes=1, comptes_anonymises=1
    )
    # Identité : seule celle du demandeur dont tous les tickets sont clos depuis plus de 3 ans
    remaining = _identity_owners(cur)
    assert ids["old"] not in remaining
    assert {ids["recent"], ids["mixed"], ids["nobody"]} <= remaining
    # Le demandeur et son pseudonyme restent
    cur.execute("SELECT count(*) FROM demandeur WHERE id_demandeur = %s", (ids["old"],))
    assert cur.fetchone()[0] == 1
    # Contenu original
    cur.execute("SELECT id_evenement FROM evenement_original")
    assert {row[0] for row in cur.fetchall()} == {ids["recent_event"]}
    # Comptes : seul le compte désactivé depuis plus d'un an est anonymisé, lien conservé
    cur.execute(
        "SELECT id_utilisateur, nom_affiche, courriel_pro, mot_de_passe_hache FROM utilisateur"
    )
    users = {row[0]: row[1:] for row in cur.fetchall()}
    label = f"Utilisateur supprimé n° {ids['gone']}"
    assert users[ids["gone"]] == (label, label, "")
    assert users[ids["fresh"]][0] == "Nom recent"
    assert users[ids["active"]][2] != ""
    # Rejouer ne change plus rien
    assert sum(purge(app, now=PURGE_NOW).values()) == 0


def test_purge_dry_run_changes_nothing(app, cur):
    _seed_purge(cur)
    identities = _identity_owners(cur)
    cur.execute("SELECT count(*) FROM evenement_original")
    originals = cur.fetchone()[0]
    counts = purge(app, now=PURGE_NOW, dry_run=True)
    assert counts == Counter(
        identites_supprimees=1, contenus_originaux_supprimes=1, comptes_anonymises=1
    )
    assert _identity_owners(cur) == identities
    cur.execute("SELECT count(*) FROM evenement_original")
    assert cur.fetchone()[0] == originals
    cur.execute("SELECT count(*) FROM utilisateur WHERE mot_de_passe_hache = ''")
    assert cur.fetchone()[0] == 0


def _load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _KeepOpen:
    """Connexion de test prêtée au script : il ne peut ni la fermer ni valider ce qu'elle a fait."""

    def __init__(self, conn):
        self._conn = conn

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def close(self):
        pass

    def commit(self):
        pass

    def rollback(self):
        pass


def test_purge_script_report_contains_only_counters(app, cur, monkeypatch, capsys):
    _seed_purge(cur)
    script = _load_script("purge_personal_data")
    monkeypatch.setattr(script, "connect_as", lambda role, env: _KeepOpen(app))
    monkeypatch.setattr(
        sys, "argv", ["purge_personal_data.py", "--dry-run", "--env-file", os.devnull]
    )
    assert script.main() == 0
    output = capsys.readouterr().out
    assert "simulation" in output
    lines = [line for line in output.splitlines() if " : " in line and not line.startswith("Mode")]
    assert len(lines) == 7
    for line in lines:
        name, value = line.split(" : ")
        assert name.isidentifier()
        assert value.isdigit()
    # Aucun contenu ni identité (jeu d'essai : « Nom parti », « Client a », « pseudo-... »...)
    for forbidden in ("Nom ", "Client ", "pseudo-", "msp.example", "chiffre", "Objet"):
        assert forbidden not in output


def _resolve(cursor, ticket_id, resolved):
    cursor.execute(
        "UPDATE ticket SET date_resolution = %s WHERE id_ticket = %s", (resolved, ticket_id)
    )


def _seed_resolved_never_closed(cursor):
    """Quatre demandeurs dont le seul ticket est « résolu » sans jamais être passé à « clos »."""
    client = make_client(cursor, "resolu")
    cases = {
        "forgotten": _years_ago(4),  # résolu depuis plus de 3 ans et 30 jours : purgé
        "in_grace": _years_ago(3),  # 3 ans et 5 jours : le délai de grâce de 30 jours court encore
        "recent": PURGE_NOW - timedelta(days=10),
        "no_date": None,  # « résolu » sans date de résolution : dans le doute, protégé
    }
    ids = {}
    for tag, resolved in cases.items():
        requester = make_requester(cursor, client, tag)
        ticket = make_ticket(cursor, client, requester, "resolu", opened=_years_ago(5))
        if resolved:
            _resolve(cursor, ticket, resolved)
        ids[tag] = requester
        ids[f"{tag}_event"] = make_event(cursor, ticket)
    return ids


def test_purge_treats_old_resolved_tickets_as_closed(app, cur):
    ids = _seed_resolved_never_closed(cur)
    counts = purge(app, now=PURGE_NOW)
    assert counts["identites_supprimees"] == 1
    assert counts["contenus_originaux_supprimes"] == 1
    assert ids["forgotten"] not in _identity_owners(cur)
    assert {ids["in_grace"], ids["recent"], ids["no_date"]} <= _identity_owners(cur)
    cur.execute("SELECT id_evenement FROM evenement_original")
    assert ids["forgotten_event"] not in {row[0] for row in cur.fetchall()}
    # Le ticket lui-même n'est pas modifié : toujours « résolu »
    cur.execute("SELECT count(*) FROM ticket WHERE statut = 'resolu'")
    assert cur.fetchone()[0] == 4


def test_purge_removes_identity_of_requesters_without_any_ticket(app, cur):
    client = make_client(cur, "sans-ticket")
    old = make_requester(cur, client, "vieux")
    recent = make_requester(cur, client, "recent")
    with_ticket = make_requester(cur, client, "avec-ticket")
    make_ticket(cur, client, with_ticket, "en_cours", opened=_years_ago(1))
    for requester, created in (
        (old, _years_ago(4)),
        (recent, _years_ago(1)),
        (with_ticket, _years_ago(4)),
    ):
        cur.execute(
            "UPDATE demandeur SET date_creation = %s WHERE id_demandeur = %s", (created, requester)
        )
    counts = purge(app, now=PURGE_NOW, dry_run=True)
    assert counts["identites_sans_ticket_supprimees"] == 1
    assert {old, recent, with_ticket} <= _identity_owners(cur)  # --dry-run : rien n'est modifié
    counts = purge(app, now=PURGE_NOW)
    assert counts["identites_sans_ticket_supprimees"] == 1
    assert counts["identites_supprimees"] == 0
    remaining = _identity_owners(cur)
    assert old not in remaining
    assert {recent, with_ticket} <= remaining
    # Le demandeur et son pseudonyme restent
    cur.execute("SELECT count(*) FROM demandeur WHERE id_demandeur = %s", (old,))
    assert cur.fetchone()[0] == 1


def test_new_requester_gets_a_creation_date(cur):
    requester = make_requester(cur, make_client(cur, "date"), "date")
    cur.execute("SELECT date_creation FROM demandeur WHERE id_demandeur = %s", (requester,))
    created = cur.fetchone()[0]
    assert abs((datetime.now(UTC) - created).total_seconds()) < 60


def test_purge_removes_old_refresh_tokens_and_access_log(app, cur):
    """Jetons expirés depuis plus de 30 jours et accès de plus d'un an (Issue #86)."""
    ids = _seed_purge(cur)
    client = make_client(cur, "journal")
    requester = make_requester(cur, client, "journal")
    old, recent = PURGE_NOW - timedelta(days=400), PURGE_NOW - timedelta(days=10)

    def add_token(tag, expires):
        cur.execute(
            "INSERT INTO jeton_rafraichissement "
            "(jti_hache, id_famille, date_emission, date_expiration, id_utilisateur) "
            "VALUES (%s, gen_random_uuid(), %s, %s, %s)",
            (tag, expires - timedelta(days=7), expires, ids["active"]),
        )

    add_token("vieux", PURGE_NOW - timedelta(days=45))
    add_token("recent", PURGE_NOW - timedelta(days=5))
    add_token("valide", PURGE_NOW + timedelta(days=5))
    for when in (old, recent):
        cur.execute(
            "INSERT INTO journal_acces_identite (date, id_utilisateur, id_demandeur) "
            "VALUES (%s, %s, %s)",
            (when, ids["active"], requester),
        )
        cur.execute(
            "INSERT INTO journal_administration (date, action, champs, id_auteur, id_compte) "
            "VALUES (%s, 'modification', ARRAY['role'], %s, %s)",
            (when, ids["active"], ids["gone"]),
        )
    counts = purge(app, now=PURGE_NOW)
    assert counts["actions_administration_supprimees"] == 1
    assert counts["jetons_supprimes"] == 1
    assert counts["acces_identite_supprimes"] == 1
    cur.execute("SELECT jti_hache FROM jeton_rafraichissement ORDER BY jti_hache")
    assert [row[0] for row in cur.fetchall()] == ["recent", "valide"]
    cur.execute("SELECT count(*) FROM journal_acces_identite")
    assert cur.fetchone()[0] == 1


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO categorie (code, libelle) VALUES ('x', 'y')",
        "UPDATE categorie SET libelle = 'y'",
        "DELETE FROM categorie",
        "CREATE TABLE pirate (id INTEGER)",
        "DROP TABLE categorie",
        "TRUNCATE ticket",
    ],
)
def test_readonly_cannot_write_or_change_the_schema(database, statement):
    """Accès direct à la base (docs/api/acces-base.md) : le rôle de lecture ne modifie rien."""
    readonly = _open(database, "triage_readonly")
    readonly.autocommit = True
    try:
        with readonly.cursor() as cursor, pytest.raises(errors.InsufficientPrivilege):
            cursor.execute(statement)
    finally:
        readonly.close()
