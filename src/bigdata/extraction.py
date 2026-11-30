"""Spark extraction of the ticket history and Spark SQL queries (Issues #62 and #63).

Steps of :func:`run_extraction`: initialise (check the input folder, list the monthly partitions),
start a Spark session, read the Parquet history, filter the period with the SQL file
``sql/bigdata/extract_common_schema.sql``, write the result in the common schema to
``data/raw/bigdata/tickets/`` and save a counters-only report. No ticket text is ever logged:
only counts, durations and exception class names.

``pyspark`` is imported lazily: the module can be imported (and its helpers tested) where Spark
is not installed, such as the GitHub Actions runner. The Spark session is injected (a factory), so
the tests choose the session.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SQL_DIRECTORY = ROOT / "sql" / "bigdata"
INPUT_DIRECTORY = ROOT / "data" / "bigdata"
OUTPUT_DIRECTORY = ROOT / "data" / "raw" / "bigdata"

logger = logging.getLogger("bigdata")

# Exit codes of scripts/extract_bigdata.py
EXIT_OK = 0
EXIT_CONFIG = 2  # invalid option
EXIT_NO_DATA = 3  # input folder missing, or no partition holds any data
EXIT_SPARK = 4  # Spark cannot start (Java or pyspark missing, not enough memory)
EXIT_QUERY = 5  # Spark failed while reading, querying or writing
EXIT_MISMATCH = 6  # the counters disagree with the generation report

PARTITION_PATTERN = re.compile(r"^month=(\d{4}-\d{2})$")
NO_LOWER_BOUND = ("0000-01", "1970-01-01 00:00:00")
NO_UPPER_BOUND = ("9999-12", "9999-12-31 00:00:00")
DRIVER_MEMORY = "2g"  # fits the ~4 GB of the Docker VM, see docs/donnees/bigdata.md


class BigDataError(Exception):
    """Base class: ``exit_code`` is the process exit code of the extraction script."""

    exit_code = EXIT_QUERY


class NoDataError(BigDataError):
    exit_code = EXIT_NO_DATA


class SparkUnavailableError(BigDataError):
    exit_code = EXIT_SPARK


@dataclass
class ExtractionReport:
    """Counters of an extraction (no ticket text)."""

    since: str | None = None
    until: str | None = None
    partitions_found: int = 0
    partitions_empty: int = 0
    partitions_in_period: int = 0
    rows_read: int = 0
    rows_written: int = 0
    duplicate_ids: int = 0
    expected_rows: int | None = None  # from history_report.json, only when no period is given
    consistent: bool | None = None
    spark_seconds_start: float = 0.0
    spark_seconds_read: float = 0.0
    spark_seconds_write: float = 0.0
    duration_seconds: float = 0.0
    error: str | None = None  # exception class name only
    exit_code_value: int = EXIT_OK
    empty_partition_names: list[str] = field(default_factory=list)

    def exit_code(self) -> int:
        return self.exit_code_value


# --------------------------------------------------------------------------- local helpers


def discover_partitions(tickets_dir: Path) -> tuple[list[str], list[str]]:
    """Months found under ``tickets_dir``, split into (with data, empty). No Spark needed."""
    if not tickets_dir.is_dir():
        raise NoDataError(f"dossier introuvable : {tickets_dir}")
    filled: list[str] = []
    empty: list[str] = []
    for child in sorted(tickets_dir.iterdir()):
        match = PARTITION_PATTERN.match(child.name)
        if not child.is_dir() or not match:
            continue
        has_data = any(f.suffix == ".parquet" and f.stat().st_size > 0 for f in child.iterdir())
        (filled if has_data else empty).append(match.group(1))
    if not filled:
        raise NoDataError(f"aucune partition month=AAAA-MM avec des données dans {tickets_dir}")
    return filled, empty


def period_parameters(since: date | None, until: date | None) -> dict[str, str]:
    """SQL parameters of a period: ``since`` included, ``until`` excluded (both UTC dates)."""
    if since and until and until <= since:
        raise ValueError("--until doit être postérieur à --since")
    first_month, since_text = NO_LOWER_BOUND
    last_month, until_text = NO_UPPER_BOUND
    if since:
        first_month, since_text = since.strftime("%Y-%m"), f"{since.isoformat()} 00:00:00"
    if until:
        # `until` is excluded: the last month to read holds the day before.
        last_day = date.fromordinal(until.toordinal() - 1)
        last_month, until_text = last_day.strftime("%Y-%m"), f"{until.isoformat()} 00:00:00"
    return {
        "first_month": first_month,
        "last_month": last_month,
        "since": since_text,
        "until": until_text,
    }


def load_query(name: str, directory: Path = SQL_DIRECTORY) -> str:
    """Read ``sql/bigdata/<name>.sql`` without its ``--`` comment lines."""
    text = (directory / f"{name}.sql").read_text(encoding="utf-8")
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("--"))


def query_names(directory: Path = SQL_DIRECTORY) -> list[str]:
    return sorted(p.stem for p in directory.glob("*.sql"))


def read_expected_rows(input_dir: Path) -> int | None:
    """Rows written by the generation (``history_report.json``), if the report exists."""
    report = input_dir / "history_report.json"
    if not report.is_file():
        return None
    try:
        return int(json.loads(report.read_text(encoding="utf-8"))["tickets_written"])
    except (KeyError, ValueError, OSError):
        return None


# --------------------------------------------------------------------------- Spark


def create_session(app_name: str = "triage-bigdata", driver_memory: str = DRIVER_MEMORY) -> Any:
    """Start a local Spark session (UTC, few shuffle partitions, no web interface)."""
    try:
        from pyspark.sql import SparkSession
    except ImportError as error:  # pyspark is not installed
        raise SparkUnavailableError("pyspark n'est pas installé") from error
    try:
        return (
            SparkSession.builder.master("local[2]")
            .appName(app_name)
            .config("spark.driver.memory", driver_memory)
            .config("spark.sql.shuffle.partitions", "8")  # default 200 is absurd for 15 months
            .config("spark.sql.session.timeZone", "UTC")
            .config("spark.sql.sources.partitionColumnTypeInference.enabled", "false")
            .config("spark.ui.enabled", "false")
            .config("spark.ui.showConsoleProgress", "false")
            .getOrCreate()
        )
    except Exception as error:  # Java missing, port or memory problem
        raise SparkUnavailableError(type(error).__name__) from error


def register_views(spark: Any, input_dir: Path) -> None:
    """Expose the history as ``tickets`` (partitioned) and the reference table as ``clients``."""
    tickets_dir = (input_dir / "tickets").as_posix()
    spark.read.option("basePath", tickets_dir).parquet(tickets_dir).createOrReplaceTempView(
        "tickets"
    )
    clients_file = input_dir / "clients" / "clients.parquet"
    if clients_file.is_file():
        spark.read.parquet(clients_file.as_posix()).createOrReplaceTempView("clients")


def run_sql(spark: Any, name: str, params: dict[str, str] | None = None) -> Any:
    """Run ``sql/bigdata/<name>.sql`` with named parameters and return the DataFrame.

    Only the parameters the query uses are passed. They travel apart from the SQL text
    (``:name`` markers), so no value can change the query (OWASP injection).
    """
    query = load_query(name)
    wanted = set(re.findall(r":([a-z_]+)", query))
    args = {key: value for key, value in (params or {}).items() if key in wanted}
    missing = wanted - set(args)
    if missing:
        raise ValueError(f"paramètres manquants pour {name} : {sorted(missing)}")
    return spark.sql(query, args=args)


# --------------------------------------------------------------------------- extraction


def run_extraction(
    input_dir: Path = INPUT_DIRECTORY,
    output_dir: Path = OUTPUT_DIRECTORY,
    *,
    since: date | None = None,
    until: date | None = None,
    session_factory: Callable[[], Any] = create_session,
    stop_session: bool = True,
) -> ExtractionReport:
    """Extract the period to ``output_dir/tickets`` and return the report (never raises)."""
    began = time.perf_counter()
    report = ExtractionReport(
        since=since.isoformat() if since else None, until=until.isoformat() if until else None
    )
    spark = None
    try:
        # Initialisation: what is on disk, before any Spark cost.
        filled, empty = discover_partitions(input_dir / "tickets")
        report.partitions_found = len(filled)
        report.partitions_empty = len(empty)
        report.empty_partition_names = empty
        params = period_parameters(since, until)
        report.partitions_in_period = sum(
            params["first_month"] <= m <= params["last_month"] for m in filled
        )
        if report.partitions_in_period == 0:
            raise NoDataError("aucune partition ne couvre la période demandée")

        step = time.perf_counter()
        spark = session_factory()
        report.spark_seconds_start = round(time.perf_counter() - step, 2)
        register_views(spark, input_dir)

        # Processing: period filter by SQL, counters, then the write.
        step = time.perf_counter()
        frame = run_sql(spark, "extract_common_schema", params)
        report.rows_read = frame.count()
        report.duplicate_ids = report.rows_read - frame.select("id").distinct().count()
        report.spark_seconds_read = round(time.perf_counter() - step, 2)

        step = time.perf_counter()
        target = (output_dir / "tickets").as_posix()
        frame.coalesce(1).write.mode("overwrite").parquet(target)
        report.rows_written = spark.read.parquet(target).count()
        report.spark_seconds_write = round(time.perf_counter() - step, 2)

        if since is None and until is None:
            report.expected_rows = read_expected_rows(input_dir)
            if report.expected_rows is not None:
                report.consistent = (
                    report.rows_read == report.expected_rows == report.rows_written
                    and report.duplicate_ids == 0
                )
        if report.rows_written != report.rows_read or report.consistent is False:
            report.exit_code_value = EXIT_MISMATCH
    except BigDataError as error:
        report.error = type(error).__name__
        report.exit_code_value = error.exit_code
        logger.error("%s : %s", type(error).__name__, error)
    except Exception as error:  # Spark / Py4J failure: the class name only, never row content
        report.error = type(error).__name__
        report.exit_code_value = EXIT_QUERY
        logger.error("Échec Spark (%s), voir le journal du conteneur", type(error).__name__)
    finally:
        if spark is not None and stop_session:
            try:
                spark.stop()
            except Exception:  # a failed stop must not hide the real error
                logger.warning("Arrêt de Spark en échec")
        report.duration_seconds = round(time.perf_counter() - began, 2)
        _save_report(output_dir, report)
    return report


def _save_report(output_dir: Path, report: ExtractionReport) -> None:
    payload = asdict(report)
    payload["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")  # noqa: UP017 (Python 3.10 in the image)
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "extraction_report.json").write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    except OSError as error:
        logger.error("Rapport non sauvegardé (%s)", type(error).__name__)
