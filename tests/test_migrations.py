"""Tests des migrations (Issues #84 et #86) : base neuve, base existante, contraintes.

Sautés sans serveur PostgreSQL de test (voir tests/conftest.py).
"""

from __future__ import annotations

import pytest
from psycopg2 import errors

from src.db.connection import connect
from src.db.schema import EXPECTED_TABLES, count_tables, initialize, migration_files

BEFORE_003 = "003_unique_reference_origine.sql"
BEFORE_006 = "006_date_creation_demandeur.sql"
BEFORE_007 = "007_journal_administration.sql"


def _admin(db):
    return connect(db["target"], db["admin_user"], db["admin_pw"])


def _applied(conn):
    with conn.cursor() as cursor:
        cursor.execute("SELECT nom FROM migration_jouee ORDER BY nom")
        return [row[0] for row in cursor.fetchall()]


def _new_company(cursor):
    cursor.execute(
        "INSERT INTO niveau_contrat (code, libelle, plage_couverture) "
        "VALUES ('standard', 'Standard', '8h-18h') ON CONFLICT DO NOTHING"
    )
    cursor.execute(
        "INSERT INTO client (raison_sociale, date_souscription, code_contrat) "
        "VALUES ('Client test', '2025-01-01', 'standard') RETURNING id_client"
    )
    return cursor.fetchone()[0]


def _new_ticket(cursor, client_id, reference):
    cursor.execute(
        "INSERT INTO ticket (reference_origine, nature, objet, date_ouverture, id_client) "
        "VALUES (%s, 'ticket', 'objet masqué', now(), %s)",
        (reference, client_id),
    )


def test_migrations_on_a_new_database(scratch_database):
    conn = _admin(scratch_database)
    try:
        report = initialize(conn, scratch_database["passwords"])
        assert report.schema_created
        assert report.migrations_applied == migration_files()
        assert report.tables == EXPECTED_TABLES
        assert _applied(conn) == migration_files()
        # Rejouer : rien n'est rejoué
        again = initialize(conn, scratch_database["passwords"])
        assert again.migrations_applied == []
        assert again.migrations_skipped == migration_files()
        assert count_tables(conn) == EXPECTED_TABLES
    finally:
        conn.close()


def test_migrations_on_an_existing_populated_database(scratch_database):
    """Base du poste : créée avec 001 et 002, déjà remplie, sans table de suivi."""
    conn = _admin(scratch_database)
    try:
        initialize(conn, scratch_database["passwords"], stop_before=BEFORE_003)
        with conn.cursor() as cursor:
            # Imite une base d'avant le suivi des migrations
            cursor.execute("DROP TABLE migration_jouee")
            client_id = _new_company(cursor)
            _new_ticket(cursor, client_id, "glpi-1")
            _new_ticket(cursor, client_id, None)  # ticket saisi dans l'application
            _new_ticket(cursor, client_id, None)
        conn.commit()

        report = initialize(conn, scratch_database["passwords"])
        # 001 est inscrite sans être rejouée (les tables existent déjà) ; 003 et 004 sont jouées
        assert "001_init.sql" in report.migrations_skipped
        assert report.migrations_applied == [
            name for name in migration_files() if name != "001_init.sql"
        ]
        assert not report.schema_created
        with conn.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM ticket")
            assert cursor.fetchone()[0] == 3  # les données sont intactes
        assert _applied(conn) == migration_files()
    finally:
        conn.close()


def test_migration_003_refuses_existing_duplicates(scratch_database):
    conn = _admin(scratch_database)
    try:
        initialize(conn, scratch_database["passwords"], stop_before=BEFORE_003)
        with conn.cursor() as cursor:
            client_id = _new_company(cursor)
            _new_ticket(cursor, client_id, "doublon")
            _new_ticket(cursor, client_id, "doublon")
        conn.commit()
        with pytest.raises(errors.RaiseException) as raised:
            initialize(conn, scratch_database["passwords"])
        conn.rollback()
        # Le message donne un nombre, jamais une référence
        assert "doublon" not in str(raised.value)
        # La migration refusée n'est pas inscrite : elle sera rejouée après correction
        assert BEFORE_003 not in _applied(conn)
    finally:
        conn.close()


def test_duplicate_reference_is_refused_by_the_database(database):
    conn = _admin(database)
    try:
        with conn.cursor() as cursor:
            client_id = _new_company(cursor)
            _new_ticket(cursor, client_id, "ref-unique")
            cursor.execute("SAVEPOINT s")
            with pytest.raises(errors.UniqueViolation):
                _new_ticket(cursor, client_id, "ref-unique")
            cursor.execute("ROLLBACK TO SAVEPOINT s")
            # Plusieurs références vides restent permises
            _new_ticket(cursor, client_id, None)
            _new_ticket(cursor, client_id, None)
    finally:
        conn.rollback()
        conn.close()


@pytest.mark.parametrize(
    ("role", "with_client", "team", "ok"),
    [
        ("client", True, None, True),
        ("client", False, None, False),  # un client sans entreprise
        ("technicien", True, None, False),  # une entreprise pour un technicien
        ("technicien", False, "service_desk", True),
        ("responsable", False, "service_desk", False),  # l'équipe est réservée aux techniciens
        ("responsable", False, None, True),
        ("administrateur", False, None, True),
        ("client", True, "service_desk", False),
        ("pirate", False, None, False),
    ],
)
def test_user_role_constraints(database, role, with_client, team, ok):
    conn = _admin(database)
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO equipe (code, libelle) VALUES ('service_desk', 'SD') "
                "ON CONFLICT DO NOTHING"
            )
            client_id = _new_company(cursor) if with_client else None
            statement = (
                "INSERT INTO utilisateur "
                "(courriel_pro, nom_affiche, mot_de_passe_hache, role, id_client, code_equipe) "
                "VALUES ('x@demo.example', 'X', 'h', %s, %s, %s)"
            )
            if ok:
                cursor.execute(statement, (role, client_id, team))
            else:
                with pytest.raises(errors.CheckViolation):
                    cursor.execute(statement, (role, client_id, team))
    finally:
        conn.rollback()
        conn.close()


def test_refresh_tokens_are_hidden_from_readonly(database):
    password = database["passwords"]["triage_readonly"]
    readonly = connect(database["target"], "triage_readonly", password)
    readonly.autocommit = True
    try:
        with readonly.cursor() as cursor:
            with pytest.raises(errors.InsufficientPrivilege):
                cursor.execute("SELECT * FROM jeton_rafraichissement")
            cursor.execute("SELECT count(*) FROM journal_acces_identite")  # lecture permise
            cursor.execute("SELECT id_client FROM utilisateur")  # colonne ajoutée, visible
            with pytest.raises(errors.InsufficientPrivilege):
                cursor.execute("SELECT mot_de_passe_hache FROM utilisateur")
    finally:
        readonly.close()


def test_log_does_not_claim_a_skipped_migration_was_played(scratch_database, caplog):
    """Base créée avant le suivi : 001 est « inscrite sans être rejouée », jamais « jouée »."""
    conn = _admin(scratch_database)
    try:
        initialize(conn, scratch_database["passwords"], stop_before=BEFORE_003)
        with conn.cursor() as cursor:
            cursor.execute("DROP TABLE migration_jouee")
        conn.commit()
        with caplog.at_level("INFO", logger="src.db.schema"):
            initialize(conn, scratch_database["passwords"])
        messages = [record.getMessage() for record in caplog.records]
        assert any("001_init.sql inscrite sans être rejouée" in m for m in messages)
        assert not any("001_init.sql jouée" in m for m in messages)
        assert any("003_unique_reference_origine.sql jouée" in m for m in messages)
    finally:
        conn.close()


def test_migration_006_backfills_requester_creation_date(scratch_database):
    """Base remplie : date du premier ticket du demandeur, sinon date de la migration."""
    conn = _admin(scratch_database)
    try:
        initialize(conn, scratch_database["passwords"], stop_before=BEFORE_006)
        with conn.cursor() as cursor:
            client_id = _new_company(cursor)
            ids = {}
            for tag in ("avec_tickets", "sans_ticket"):
                cursor.execute(
                    "INSERT INTO demandeur (pseudonyme, id_client) VALUES (%s, %s) "
                    "RETURNING id_demandeur",
                    (f"pseudo-{tag}", client_id),
                )
                ids[tag] = cursor.fetchone()[0]
            for opened in ("2023-05-01", "2021-02-03"):
                cursor.execute(
                    "INSERT INTO ticket (nature, objet, date_ouverture, id_client, id_demandeur) "
                    "VALUES ('ticket', 'objet', %s, %s, %s)",
                    (opened, client_id, ids["avec_tickets"]),
                )
        conn.commit()
        report = initialize(conn, scratch_database["passwords"])
        assert report.migrations_applied == [BEFORE_006, BEFORE_007]
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT id_demandeur, date_creation, date_creation > now() - interval '1 hour' "
                "FROM demandeur"
            )
            rows = {row[0]: row[1:] for row in cursor.fetchall()}
            assert rows[ids["avec_tickets"]][0].date().isoformat() == "2021-02-03"
            assert rows[ids["sans_ticket"]][1]  # repris à la date de la migration
            cursor.execute(
                "SELECT is_nullable, column_default FROM information_schema.columns "
                "WHERE table_name = 'demandeur' AND column_name = 'date_creation'"
            )
            nullable, default = cursor.fetchone()
            assert nullable == "NO"
            assert "now()" in default
    finally:
        conn.close()


def test_migration_007_keeps_existing_accounts_usable(scratch_database):
    """Comptes créés avant la migration : pas de mot de passe à changer, droits du journal."""
    conn = _admin(scratch_database)
    try:
        initialize(conn, scratch_database["passwords"], stop_before=BEFORE_007)
        with conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO utilisateur (courriel_pro, nom_affiche, mot_de_passe_hache, role) "
                "VALUES ('ancien@demo.example', 'Ancien', 'h', 'administrateur') "
                "RETURNING id_utilisateur"
            )
            user_id = cursor.fetchone()[0]
        conn.commit()
        report = initialize(conn, scratch_database["passwords"])
        assert report.migrations_applied == [BEFORE_007]
        with conn.cursor() as cursor:
            cursor.execute("SELECT doit_changer_mot_de_passe FROM utilisateur")
            assert cursor.fetchall() == [(False,)]
            for role, privilege, expected in (
                ("triage_app", "INSERT", True),
                ("triage_app", "DELETE", True),  # la purge
                ("triage_readonly", "SELECT", True),
                ("triage_readonly", "INSERT", False),
                ("triage_readonly", "DELETE", False),
            ):
                cursor.execute(
                    "SELECT has_table_privilege(%s, 'journal_administration', %s)",
                    (role, privilege),
                )
                assert cursor.fetchone()[0] is expected, (role, privilege)
            cursor.execute(
                "SELECT tableowner FROM pg_tables WHERE tablename = 'journal_administration'"
            )
            assert cursor.fetchone()[0] == "triage_owner"
            # Le journal n'accepte que des noms de champs : aucune valeur ne peut s'y glisser
            with pytest.raises(errors.CheckViolation):
                cursor.execute(
                    "INSERT INTO journal_administration (action, champs, id_auteur, id_compte) "
                    "VALUES ('creation', ARRAY['ancien@demo.example'], %s, %s)",
                    (user_id, user_id),
                )
    finally:
        conn.rollback()
        conn.close()
