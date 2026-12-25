"""Draft of the weekly watch digest from unread FreshRSS articles (Issue #55).

Usage:
    uv run python scripts/veille_digest.py --since 7d
    uv run python scripts/veille_digest.py --since 7d --max-articles 20 --mark-read
    uv run python scripts/veille_digest.py --provider groq   # external: opt-in only
    uv run python scripts/veille_digest.py --since 2026-12-14 --until 2026-12-21 --mark-read-only

Local Ollama by default (no external sending). Output: data/veille/AAAA-MM-JJ-brouillon.md
(ignored by Git). Exit codes: 0 OK, 1 some summaries failed, 2 configuration, 3 FreshRSS error.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

from src.llm import ConfigError, LLMClient, load_config  # noqa: E402
from src.veille.digest import (  # noqa: E402
    DEFAULT_THEMES_PATH,
    FreshRSSClient,
    FreshRSSError,
    Report,
    build_digest,
    load_themes,
    mark_period_read,
    parse_since,
    parse_until,
)

OUTPUT_DIR = Path("data/veille")
# Options that only make sense when a draft is written; None means "not given".
DRAFT_DEFAULTS = {
    "max_articles": 30,
    "max_chars": 1500,
    "provider": "ollama",
    "mark_read": False,
    "no_theme_drafts": False,
}


def mark_read_only(since_value: str, until_value: str | None) -> int:
    """Mark the unread articles of the period as read. No LLM, counters only in the output."""
    try:
        freshrss = FreshRSSClient(
            os.environ["FRESHRSS_URL"],
            os.environ["FRESHRSS_USER"],
            os.environ["FRESHRSS_API_PASSWORD"],
        )
        since = parse_since(since_value)
        until = parse_until(until_value) if until_value else None
        if until and until <= since:
            raise ValueError("--until doit être postérieure au début de la période (--since)")
    except (KeyError, ValueError) as error:
        print(f"Configuration invalide : {error!r}")
        return 2
    try:
        result = mark_period_read(freshrss, since, until)
    except FreshRSSError as error:
        print(f"Marquage comme lu impossible : {error}")
        return 3
    message = f"{result.marked} article(s) marqué(s) comme lu(s)"
    if until:
        message += (
            f", {result.kept} laissé(s) non lu(s) (publié(s) ou reçu(s) à partir du "
            f"{until:%d/%m/%Y} UTC)"
        )
    print(message + ".")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--since", default="7d", help="period: 7d or AAAA-MM-JJ (default 7d)")
    parser.add_argument("--max-articles", type=int, help="articles summarised (30)")
    parser.add_argument("--max-chars", type=int, help="characters sent per article (1500)")
    parser.add_argument("--provider", choices=["ollama", "groq"], help="default ollama")
    parser.add_argument(
        "--mark-read", action="store_true", default=None, help="mark listed articles as read"
    )
    parser.add_argument(
        "--no-theme-drafts", action="store_true", default=None, help="skip per-theme LLM drafts"
    )
    parser.add_argument(
        "--mark-read-only",
        action="store_true",
        help="mark every unread article of the period as read: no summary, no LLM",
    )
    parser.add_argument("--until", help="AAAA-MM-JJ, excluded (with --mark-read-only)")
    args = parser.parse_args()
    given = [name for name in DRAFT_DEFAULTS if getattr(args, name) is not None]
    if args.mark_read_only and given:
        options = ", ".join("--" + name.replace("_", "-") for name in given)
        parser.error(
            f"--mark-read-only ne produit aucun résumé : retirer {options} "
            "(seules --since et --until sont acceptées avec elle)"
        )
    if args.until and not args.mark_read_only:
        parser.error("--until s'utilise seulement avec --mark-read-only")
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")

    load_dotenv()
    if args.mark_read_only:  # returns before any LLM client is built
        return mark_read_only(args.since, args.until)
    for name, default in DRAFT_DEFAULTS.items():
        if getattr(args, name) is None:
            setattr(args, name, default)
    env = dict(os.environ)
    env["LLM_PROVIDER"] = args.provider
    env["LLM_FALLBACK_PROVIDER"] = ""  # no silent switch to an external provider
    try:
        llm = LLMClient(load_config(env))
        freshrss = FreshRSSClient(
            env["FRESHRSS_URL"], env["FRESHRSS_USER"], env["FRESHRSS_API_PASSWORD"]
        )
        since = parse_since(args.since)
        themes = load_themes(DEFAULT_THEMES_PATH)
    except (ConfigError, KeyError, ValueError, OSError) as error:
        print(f"Configuration invalide : {error!r}")
        return 2

    start = time.perf_counter()
    try:
        articles, more = freshrss.unread(since, args.max_articles)
    except FreshRSSError as error:
        print(f"FreshRSS indisponible : {error}")
        return 3
    report = Report(more_unread=more)
    markdown = build_digest(
        articles,
        themes,
        llm,
        report,
        max_chars=args.max_chars,
        with_theme_drafts=not args.no_theme_drafts,
        on_progress=lambda i, n: print(f"Résumé {i}/{n}", end="\r"),
    )
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUTPUT_DIR / f"{datetime.now(UTC):%Y-%m-%d}-brouillon.md"
    out.write_text(markdown, encoding="utf-8")

    if args.mark_read:  # only after the file is written: nothing is lost
        try:
            freshrss.mark_read([a.id for a in articles])
            report.marked_read = len(articles)
        except FreshRSSError as error:
            print(f"Marquage comme lu impossible : {error}")
    report.duration_seconds = time.perf_counter() - start
    print(
        f"{report.articles} articles, {report.llm_calls} appels LLM "
        f"({report.llm_failures} échec(s)), LLM {report.llm_seconds:.0f} s, "
        f"total {report.duration_seconds:.0f} s, fournisseur {report.provider or args.provider}, "
        f"{report.marked_read} marqué(s) lu(s) -> {out}"
    )
    if more:
        print("D'autres articles non lus restent : relancer ou augmenter --max-articles.")
    return 1 if report.llm_failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
