"""Extract the ticket history with Spark, in the common schema (Issue #62).

Usage (inside the Spark container, see infra/spark/docker-compose.yml):
    python3 scripts/extract_bigdata.py                          # whole history
    python3 scripts/extract_bigdata.py --since 2026-01-01 --until 2026-04-01

``--since`` is included, ``--until`` is excluded (UTC dates).
Exit codes: 0 OK, 2 invalid option, 3 input folder missing or without data, 4 Spark cannot
start, 5 Spark failed, 6 counters different from the generation report.
Output: data/raw/bigdata/tickets/ (Parquet) and data/raw/bigdata/extraction_report.json.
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
    INPUT_DIRECTORY,
    OUTPUT_DIRECTORY,
    period_parameters,
    run_extraction,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", type=Path, default=INPUT_DIRECTORY, help="history folder")
    parser.add_argument("--output", type=Path, default=OUTPUT_DIRECTORY, help="result folder")
    parser.add_argument("--since", type=date.fromisoformat, help="first day included (UTC)")
    parser.add_argument("--until", type=date.fromisoformat, help="first day excluded (UTC)")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    try:
        period_parameters(args.since, args.until)
    except ValueError as error:
        print(f"Option invalide : {error}")
        return EXIT_CONFIG

    report = run_extraction(args.input, args.output, since=args.since, until=args.until)
    print(
        f"partitions : {report.partitions_in_period}/{report.partitions_found} dans la période "
        f"({report.partitions_empty} vides) ; {report.rows_read} tickets lus, "
        f"{report.rows_written} écrits, {report.duplicate_ids} doublons ; "
        f"cohérence avec la génération : {report.consistent} ; {report.duration_seconds} s"
    )
    if report.error:
        print(f"Erreur : {report.error}")
    return report.exit_code()


if __name__ == "__main__":
    raise SystemExit(main())
