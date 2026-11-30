"""Run the versioned Spark SQL queries and keep their plans (Issue #63).

Each query of ``sql/bigdata/`` (except the extraction) is executed with ``spark.sql``; its result
is saved as JSON (aggregates only, no ticket text) and its physical plan, obtained with
``explain("formatted")``, as a text file. The plans are the evidence for the optimisations
documented in ``docs/donnees/bigdata.md``.
"""

from __future__ import annotations

import contextlib
import io
import json
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

from src.bigdata.extraction import query_names, run_sql

NOT_A_REPORT_QUERY = {"extract_common_schema"}  # run by scripts/extract_bigdata.py


def explain_text(frame: Any) -> str:
    """Physical plan of a DataFrame as text (PySpark prints it, so we capture the output)."""
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        frame.explain("formatted")
    return buffer.getvalue()


def _json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    return value if isinstance(value, (int, float, str, bool, type(None))) else str(value)


def run_queries(
    spark: Any,
    params: dict[str, str],
    output_dir: Path,
    names: list[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Execute the queries; write ``queries/<name>.json`` and ``explain/<name>.txt``."""
    (output_dir / "queries").mkdir(parents=True, exist_ok=True)
    (output_dir / "explain").mkdir(parents=True, exist_ok=True)
    summary: dict[str, dict[str, Any]] = {}
    for name in names or [n for n in query_names() if n not in NOT_A_REPORT_QUERY]:
        frame = run_sql(spark, name, params)
        (output_dir / "explain" / f"{name}.txt").write_text(explain_text(frame), encoding="utf-8")
        started = time.perf_counter()
        rows = [{k: _json_value(v) for k, v in row.asDict().items()} for row in frame.collect()]
        seconds = round(time.perf_counter() - started, 2)
        (output_dir / "queries" / f"{name}.json").write_text(
            json.dumps(rows, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        summary[name] = {"rows": len(rows), "seconds": seconds}
    return summary
