"""Measure the Parquet optimisations before / after (Issue #63).

Usage (inside the Spark container):
    python3 scripts/benchmark_bigdata.py --repeats 3

Compares partition pruning, column projection, pushed filters and Parquet against CSV
(see src/bigdata/benchmark.py). Output: data/raw/bigdata/benchmark.json (durations and counts).
Exit codes: 0 OK, 3 history missing, 4 Spark cannot start, 5 Spark failed.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.bigdata.benchmark import run_benchmark  # noqa: E402
from src.bigdata.extraction import (  # noqa: E402
    EXIT_OK,
    EXIT_QUERY,
    INPUT_DIRECTORY,
    OUTPUT_DIRECTORY,
    BigDataError,
    create_session,
    discover_partitions,
    register_views,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", type=Path, default=INPUT_DIRECTORY)
    parser.add_argument("--output", type=Path, default=OUTPUT_DIRECTORY)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    spark = None
    try:
        discover_partitions(args.input / "tickets")
        spark = create_session("triage-bigdata-benchmark")
        register_views(spark, args.input)
        results = run_benchmark(spark, args.input, args.output, args.repeats)
    except BigDataError as error:
        print(f"Erreur : {type(error).__name__} : {error}")
        return error.exit_code
    except Exception as error:  # Spark failure: class name only
        print(f"Échec Spark : {type(error).__name__}")
        return EXIT_QUERY
    finally:
        if spark is not None:
            spark.stop()
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "benchmark.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(json.dumps(results, indent=2, ensure_ascii=False))
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
