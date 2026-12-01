"""Aggregate the sources into one raw dataset of tickets and alerts (Issue #71).

Usage:
    uv run python scripts/aggregate.py
    uv run python scripts/aggregate.py --require-all
    uv run python scripts/aggregate.py --data-dir ../data --limit 1000

Reads data/raw/ (ignored by Git) and writes tickets.parquet, products.parquet and
aggregation_report.json (counters only) to the output folder. An absent source is reported and
counted, it does not stop the run (unless --require-all).
Exit codes: 0 OK, 1 finished but some inputs are absent, 2 invalid option or configuration,
3 no ticket source or nothing to write, 4 --require-all and a type of source is absent,
5 the output cannot be written.
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.data.aggregate import (  # noqa: E402
    DEFAULT_DATA_DIR,
    DEFAULT_OUTPUT_DIR,
    EXIT_CONFIG,
    run_aggregation,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--data-dir", type=Path, default=DEFAULT_DATA_DIR, help="folder holding raw/"
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_DIR, help="result folder")
    parser.add_argument(
        "--require-all",
        action="store_true",
        help="fail (exit 4, nothing written) unless the five types of sources are present",
    )
    parser.add_argument("--limit", type=int, help="read at most N records per ticket source")
    parser.add_argument(
        "--names",
        choices=("full", "rules"),
        default="full",
        help="unknown person names: 'full' = rules + first names + spaCy model (needs "
        "'uv sync --group ner'), 'rules' = without the model (lower recall, see docs)",
    )
    parser.add_argument(
        "--as-of",
        type=date.fromisoformat,
        help="date used for tickets without a date (default: today), AAAA-MM-JJ",
    )
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if args.limit is not None and args.limit < 1:
        print("--limit doit être positif")
        return EXIT_CONFIG
    if not (args.data_dir / "raw").is_dir():
        print(f"Dossier introuvable : {args.data_dir / 'raw'}")
        return EXIT_CONFIG

    report = run_aggregation(
        args.data_dir,
        args.output,
        require_all=args.require_all,
        limit=args.limit,
        names=args.names,
        as_of=args.as_of,
    )
    for name, source in report.sources.items():
        if source.status == "absent":
            reason = (
                f" (extraction en échec : {source.failed_status})" if source.failed_status else ""
            )
            print(f"{name:26} ABSENTE{reason}")
            continue
        dropped = sum(source.discarded.values())
        print(f"{name:26} {source.read:>8} lus, {source.kept:>8} gardés, {dropped:>6} écartés")
    print(
        f"{report.tickets_written} enregistrements écrits, "
        f"{report.products.get('tickets_with_product', 0)} rattachés à un produit, "
        f"{report.product_rows_written} lignes de référentiel, "
        f"sources absentes : {report.missing_sources or 'aucune'}, "
        f"dont en échec : {report.failed_sources or 'aucune'}, {report.duration_seconds} s"
    )
    if report.error:
        print(f"Erreur : {report.error}")
    return report.exit_code()


if __name__ == "__main__":
    raise SystemExit(main())
