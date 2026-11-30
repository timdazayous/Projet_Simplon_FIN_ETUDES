"""Spark SQL queries and extraction on a 12-ticket history (Issues #62 and #63).

Every expected value was computed by hand from the table below (see ``ROWS``).

These tests start a real Spark session (Java + pyspark, about 10 s and 1 GB of memory). The
``lint-and-test`` CI job installs neither, so they are skipped there (no pyspark module). They
run in the ``spark-tests`` CI job (Java 21 + pyspark, see ``docs/ci.md``) and in the Spark
container, see ``docs/donnees/bigdata.md``:

    docker compose -f infra/spark/docker-compose.yml run --rm --entrypoint sh extract -c \
      "pip install -q --user pytest && python3 -m pytest -o addopts= tests/test_bigdata_spark.py"
"""

from __future__ import annotations

import json
import shutil
import sys
from datetime import date, datetime, timedelta, timezone

import pytest

pytest.importorskip("pyspark", reason="pyspark absent: see the spark-tests CI job")
if sys.platform == "win32":  # pragma: no cover
    pytest.skip(
        "Windows natif : Spark exige winutils ; utiliser le conteneur", allow_module_level=True
    )
if shutil.which("java") is None:  # pragma: no cover
    pytest.skip("Java absent: Spark cannot start", allow_module_level=True)

from src.bigdata import extraction as bd  # noqa: E402
from src.bigdata.queries import explain_text, run_queries  # noqa: E402

UTC = timezone.utc  # noqa: UP017 (same code as the Python 3.10 container)

# (id, created_at, hours to resolve or None = still open, client, category, type, priority, team)
ROWS = [
    ("T01", "2026-01-05 08:00", 2, "C001", "network", "incident", "P1", "infra"),
    ("T02", "2026-01-06 09:00", 24, "C001", "network", "incident", "P3", "infra"),
    ("T03", "2026-01-10 10:00", 4, "C002", "accounts", "service_request", "P3", "service_desk"),
    ("T04", "2026-01-20 11:00", 6, "C002", "accounts", "incident", "P3", "service_desk"),
    ("T05", "2026-02-02 08:00", 3, "C001", "network", "incident", "P1", "infra"),
    ("T06", "2026-02-03 08:00", None, "C003", "network", "incident", "P2", "infra"),
    ("T07", "2026-02-15 12:00", 8, "C003", "accounts", "service_request", "P4", "service_desk"),
    ("T08", "2026-02-16 12:00", 10, "C003", "accounts", "service_request", "P4", "service_desk"),
    ("T09", "2026-02-17 12:00", 12, "C003", "accounts", "service_request", "P4", "service_desk"),
    ("T10", "2026-03-01 00:00", 5, "C002", "network", "incident", "P1", "infra"),
    ("T11", "2026-03-02 00:00", 7, "C001", "accounts", "incident", "P3", "service_desk"),
    ("T12", "2026-03-03 00:00", 9, "C001", "accounts", "incident", "P2", "service_desk"),
]
CLIENTS = [("C001", "premium", 10), ("C002", "standard", 20), ("C003", "standard", 10)]


@pytest.fixture(scope="module")
def history(tmp_path_factory):
    from pyspark.sql import types as T

    root = tmp_path_factory.mktemp("bigdata")
    spark = bd.create_session("tests", driver_memory="1g")
    records = []
    for ident, created, hours, client, category, kind, priority, team in ROWS:
        start = datetime.fromisoformat(created).replace(tzinfo=UTC)
        end = None if hours is None else start + timedelta(hours=hours)
        records.append(
            (ident, start, end, client, "support_email", category, kind, priority, team,
             "open" if hours is None else "resolved", False, "sujet", "texte",
             created[:7])
        )  # fmt: skip
    schema = T.StructType(
        [
            T.StructField(name, kind, True)
            for name, kind in [
                ("id", T.StringType()),
                ("created_at", T.TimestampType()),
                ("resolved_at", T.TimestampType()),
                ("client_id", T.StringType()),
                ("channel", T.StringType()),
                ("category", T.StringType()),
                ("type", T.StringType()),
                ("priority", T.StringType()),
                ("team", T.StringType()),
                ("status", T.StringType()),
                ("priority_escalation", T.BooleanType()),
                ("subject", T.StringType()),
                ("body", T.StringType()),
                ("month", T.StringType()),
            ]
        ]
    )
    tickets = root / "tickets"
    spark.createDataFrame(records, schema).write.partitionBy("month").parquet(tickets.as_posix())
    clients = root / "clients" / "clients.parquet"
    spark.createDataFrame(CLIENTS, "client_id string, contract string, seats int").write.parquet(
        clients.as_posix()
    )
    (root / "history_report.json").write_text('{"tickets_written": 12}', encoding="utf-8")
    # The clients table is read as a file in production: keep the same path shape here.
    bd.register_views(spark, root)
    spark.read.parquet(clients.as_posix()).createOrReplaceTempView("clients")
    yield spark, root
    spark.stop()


def rows(spark, name, params=None):
    return [
        r.asDict()
        for r in bd.run_sql(spark, name, params or bd.period_parameters(None, None)).collect()
    ]


def tuples(result, *columns):
    return [tuple(r[c] for c in columns) for r in result]


def test_monthly_volume_by_category_and_type(history):
    spark, _ = history
    result = rows(spark, "monthly_volume")
    assert tuples(result, "month", "category", "type", "tickets") == [
        ("2026-01", "accounts", "incident", 1),
        ("2026-01", "accounts", "service_request", 1),
        ("2026-01", "network", "incident", 2),
        ("2026-02", "accounts", "service_request", 3),
        ("2026-02", "network", "incident", 2),
        ("2026-03", "accounts", "incident", 2),
        ("2026-03", "network", "incident", 1),
    ]  # fmt: skip


def test_top_clients_with_priority_breakdown(history):
    spark, _ = history
    result = rows(spark, "top_clients")
    assert [(r["client_id"], r["tickets"], r["p1"], r["p2"], r["p3"], r["p4"]) for r in result] == [
        ("C001", 5, 2, 1, 2, 0),
        ("C003", 4, 0, 1, 0, 3),
        ("C002", 3, 1, 0, 2, 0),
    ]


def test_top_clients_period_excludes_the_until_day(history):
    spark, _ = history
    params = bd.period_parameters(date(2026, 2, 1), date(2026, 3, 1))  # T10 is on 1 March 00:00
    result = rows(spark, "top_clients", params)
    assert [(r["client_id"], r["tickets"]) for r in result] == [("C003", 4), ("C001", 1)]


def test_median_resolution_ignores_open_tickets(history):
    spark, _ = history
    result = rows(spark, "resolution_median")
    assert tuples(result, "team", "priority", "resolved_tickets", "median_hours") == [
        ("infra", "P1", 3, 3.0),
        ("infra", "P3", 1, 24.0),  # T06 (P2, open) is not counted
        ("service_desk", "P2", 1, 9.0),
        ("service_desk", "P3", 3, 6.0),
        ("service_desk", "P4", 3, 10.0),
    ]  # fmt: skip


def test_join_with_the_clients_table(history):
    spark, _ = history
    result = rows(spark, "load_by_contract")
    assert [(r["contract"], r["clients"], r["tickets"], r["tickets_per_seat"]) for r in result] == [
        ("premium", 1, 5, 0.5),
        ("standard", 2, 7, 0.23),
    ]
    plan = explain_text(bd.run_sql(spark, "load_by_contract", bd.period_parameters(None, None)))
    assert "BroadcastHashJoin" in plan


def test_window_month_over_month_change(history):
    spark, _ = history
    result = rows(spark, "monthly_trend")
    cols = ("category", "month", "tickets", "previous_month", "change_pct")
    assert tuples(result, *cols) == [
        ("accounts", "2026-01", 2, None, None),
        ("accounts", "2026-02", 3, 2, 50.0),
        ("accounts", "2026-03", 2, 3, -33.3),
        ("network", "2026-01", 2, None, None),
        ("network", "2026-02", 2, 2, 0.0),
        ("network", "2026-03", 1, 2, -50.0),
    ]  # fmt: skip


def test_plan_shows_partition_pruning_and_pushed_filters(history):
    spark, _ = history
    plan = explain_text(
        bd.run_sql(spark, "top_clients", bd.period_parameters(date(2026, 2, 1), None))
    )
    assert "PartitionFilters" in plan and "month" in plan
    assert "PushedFilters" in plan and "created_at" in plan
    # Only 3 of the 13 columns are read.
    read_schema = next(line for line in plan.splitlines() if "ReadSchema" in line)
    assert read_schema.count(",") == 2  # created_at, client_id, priority


def test_run_queries_writes_results_and_plans(history, tmp_path):
    spark, _ = history
    summary = run_queries(spark, bd.period_parameters(None, None), tmp_path)
    assert set(summary) == {
        "load_by_contract",
        "monthly_trend",
        "monthly_volume",
        "resolution_median",
        "top_clients",
    }
    saved = json.loads((tmp_path / "queries" / "top_clients.json").read_text(encoding="utf-8"))
    assert saved[0]["client_id"] == "C001"
    assert "Scan parquet" in (tmp_path / "explain" / "top_clients.txt").read_text(encoding="utf-8")


def test_extraction_counters_match_the_generation_report(history, tmp_path):
    spark, root = history
    report = bd.run_extraction(root, tmp_path, session_factory=lambda: spark, stop_session=False)
    assert report.exit_code() == bd.EXIT_OK
    assert (report.partitions_found, report.partitions_in_period) == (3, 3)
    assert (report.rows_read, report.rows_written, report.duplicate_ids) == (12, 12, 0)
    assert report.expected_rows == 12 and report.consistent is True
    written = spark.read.parquet((tmp_path / "tickets").as_posix())
    assert set(written.columns) >= {"id", "source", "origin_id", "language_source", "label_origin"}
    assert written.filter("source != 'bigdata' OR origin_id != id").count() == 0
    saved = json.loads((tmp_path / "extraction_report.json").read_text(encoding="utf-8"))
    assert saved["rows_written"] == 12


def test_extraction_of_a_period(history, tmp_path):
    spark, root = history
    report = bd.run_extraction(
        root,
        tmp_path,
        since=date(2026, 2, 1),
        until=date(2026, 3, 1),
        session_factory=lambda: spark,
        stop_session=False,
    )
    assert report.exit_code() == bd.EXIT_OK
    assert report.partitions_in_period == 1
    assert (report.rows_read, report.rows_written) == (5, 5)  # T05 to T09
    assert report.consistent is None  # nothing to compare with when a period is asked


def test_inconsistent_counters_give_exit_6(history, tmp_path):
    spark, root = history
    (root / "history_report.json").write_text('{"tickets_written": 13}', encoding="utf-8")
    try:
        report = bd.run_extraction(
            root, tmp_path, session_factory=lambda: spark, stop_session=False
        )
    finally:
        (root / "history_report.json").write_text('{"tickets_written": 12}', encoding="utf-8")
    assert report.consistent is False
    assert report.exit_code() == bd.EXIT_MISMATCH
