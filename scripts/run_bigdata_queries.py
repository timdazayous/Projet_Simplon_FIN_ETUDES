"""Run the Spark SQL queries of sql/bigdata/ and save results and plans (Issue #63).

Usage (inside the Spark container):
    python3 scripts/run_bigdata_queries.py
    python3 scripts/run_bigdata_queries.py --since 2026-01-01 --until 2026-07-01 --query top_clients

Output: data/raw/bigdata/queries/<name>.json (aggregates) and explain/<name>.txt (plans).
Exit codes: 0 OK, 2 invalid option, 3 history missing, 4 Spark cannot start, 5 query failed.
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.bigdata.extraction import (  # noqa: E402
    EXIT_CONFIG,
    EXIT_OK,
    EXIT_QUERY,
    INPUT_DIRECTORY,
    OUTPUT_DIRECTORY,
    BigDataError,
    create_session,
    discover_partitions,
    period_parameters,
    query_names,
    register_views,
)
from src.bigdata.queries import NOT_A_REPORT_QUERY, run_queries  # noqa: E402

logger = logging.getLogger("bigdata_queries")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", type=Path, default=INPUT_DIRECTORY)
    parser.add_argument("--output", type=Path, default=OUTPUT_DIRECTORY)
    parser.add_argument("--since", type=date.fromisoformat, help="first day included (UTC)")
    parser.add_argument("--until", type=date.fromisoformat, help="first day excluded (UTC)")
    parser.add_argument("--query", action="append", help="query name (default: all)")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    available = [n for n in query_names() if n not in NOT_A_REPORT_QUERY]
    unknown = set(args.query or []) - set(available)
    if unknown:
        print(f"Requête inconnue : {sorted(unknown)} (disponibles : {available})")
        return EXIT_CONFIG
    try:
        params = period_parameters(args.since, args.until)
    except ValueError as error:
        print(f"Option invalide : {error}")
        return EXIT_CONFIG

    spark = None
    try:
        discover_partitions(args.input / "tickets")
        spark = create_session("triage-bigdata-queries")
        register_views(spark, args.input)
        summary = run_queries(spark, params, args.output, args.query)
    except BigDataError as error:
        print(f"Erreur : {type(error).__name__} : {error}")
        return error.exit_code
    except Exception as error:  # Spark failure: class name only, never row content
        print(f"Échec Spark : {type(error).__name__}")
        return EXIT_QUERY
    finally:
        if spark is not None:
            spark.stop()
    for name, info in summary.items():
        print(f"{name} : {info['rows']} lignes, {info['seconds']} s")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
