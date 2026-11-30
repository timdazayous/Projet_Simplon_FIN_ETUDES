"""Build the big-data ticket history in partitioned Parquet (Issue #62).

Usage:
    uv run --group bigdata python scripts/build_history.py --seed 42 --tickets 500000 \
        --start 2023-12-01 --end 2026-11-30
    uv run --group bigdata python scripts/build_history.py --tickets 20000 --overwrite

Output (ignored by Git): data/bigdata/tickets/month=AAAA-MM/part-0.parquet,
data/bigdata/clients/clients.parquet and data/bigdata/history_report.json (counters only).
Exit codes: 0 OK, 2 invalid option or destination not empty without --overwrite.
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.data.history import (  # noqa: E402
    COMPRESSIONS,
    DEFAULT_OUTPUT,
    HistoryError,
    build_history,
)

EXIT_OK = 0
EXIT_CONFIG = 2

logger = logging.getLogger("build_history")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=42, help="same seed = same rows")
    parser.add_argument("--tickets", type=int, default=500_000, help="total number of tickets")
    parser.add_argument("--start", type=date.fromisoformat, default=date(2023, 12, 1))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2026, 11, 30))
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--compression", choices=COMPRESSIONS, default="zstd")
    parser.add_argument("--growth", type=float, default=0.01, help="monthly volume growth")
    parser.add_argument("--overwrite", action="store_true", help="replace an existing history")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    try:
        report = build_history(
            args.output,
            seed=args.seed,
            tickets=args.tickets,
            start=args.start,
            end=args.end,
            compression=args.compression,
            growth=args.growth,
            overwrite=args.overwrite,
            on_month=lambda month, info: logger.info(
                "%s : %d tickets, %d octets, %s s",
                month,
                info["rows"],
                info["bytes"],
                info["seconds"],
            ),
        )
    except HistoryError as error:
        print(f"Erreur : {error}")
        return EXIT_CONFIG
    print(
        f"{report.tickets_written} tickets sur {len(report.months)} mois, "
        f"{report.bytes_total} octets ({report.compression}), "
        f"{report.duplicate_ids} doublons d'identifiant, "
        f"{report.open_tickets} ouverts, {report.duration_seconds} s"
    )
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
