"""Before / after measurements of the Parquet optimisations (Issue #63).

Four comparisons, each run ``repeats`` times (the median is kept; the first run also warms the
file cache, so it is part of the median on purpose):

1. partition pruning: ``WHERE month = ...`` against the same month asked through a function of
   ``created_at`` (which Spark can neither prune nor push down);
2. column projection: 3 columns against all 13, forced to be fully decoded by the ``noop`` sink;
3. pushed filters: ``spark.sql.parquet.filterPushdown`` on and off, same query;
4. Parquet against an equivalent CSV, on a 3-month extract only.

Every figure is a duration or a count: no ticket text is read into Python or logged.
"""

from __future__ import annotations

import shutil
import statistics
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

MONTH = "2026-06"
EXTRACT_FIRST, EXTRACT_LAST = "2026-04", "2026-06"


def measure(spark: Any, label: str, action: Callable[[], Any], repeats: int = 3) -> dict[str, Any]:
    """Median duration (s) of ``action`` and number of Spark tasks of its last run."""
    context = spark.sparkContext
    durations: list[float] = []
    tasks = 0
    for run in range(repeats):
        group = f"bench-{label}-{run}"
        context.setJobGroup(group, group)
        started = time.perf_counter()
        action()
        durations.append(time.perf_counter() - started)
        tracker = context.statusTracker()
        tasks = 0
        for job_id in tracker.getJobIdsForGroup(group):
            job = tracker.getJobInfo(job_id)
            for stage_id in job.stageIds if job else []:
                stage = tracker.getStageInfo(stage_id)
                tasks += stage.numTasks if stage else 0
    return {
        "label": label,
        "seconds_median": round(statistics.median(durations), 2),
        "seconds_all": [round(d, 2) for d in durations],
        "tasks": tasks,
    }


def _noop(frame: Any) -> None:
    frame.write.format("noop").mode("overwrite").save()


def run_benchmark(spark: Any, input_dir: Path, work_dir: Path, repeats: int = 3) -> dict[str, Any]:
    """Run the four comparisons on a session where ``tickets`` is registered."""
    results: dict[str, Any] = {}

    count_by_category = (
        "SELECT category, COUNT(*) AS n FROM tickets WHERE {where} GROUP BY category"
    )
    results["pruning"] = {
        "with_partition_filter": measure(
            spark,
            "pruning-on",
            lambda: spark.sql(count_by_category.format(where=f"month = '{MONTH}'")).collect(),
            repeats,
        ),
        "without_partition_filter": measure(
            spark,
            "pruning-off",
            lambda: spark.sql(
                count_by_category.format(where=f"date_format(created_at, 'yyyy-MM') = '{MONTH}'")
            ).collect(),
            repeats,
        ),
    }

    results["projection"] = {
        "3_columns": measure(
            spark,
            "projection-3",
            lambda: _noop(spark.sql("SELECT category, priority, client_id FROM tickets")),
            repeats,
        ),
        "all_columns": measure(
            spark, "projection-all", lambda: _noop(spark.sql("SELECT * FROM tickets")), repeats
        ),
    }

    one_day = (
        "SELECT category, COUNT(*) AS n FROM tickets "
        "WHERE created_at >= '2026-06-10 00:00:00' AND created_at < '2026-06-11 00:00:00' "
        "GROUP BY category"
    )
    results["pushed_filters"] = {}
    for label, setting in (("pushdown_on", "true"), ("pushdown_off", "false")):
        spark.conf.set("spark.sql.parquet.filterPushdown", setting)
        results["pushed_filters"][label] = measure(
            spark, f"push-{label}", lambda: spark.sql(one_day).collect(), repeats
        )
    spark.conf.set("spark.sql.parquet.filterPushdown", "true")

    results["csv_comparison"] = _csv_comparison(spark, input_dir, work_dir, repeats)
    return results


def _folder_bytes(folder: Path) -> int:
    return sum(f.stat().st_size for f in folder.rglob("*") if f.is_file())


def _csv_comparison(spark: Any, input_dir: Path, work_dir: Path, repeats: int) -> dict[str, Any]:
    """The same 3 months as Parquet (the partition folders) and as CSV (written for the test)."""
    months = sorted(
        p.name
        for p in (input_dir / "tickets").iterdir()
        if p.is_dir() and EXTRACT_FIRST <= p.name.removeprefix("month=") <= EXTRACT_LAST
    )
    parquet_paths = [(input_dir / "tickets" / m).as_posix() for m in months]
    parquet_bytes = sum(_folder_bytes(input_dir / "tickets" / m) for m in months)
    csv_dir = work_dir / "bench" / "csv"
    shutil.rmtree(csv_dir, ignore_errors=True)
    frame = spark.read.parquet(*parquet_paths)
    rows = frame.count()
    frame.coalesce(1).write.option("header", True).csv(csv_dir.as_posix())
    csv_bytes = _folder_bytes(csv_dir)

    def aggregate_parquet() -> None:
        spark.read.parquet(*parquet_paths).groupBy("category").count().collect()

    def aggregate_csv() -> None:
        csv = (
            spark.read.option("header", True)
            .option("multiLine", True)
            .option("escape", '"')
            .csv(csv_dir.as_posix())
        )
        csv.groupBy("category").count().collect()

    result = {
        "months": [m.removeprefix("month=") for m in months],
        "rows": rows,
        "parquet_bytes": parquet_bytes,
        "csv_bytes": csv_bytes,
        "parquet_aggregate": measure(spark, "csv-parquet", aggregate_parquet, repeats),
        "csv_aggregate": measure(spark, "csv-csv", aggregate_csv, repeats),
    }
    shutil.rmtree(csv_dir, ignore_errors=True)  # a temporary copy of ticket texts: never kept
    return result
