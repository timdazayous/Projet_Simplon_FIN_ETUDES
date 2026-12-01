"""Les classes ORM décrivent bien les tables créées par ``sql/schema/`` (Issue #86).

Le schéma n'est jamais généré par SQLAlchemy (pas de ``create_all``) : ce test est le garde-fou
qui évite qu'une classe et sa table dérivent l'une de l'autre. Sauté sans serveur PostgreSQL.
"""

from __future__ import annotations

from sqlalchemy import inspect

from src.api.models import Base


def test_orm_classes_match_the_database(api_engine):
    inspector = inspect(api_engine)
    assert Base.metadata.tables, "aucune classe décrite"
    for table in Base.metadata.sorted_tables:
        real = {c["name"]: c for c in inspector.get_columns(table.name)}
        assert set(table.columns.keys()) == set(real), f"colonnes différentes : {table.name}"
        for column in table.columns:
            actual = real[column.name]
            where = f"{table.name}.{column.name}"
            # Même type PostgreSQL des deux côtés (BIGINT, TEXT, TIMESTAMP WITH TIME ZONE...)
            dialect = api_engine.dialect
            declared_type = column.type.compile(dialect=dialect)
            assert declared_type == actual["type"].compile(dialect=dialect), f"type : {where}"
            # Une colonne de clé primaire est toujours NOT NULL ; sinon on compare la déclaration
            assert column.nullable == actual["nullable"], f"nullabilité : {where}"
        primary = set(inspector.get_pk_constraint(table.name)["constrained_columns"])
        assert primary == {c.name for c in table.primary_key.columns}, f"clé : {table.name}"


def test_orm_foreign_keys_exist_in_the_database(api_engine):
    inspector = inspect(api_engine)
    for table in Base.metadata.sorted_tables:
        real = {
            (tuple(fk["constrained_columns"]), fk["referred_table"])
            for fk in inspector.get_foreign_keys(table.name)
        }
        for fk in table.foreign_key_constraints:
            declared = (tuple(c.name for c in fk.columns), fk.referred_table.name)
            assert declared in real, f"clé étrangère absente de la base : {table.name}"
