"""Tests of the Spark extraction that need no Spark: errors, counters, parameters (Issue #62)."""

from __future__ import annotations

import json
import re
from datetime import date

import pytest

from src.bigdata import extraction as bd


def _partition(root, month, *, with_data=True):
    folder = root / "tickets" / f"month={month}"
    folder.mkdir(parents=True)
    if with_data:
        (folder / "part-0.parquet").write_bytes(b"PAR1")  # content is never read here


def test_discover_partitions_separates_empty_ones(tmp_path):
    _partition(tmp_path, "2024-01")
    _partition(tmp_path, "2024-02", with_data=False)
    (tmp_path / "tickets" / "not-a-partition").mkdir()
    assert bd.discover_partitions(tmp_path / "tickets") == (["2024-01"], ["2024-02"])


def test_discover_partitions_errors(tmp_path):
    with pytest.raises(bd.NoDataError):
        bd.discover_partitions(tmp_path / "missing")
    _partition(tmp_path, "2024-01", with_data=False)
    with pytest.raises(bd.NoDataError):
        bd.discover_partitions(tmp_path / "tickets")


def test_period_parameters():
    assert bd.period_parameters(None, None) == {
        "first_month": "0000-01",
        "last_month": "9999-12",
        "since": "1970-01-01 00:00:00",
        "until": "9999-12-31 00:00:00",
    }
    params = bd.period_parameters(date(2026, 2, 15), date(2026, 4, 1))
    assert params["first_month"] == "2026-02"
    assert params["last_month"] == "2026-03"  # until is excluded: April 1st is not read
    assert params["since"] == "2026-02-15 00:00:00"
    with pytest.raises(ValueError):
        bd.period_parameters(date(2026, 3, 1), date(2026, 3, 1))


def test_every_query_file_uses_named_parameters_only():
    names = bd.query_names()
    assert {"extract_common_schema", "monthly_volume", "top_clients"} <= set(names)
    for name in names:
        query = bd.load_query(name)
        assert "--" not in query  # comment lines are removed before execution
        assert "%" not in query
        assert {"first_month", "last_month"} <= set(re.findall(r":([a-z_]+)", query))


def test_run_sql_passes_only_the_parameters_the_query_uses():
    class FakeSpark:
        def sql(self, query, args):
            self.args = args
            return "frame"

    fake = FakeSpark()
    params = bd.period_parameters(None, None)
    assert bd.run_sql(fake, "monthly_volume", params) == "frame"
    assert set(fake.args) == {"first_month", "last_month"}
    with pytest.raises(ValueError, match="manquants"):
        bd.run_sql(fake, "top_clients", {"first_month": "2026-01"})


def _report(tmp_path):
    return json.loads((tmp_path / "out" / "extraction_report.json").read_text(encoding="utf-8"))


def test_missing_folder_gives_exit_3_and_a_report(tmp_path):
    report = bd.run_extraction(tmp_path / "none", tmp_path / "out")
    assert report.exit_code() == bd.EXIT_NO_DATA
    assert _report(tmp_path)["error"] == "NoDataError"


def test_period_without_partition_gives_exit_3(tmp_path):
    _partition(tmp_path, "2024-01")
    report = bd.run_extraction(
        tmp_path, tmp_path / "out", since=date(2025, 1, 1), until=date(2025, 2, 1)
    )
    assert report.exit_code() == bd.EXIT_NO_DATA
    assert report.partitions_found == 1 and report.partitions_in_period == 0


def test_spark_unavailable_gives_exit_4_before_any_work(tmp_path):
    _partition(tmp_path, "2024-01")

    def no_spark():
        raise bd.SparkUnavailableError("pyspark n'est pas installé")

    report = bd.run_extraction(tmp_path, tmp_path / "out", session_factory=no_spark)
    assert report.exit_code() == bd.EXIT_SPARK
    assert report.partitions_in_period == 1
    assert _report(tmp_path)["error"] == "SparkUnavailableError"


def test_spark_failure_logs_class_name_only(tmp_path, caplog):
    _partition(tmp_path, "2024-01")

    class Broken:
        def __getattr__(self, name):
            raise RuntimeError("SECRET TICKET TEXT")

    report = bd.run_extraction(tmp_path, tmp_path / "out", session_factory=Broken)
    assert report.exit_code() == bd.EXIT_QUERY
    assert report.error == "RuntimeError"
    assert "SECRET TICKET TEXT" not in caplog.text
    assert "SECRET TICKET TEXT" not in json.dumps(_report(tmp_path))


def test_expected_rows_come_from_the_generation_report(tmp_path):
    assert bd.read_expected_rows(tmp_path) is None
    (tmp_path / "history_report.json").write_text('{"tickets_written": 123}', encoding="utf-8")
    assert bd.read_expected_rows(tmp_path) == 123
    (tmp_path / "history_report.json").write_text("not json", encoding="utf-8")
    assert bd.read_expected_rows(tmp_path) is None
