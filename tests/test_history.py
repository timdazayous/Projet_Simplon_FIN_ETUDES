"""Tests of the big-data history builder (Issue #62): batches, partitions, schema, determinism."""

from __future__ import annotations

from datetime import date

import pyarrow.dataset as ds
import pyarrow.parquet as pq
import pytest

from src.data.fictive import FIRST_NAMES, LAST_NAMES
from src.data.history import (
    SCHEMA,
    HistoryError,
    allocate,
    build_history,
    clients_table,
    month_ranges,
    plan_months,
)

START, END = date(2024, 1, 15), date(2024, 4, 10)  # partial first and last months
TICKETS = 900


@pytest.fixture(scope="module")
def history(tmp_path_factory):
    output = tmp_path_factory.mktemp("history")
    seen: list[str] = []
    report = build_history(
        output, seed=7, tickets=TICKETS, start=START, end=END, on_month=lambda m, i: seen.append(m)
    )
    return output, report, seen


def test_month_ranges_cover_partial_months():
    ranges = month_ranges(START, END)
    assert [r[0] for r in ranges] == ["2024-01", "2024-02", "2024-03", "2024-04"]
    assert ranges[0][1:] == (date(2024, 1, 15), 17)  # 15 to 31 January
    assert ranges[1][2] == 29  # 2024 is a leap year
    assert ranges[-1][2] == 10


def test_allocate_is_exact_and_proportional():
    assert sum(allocate(500_000, [31, 28, 31, 30] * 9)) == 500_000
    assert allocate(10, [1, 1, 1]) == [4, 3, 3]
    plan = plan_months(date(2024, 1, 1), date(2026, 12, 31), 500_000, 0.01)
    assert len(plan) == 36
    assert sum(n for *_, n in plan) == 500_000
    assert plan[-1][3] > plan[0][3]  # growth


def test_invalid_period_and_options(tmp_path):
    with pytest.raises(HistoryError):
        month_ranges(date(2024, 5, 1), date(2024, 4, 1))
    with pytest.raises(HistoryError):
        build_history(tmp_path, tickets=0)
    with pytest.raises(HistoryError):
        build_history(tmp_path, tickets=10, compression="lzma")


def test_partitions_and_counters(history):
    output, report, seen = history
    folders = sorted(p.name for p in (output / "tickets").iterdir())
    assert folders == [f"month=2024-0{i}" for i in range(1, 5)]
    assert seen == ["2024-01", "2024-02", "2024-03", "2024-04"]  # one batch per month
    assert report.tickets_written == TICKETS
    assert report.duplicate_ids == 0
    assert sum(m["rows"] for m in report.months.values()) == TICKETS
    assert (output / "history_report.json").is_file()
    for month, info in report.months.items():
        file = output / "tickets" / f"month={month}" / "part-0.parquet"
        assert pq.read_metadata(file).num_rows == info["rows"]
        assert file.stat().st_size == info["bytes"]


def test_schema_ids_and_dates(history):
    output, _, _ = history
    table = ds.dataset(output / "tickets", partitioning="hive").to_table()
    assert table.num_rows == TICKETS
    assert table.schema.remove(table.schema.get_field_index("month")).equals(SCHEMA)
    rows = table.to_pylist()
    ids = [r["id"] for r in rows]
    assert len(set(ids)) == TICKETS  # no duplicate identifier
    assert all(i.startswith("GEN-H-") and not i.startswith("GEN-T") for i in ids)
    for row in rows:
        assert row["created_at"].strftime("%Y-%m") == row["month"]
        assert START <= row["created_at"].date() <= END
        if row["resolved_at"] is None:
            assert row["status"] == "open"
        else:
            assert row["resolved_at"] >= row["created_at"]
            assert row["status"] == "resolved"


def test_no_clear_fictitious_name(history):
    output, _, _ = history
    columns = ["subject", "body"]
    table = ds.dataset(output / "tickets", partitioning="hive").to_table(columns=columns)
    text = " ".join(table.column("subject").to_pylist() + table.column("body").to_pylist())
    assert "[NAME]" in text
    assert "@" not in text
    for name in (*FIRST_NAMES, *LAST_NAMES):
        assert name not in text, name


def test_same_seed_gives_same_rows(history, tmp_path):
    _, report, _ = history
    again = build_history(tmp_path, seed=7, tickets=TICKETS, start=START, end=END)
    assert {m: i["sha256"] for m, i in again.months.items()} == {
        m: i["sha256"] for m, i in report.months.items()
    }
    other = build_history(tmp_path, seed=8, tickets=TICKETS, start=START, end=END, overwrite=True)
    assert other.months["2024-02"]["sha256"] != report.months["2024-02"]["sha256"]


def test_existing_history_is_not_overwritten_by_mistake(history):
    output, _, _ = history
    with pytest.raises(HistoryError, match="--overwrite"):
        build_history(output, seed=7, tickets=10, start=START, end=END)


def test_clients_reference_table():
    table = clients_table(7, 60)
    assert table.num_rows == 60
    assert table.column("client_id")[0].as_py() == "C001"
    assert set(table.column("contract").to_pylist()) <= {"essential", "standard", "premium"}
    assert clients_table(7, 60).equals(table)
