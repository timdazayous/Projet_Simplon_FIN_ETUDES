"""Chargement de la taxonomie et des contrats en base, dans un seul sens : YAML vers PostgreSQL.

``config/taxonomy.yaml`` reste la référence unique. Les tables de taxonomie et de routage ne se
modifient jamais à la main : ce chargement les remet à l'état du fichier. Il est **idempotent** :
relancé sans changement dans le YAML, il ne modifie aucune ligne (compteurs à zéro).
Tout se passe dans une transaction : une erreur ne laisse rien de moitié chargé.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import yaml

from src.data.taxonomy import Taxonomy

DEFAULT_CONTRACTS_PATH = Path(__file__).resolve().parents[2] / "config" / "contracts.yaml"

# Libellés français des conditions d'une règle, pour la colonne description
_CONDITION_LABELS = {"category": "catégorie", "type": "type", "priority": "priorité"}


class InvalidContractsError(ValueError):
    """Fichier des contrats invalide."""


def load_contracts(path: Path = DEFAULT_CONTRACTS_PATH, priorities=()) -> dict:
    """Lit et valide ``config/contracts.yaml`` (les priorités doivent exister dans la taxonomie)."""
    with open(path, encoding="utf-8") as handle:
        raw = yaml.safe_load(handle)
    contracts = raw.get("contracts") if isinstance(raw, dict) else None
    if not contracts:
        raise InvalidContractsError("clé 'contracts' absente ou vide")
    for code, contract in contracts.items():
        for key in ("label", "coverage", "sla_hours"):
            if key not in contract:
                raise InvalidContractsError(f"contrat {code} : clé '{key}' absente")
        unknown = set(contract["sla_hours"]) - set(priorities)
        missing = set(priorities) - set(contract["sla_hours"])
        if unknown or missing:
            raise InvalidContractsError(f"contrat {code} : priorités inconnues ou manquantes")
        if any(not isinstance(h, int) or h <= 0 for h in contract["sla_hours"].values()):
            raise InvalidContractsError(f"contrat {code} : délais en heures entières positives")
    return contracts


def describe_rule(rule: dict) -> str:
    """Phrase française décrivant une règle de routage (colonne ``description``)."""
    conditions = [
        f"{_CONDITION_LABELS[key]} dans ({', '.join(rule[key])})"
        for key in _CONDITION_LABELS
        if key in rule
    ]
    condition_text = " et ".join(conditions) if conditions else "règle par défaut"
    return f"{condition_text} -> équipe {rule['team']}"


def _upsert(cursor, table: str, key_columns: list[str], value_columns: list[str], rows) -> int:
    """Insère ou met à jour des lignes ; compte seulement les lignes réellement modifiées."""
    columns = key_columns + value_columns
    placeholders = ", ".join(["%s"] * len(columns))
    current = ", ".join(f"{table}.{c}" for c in value_columns)
    proposed = ", ".join(f"EXCLUDED.{c}" for c in value_columns)
    assignments = ", ".join(f"{c} = EXCLUDED.{c}" for c in value_columns)
    statement = (
        f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders}) "
        f"ON CONFLICT ({', '.join(key_columns)}) DO UPDATE SET {assignments} "
        f"WHERE ({current}) IS DISTINCT FROM ({proposed})"
    )
    changed = 0
    for row in rows:
        cursor.execute(statement, row)
        changed += cursor.rowcount
    return changed


def _delete_missing(cursor, table: str, column: str, kept: list[str]) -> int:
    """Supprime les lignes dont le code n'est plus dans le YAML (RESTRICT si encore utilisé)."""
    cursor.execute(f"DELETE FROM {table} WHERE {column} <> ALL(%s)", (kept,))
    return cursor.rowcount


def _sync_links(cursor, table: str, rule_id: int, column: str, wanted: set[str]) -> int:
    """Aligne les conditions d'une règle (table de liaison) sur le YAML ; compte les écarts."""
    cursor.execute(f"SELECT {column} FROM {table} WHERE id_regle = %s", (rule_id,))
    existing = {row[0] for row in cursor.fetchall()}
    for value in existing - wanted:
        cursor.execute(
            f"DELETE FROM {table} WHERE id_regle = %s AND {column} = %s", (rule_id, value)
        )
    for value in wanted - existing:
        cursor.execute(
            f"INSERT INTO {table} (id_regle, {column}) VALUES (%s, %s)", (rule_id, value)
        )
    return len(existing ^ wanted)


def load_reference_data(conn, taxonomy: Taxonomy, contracts: dict) -> Counter:
    """Aligne la base sur le YAML. Retourne le nombre de lignes modifiées par table.

    La transaction est validée par l'appelant (``conn.commit()``) ; en cas d'erreur, il appelle
    ``conn.rollback()``.
    """
    changes: Counter = Counter()
    with conn.cursor() as cursor:
        changes["categorie"] += _upsert(
            cursor, "categorie", ["code"], ["libelle"], list(taxonomy.categories.items())
        )
        changes["type_ticket"] += _upsert(
            cursor, "type_ticket", ["code"], ["libelle"], list(taxonomy.types.items())
        )
        # rang est UNIQUE : on l'écarte d'abord pour qu'un changement d'ordre ne se heurte pas
        # aux anciennes valeurs (le remplacement se fait dans la même transaction)
        rows = [
            (code, label, rank)
            for rank, (code, label) in enumerate(taxonomy.priorities.items(), start=1)
        ]
        cursor.execute(
            "UPDATE priorite SET rang = rang + 1000 WHERE rang < 1000 "
            "AND (code, rang) <> ALL(SELECT unnest(%s::text[]), unnest(%s::int[]))",
            ([r[0] for r in rows], [r[2] for r in rows]),
        )
        changes["priorite"] += _upsert(cursor, "priorite", ["code"], ["libelle", "rang"], rows)
        changes["equipe"] += _upsert(
            cursor, "equipe", ["code"], ["libelle"], list(taxonomy.teams.items())
        )

        contract_rows = [(c, v["label"], v["coverage"]) for c, v in contracts.items()]
        changes["niveau_contrat"] += _upsert(
            cursor, "niveau_contrat", ["code"], ["libelle", "plage_couverture"], contract_rows
        )
        sla_rows = [
            (code, priority, hours)
            for code, contract in contracts.items()
            for priority, hours in contract["sla_hours"].items()
        ]
        changes["sla"] += _upsert(
            cursor,
            "sla",
            ["code_contrat", "code_priorite"],
            ["delai_resolution_h"],
            sla_rows,
        )
        cursor.execute(
            "DELETE FROM sla WHERE (code_contrat, code_priorite) <> ALL("
            "SELECT unnest(%s::text[]), unnest(%s::text[]))",
            ([r[0] for r in sla_rows], [r[1] for r in sla_rows]),
        )
        changes["sla"] += cursor.rowcount

        # Règles de routage : clé naturelle = ordre (UNIQUE), donc des identifiants stables
        link_tables = {
            "category": ("regle_categorie", "code_categorie"),
            "type": ("regle_type", "code_type"),
            "priority": ("regle_priorite", "code_priorite"),
        }
        for order, rule in enumerate(taxonomy.routing, start=1):
            cursor.execute(
                "INSERT INTO regle_routage (ordre, active, description, code_equipe) "
                "VALUES (%s, TRUE, %s, %s) ON CONFLICT (ordre) DO UPDATE SET "
                "active = TRUE, description = EXCLUDED.description, "
                "code_equipe = EXCLUDED.code_equipe "
                "WHERE (regle_routage.active, regle_routage.description, "
                "regle_routage.code_equipe) "
                "IS DISTINCT FROM (TRUE, EXCLUDED.description, EXCLUDED.code_equipe) "
                "RETURNING id_regle",
                (order, describe_rule(rule), rule["team"]),
            )
            created = cursor.fetchone()
            changes["regle_routage"] += 1 if created else 0
            cursor.execute("SELECT id_regle FROM regle_routage WHERE ordre = %s", (order,))
            rule_id = cursor.fetchone()[0]
            for condition, (table, column) in link_tables.items():
                changes[table] += _sync_links(
                    cursor, table, rule_id, column, set(rule.get(condition, ()))
                )
        # Règles en trop (le YAML en compte moins qu'avant) : conditions d'abord, puis règle
        cursor.execute(
            "SELECT id_regle FROM regle_routage WHERE ordre > %s", (len(taxonomy.routing),)
        )
        for (rule_id,) in cursor.fetchall():
            for table, _column in link_tables.values():
                cursor.execute(f"DELETE FROM {table} WHERE id_regle = %s", (rule_id,))
                changes[table] += cursor.rowcount
            cursor.execute("DELETE FROM regle_routage WHERE id_regle = %s", (rule_id,))
            changes["regle_routage"] += 1

        # Codes disparus du YAML : supprimés en dernier, après les règles qui les citaient
        changes["categorie"] += _delete_missing(
            cursor, "categorie", "code", list(taxonomy.categories)
        )
        changes["type_ticket"] += _delete_missing(
            cursor, "type_ticket", "code", list(taxonomy.types)
        )
        changes["priorite"] += _delete_missing(
            cursor, "priorite", "code", list(taxonomy.priorities)
        )
        changes["equipe"] += _delete_missing(cursor, "equipe", "code", list(taxonomy.teams))
        changes["niveau_contrat"] += _delete_missing(
            cursor, "niveau_contrat", "code", list(contracts)
        )
    return changes
