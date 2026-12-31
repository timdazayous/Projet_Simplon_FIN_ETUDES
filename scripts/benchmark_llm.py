"""Benchmark of the LLM services for the priority re-evaluation (Issue #130).

Usage:
    uv run python scripts/benchmark_llm.py run --dry-run
    uv run python scripts/benchmark_llm.py run
    uv run python scripts/benchmark_llm.py report

A real run needs a .env (see .env.example). See docs/benchmark-llm.md.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

from src.llm import LLMClient  # noqa: E402
from src.llm import benchmark as bench  # noqa: E402
from src.llm.benchmark_cases import (  # noqa: E402
    SAMPLE_SIZE,
    SPLITS,
    LabelError,
    Request,
    build_requests,
    load_messages,
    sample_urgency,
)
from src.llm.benchmark_report import build_report, to_markdown  # noqa: E402
from src.llm.config import ConfigError  # noqa: E402

# Not an option: only this file of invented messages may ever be sent unmasked.
MESSAGES_PATH = ROOT / "config" / "benchmark" / "priority_messages.yaml"
DEFAULT_DATA = ROOT / "data" / "raw" / "public" / "support_urgency_fr.jsonl"
DEFAULT_OUTPUT = ROOT / "data" / "processed" / "benchmark"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--sets", nargs="+", choices=["a", "b"], help="data sets (default: all)")
    common.add_argument("--models", nargs="+", default=list(bench.DEFAULT_MODELS))
    common.add_argument("--split", choices=SPLITS, default="test", help="part of set A")
    common.add_argument("--size", type=int, default=SAMPLE_SIZE, help="size of set A (even)")
    common.add_argument("--data", type=Path, default=DEFAULT_DATA, help="file of set A")
    common.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="results folder")
    common.add_argument(
        "--unmasked", action="store_true", help="also send set B messages unmasked (Issue #132)"
    )

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", parents=[common], help="send the requests")
    run.add_argument("--dry-run", action="store_true", help="count the requests, send nothing")
    run.add_argument("--limit", type=int, help="maximum number of requests per model")
    run.add_argument("--requests-per-minute", type=int, default=bench.REQUESTS_PER_MINUTE)
    run.add_argument("--tokens-per-minute", type=int, default=bench.TOKENS_PER_MINUTE)
    commands.add_parser("report", parents=[common], help="write the report")

    args = parser.parse_args(argv)
    # Set B measures the final prompt: it is never used while tuning on the development part.
    if args.sets is None:
        args.sets = ["a"] if args.split == "development" else ["a", "b"]
    if args.split == "development" and "b" in args.sets:
        parser.error("--split development sert au réglage du prompt : jeu A uniquement")
    if getattr(args, "limit", None) is not None and args.limit < 1:
        parser.error("--limit doit être positif")
    if args.size < 2 or args.size % 2:
        parser.error("--size doit être un nombre pair")
    for model in args.models:
        try:
            bench.split_model(model)
        except ValueError as error:
            parser.error(str(error))
    return args


def load_requests(args: argparse.Namespace, *, require_labels: bool) -> list[Request]:
    cases = []
    if "a" in args.sets:
        if not args.data.is_file():
            raise FileNotFoundError(f"jeu A introuvable : {args.data} (option --data)")
        cases += sample_urgency(args.data, args.split, args.size)
    if "b" in args.sets:
        cases += load_messages(MESSAGES_PATH, require_labels=require_labels)
    return build_requests(cases, include_unmasked=args.unmasked)


def dry_run(args: argparse.Namespace, requests: list[Request]) -> None:
    store = bench.ResultStore(args.output / "results.jsonl")
    print(f"Essai à blanc : rien n'est envoyé. {len(requests)} requêtes par modèle au total.")
    for dataset in args.sets:
        selected = [r for r in requests if r.case.dataset == dataset]
        unmasked = sum(r.variant != "masked" for r in selected)
        print(f"  jeu {dataset.upper()} : {len(selected)} requêtes, dont {unmasked} non masquées")
    for model in args.models:
        pending = [r for r in requests if not store.is_done(model, r)][: args.limit]
        tokens = sum(bench.estimate_tokens(r.prompt) for r in pending)
        line = f"{model} : {len(pending)} à envoyer, environ {tokens} tokens"
        if model.startswith("groq:"):
            days = math.ceil(len(pending) / bench.REQUESTS_PER_DAY)
            line += f", au moins {days} jour(s) de quota"
        print(line)


def run(args: argparse.Namespace) -> int:
    try:
        requests = load_requests(args, require_labels=not args.dry_run)
    except LabelError as error:
        print(error)
        return 1
    if args.dry_run:
        dry_run(args, requests)
        if "b" in args.sets:
            try:
                load_messages(MESSAGES_PATH)
            except LabelError as error:
                print(error)
        return 0

    load_dotenv(ROOT / ".env")
    runner = bench.Runner(
        bench.ResultStore(args.output / "results.jsonl"),
        lambda model: LLMClient(bench.benchmark_config(model, os.environ)),
        requests_per_minute=args.requests_per_minute,
        tokens_per_minute=args.tokens_per_minute,
    )
    status = 0
    for model in args.models:
        try:
            status |= runner.run_model(model, requests, args.limit) > 0
        except bench.QuotaExhausted:
            print(f"{model} : quota journalier épuisé. Relancer la même commande demain.")
        except (bench.ModelRejected, ConfigError) as error:
            print(error)
            status = 1
        except bench.LowMemory as error:
            print(f"{model} : arrêt, {error}. Fermer des applications puis relancer.")
            status = 1
    return status


def report(args: argparse.Namespace) -> int:
    try:
        requests = load_requests(args, require_labels=True)
    except LabelError as error:
        print(error)
        return 1
    records = bench.ResultStore(args.output / "results.jsonl").records
    content = build_report(records, args.models, requests)
    suffix = "" if args.split == "test" else f"-{args.split}"
    args.output.mkdir(parents=True, exist_ok=True)
    json_path = args.output / f"report{suffix}.json"
    markdown_path = args.output / f"report{suffix}.md"
    json_path.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
    markdown_path.write_text(to_markdown(content), encoding="utf-8")
    print(f"Rapport écrit : {markdown_path} et {json_path}")
    if content["ignored_prompt_versions"] or content["stale_results"]:
        print("Attention : des résultats anciens sont ignorés (voir le rapport).")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        return run(args) if args.command == "run" else report(args)
    except FileNotFoundError as error:
        print(error)
        return 1


if __name__ == "__main__":
    sys.exit(main())
