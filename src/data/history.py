"""Build the big-data ticket history: monthly batches written straight to Parquet (Issue #62).

The synthetic generator (``generator.py``) is called **one month at a time**; each batch is
turned into an Arrow table, written to ``<output>/tickets/month=AAAA-MM/part-0.parquet`` and
released before the next one starts. At no point do 500 000 tickets sit in memory: the peak is
one month (about 15 000 tickets).

What is added to the generator output:

- identifiers ``GEN-H-0000001``... (``GEN-H`` = history, never confused with the corpus ``GEN-T``);
- a resolution date, drawn per priority and type (the generator has none): this is what makes the
  "median resolution time" query of Issue #63 possible. It is **synthetic**, like everything else;
- subject and body rewritten with the placeholder convention (``tags.py``): no fictitious name,
  e-mail address, phone number or host is stored in clear (consistency with Issue #54);
- a small reference table ``clients/clients.parquet`` (contract level, number of seats) used by
  the join query. Client names are not stored: only the identifier ``C001``...

The same seed and the same options always produce the same rows.
"""

from __future__ import annotations

import calendar
import hashlib
import json
import math
import random
import shutil
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from src.data.fictive import build_clients
from src.data.generator import DEFAULT_CONFIG_PATH, generate_tickets, load_config, validate_config
from src.data.tags import apply_convention
from src.data.taxonomy import Taxonomy, load_taxonomy

ID_PREFIX = "GEN-H"
PARTITION_COLUMN = "month"
DEFAULT_OUTPUT = Path(__file__).resolve().parents[2] / "data" / "bigdata"
COMPRESSIONS = ("zstd", "snappy", "gzip", "none")
CONTRACTS = {"essential": 0.5, "standard": 0.35, "premium": 0.15}

SCHEMA = pa.schema(
    [
        pa.field("id", pa.string(), nullable=False),  # GEN-H-0000001, unique over the history
        pa.field("created_at", pa.timestamp("us", tz="UTC"), nullable=False),
        pa.field("resolved_at", pa.timestamp("us", tz="UTC")),  # null = ticket still open
        pa.field("client_id", pa.string(), nullable=False),  # C001..C060, no company name
        pa.field("channel", pa.string(), nullable=False),  # taxonomy source (e-mail, portal...)
        pa.field("category", pa.string(), nullable=False),  # taxonomy category
        pa.field("type", pa.string(), nullable=False),  # incident, service_request, information
        pa.field("priority", pa.string(), nullable=False),  # P1..P4
        pa.field("team", pa.string(), nullable=False),  # team from the routing rules
        pa.field("status", pa.string(), nullable=False),  # resolved | open
        pa.field("priority_escalation", pa.bool_(), nullable=False),  # client message escalated
        pa.field("subject", pa.string(), nullable=False),  # French, placeholder convention
        pa.field("body", pa.string(), nullable=False),  # French, placeholder convention
    ]
)
CLIENT_SCHEMA = pa.schema(
    [
        pa.field("client_id", pa.string(), nullable=False),
        pa.field("contract", pa.string(), nullable=False),
        pa.field("seats", pa.int32(), nullable=False),
    ]
)

# Median resolution time in hours per priority, and factor per ticket type (synthetic values).
MEDIAN_HOURS = {"P1": 2.0, "P2": 6.0, "P3": 24.0, "P4": 72.0}
TYPE_FACTOR = {"incident": 1.0, "service_request": 1.5, "information": 0.5}
RESOLUTION_SIGMA = 0.8  # spread of the log-normal draw
OPEN_SHARE = 0.03  # tickets without resolution date (still open)
ROW_GROUP_SIZE = 10_000  # rows per Parquet row group: min/max statistics then skip groups


class HistoryError(Exception):
    """Invalid options or a destination that must not be overwritten."""


@dataclass
class HistoryReport:
    """Counters of a build (no ticket text)."""

    seed: int
    start: str
    end: str
    tickets_requested: int
    compression: str
    growth: float
    tickets_written: int = 0
    open_tickets: int = 0
    duplicate_ids: int = 0
    months: dict[str, dict[str, Any]] = field(default_factory=dict)
    bytes_total: int = 0
    duration_seconds: float = 0.0
    rss_peak_mb: float | None = None


# --------------------------------------------------------------------------- planning


def month_ranges(start: date, end: date) -> list[tuple[str, date, int]]:
    """Months covered by ``start``..``end`` (both included): (label, first day, number of days)."""
    if end < start:
        raise HistoryError("--end must not be before --start")
    ranges: list[tuple[str, date, int]] = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        first = max(start, date(year, month, 1))
        last = min(end, date(year, month, calendar.monthrange(year, month)[1]))
        ranges.append((f"{year:04d}-{month:02d}", first, (last - first).days + 1))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return ranges


def allocate(total: int, weights: list[float]) -> list[int]:
    """Split ``total`` in whole numbers proportional to ``weights`` (largest remainder)."""
    scale = sum(weights)
    exact = [total * w / scale for w in weights]
    counts = [math.floor(x) for x in exact]
    by_remainder = sorted(range(len(weights)), key=lambda i: exact[i] - counts[i], reverse=True)
    for i in by_remainder[: total - sum(counts)]:
        counts[i] += 1
    return counts


def plan_months(
    start: date, end: date, total: int, growth: float
) -> list[tuple[str, date, int, int]]:
    """(month, first day, days, tickets): volume proportional to days, +``growth`` per month."""
    ranges = month_ranges(start, end)
    weights = [days * (1 + growth) ** index for index, (_, _, days) in enumerate(ranges)]
    counts = allocate(total, weights)
    return [(label, first, days, n) for (label, first, days), n in zip(ranges, counts, strict=True)]


# --------------------------------------------------------------------------- one batch


def _resolution_hours(rng: random.Random, priority: str, ticket_type: str) -> float:
    median = MEDIAN_HOURS[priority] * TYPE_FACTOR[ticket_type]
    return rng.lognormvariate(math.log(median), RESOLUTION_SIGMA)


def _utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def generate_month(
    cfg: dict[str, Any],
    taxonomy: Taxonomy,
    clients: list,
    *,
    seed: int,
    month: str,
    first_day: date,
    days: int,
    count: int,
    first_number: int,
) -> pa.Table:
    """Generate the tickets of one month as an Arrow table (ids start at ``first_number``)."""
    month_cfg = {**cfg, "start_date": first_day.isoformat(), "period_days": days}
    # Another seed per month: otherwise every month would repeat the same draws.
    month_seed = int(hashlib.sha256(f"{seed}:{month}".encode()).hexdigest()[:8], 16)
    tickets = generate_tickets(month_cfg, taxonomy, count, month_seed, clients, id_prefix="TMP")
    rng = random.Random(f"{seed}:{month}:resolution")
    columns: dict[str, list[Any]] = {field.name: [] for field in SCHEMA}
    for offset, ticket in enumerate(tickets):
        created = _utc(ticket["created_at"])
        resolved = None
        if rng.random() >= OPEN_SHARE:
            hours = _resolution_hours(rng, ticket["priority"], ticket["type"])
            resolved = created + timedelta(seconds=round(hours * 3600))
        columns["id"].append(f"{ID_PREFIX}-{first_number + offset:07d}")
        columns["created_at"].append(created)
        columns["resolved_at"].append(resolved)
        columns["client_id"].append(ticket["client_id"])
        columns["channel"].append(ticket["source"])
        columns["category"].append(ticket["category"])
        columns["type"].append(ticket["type"])
        columns["priority"].append(ticket["priority"])
        columns["team"].append(ticket["team"])
        columns["status"].append("open" if resolved is None else "resolved")
        columns["priority_escalation"].append(bool(ticket["priority_escalation"]))
        columns["subject"].append(apply_convention(ticket["subject"], fictitious=True))
        columns["body"].append(apply_convention(ticket["body"], fictitious=True))
    return pa.table(columns, schema=SCHEMA)


def clients_table(seed: int, count: int) -> pa.Table:
    """Small reference table of the clients (contract level, number of seats), deterministic."""
    rng = random.Random(f"{seed}:client-contracts")
    ids = [f"C{index:03d}" for index in range(1, count + 1)]
    contracts = rng.choices(list(CONTRACTS), weights=list(CONTRACTS.values()), k=count)
    seats = [rng.randint(5, 80) for _ in ids]
    return pa.table({"client_id": ids, "contract": contracts, "seats": seats}, schema=CLIENT_SCHEMA)


def table_digest(table: pa.Table) -> str:
    """SHA-256 of the ids and texts of a batch: proves two builds gave the same rows."""
    digest = hashlib.sha256()
    for name in ("id", "created_at", "category", "priority", "subject", "body"):
        for value in table.column(name).to_pylist():
            digest.update(str(value).encode())
            digest.update(b"\x1f")
    return digest.hexdigest()


# --------------------------------------------------------------------------- whole build


def _rss_mb() -> float | None:
    try:
        import psutil
    except ImportError:
        return None
    return round(psutil.Process().memory_info().rss / 1024 / 1024, 1)


def _prepare_output(output: Path, overwrite: bool) -> Path:
    tickets_dir = output / "tickets"
    if tickets_dir.exists() and any(tickets_dir.iterdir()):
        if not overwrite:
            raise HistoryError(f"{tickets_dir} n'est pas vide : relancer avec --overwrite")
        for child in tickets_dir.iterdir():
            if child.is_dir() and child.name.startswith(f"{PARTITION_COLUMN}="):
                shutil.rmtree(child)
            else:
                raise HistoryError(f"fichier inattendu dans {tickets_dir} : {child.name}")
    tickets_dir.mkdir(parents=True, exist_ok=True)
    return tickets_dir


def build_history(
    output: str | Path = DEFAULT_OUTPUT,
    *,
    seed: int = 42,
    tickets: int = 500_000,
    start: date = date(2023, 12, 1),
    end: date = date(2026, 11, 30),
    compression: str = "zstd",
    growth: float = 0.01,
    overwrite: bool = False,
    config_path: str | Path = DEFAULT_CONFIG_PATH,
    on_month: Callable[[str, dict[str, Any]], None] | None = None,
) -> HistoryReport:
    """Write the history month by month and return the counters. Never keeps more than a month."""
    if tickets < 1:
        raise HistoryError("--tickets doit être positif")
    if compression not in COMPRESSIONS:
        raise HistoryError(f"compression inconnue : {compression} (parmi {COMPRESSIONS})")
    output = Path(output)
    began = time.perf_counter()
    cfg = load_config(config_path)
    taxonomy = load_taxonomy()
    validate_config(cfg, taxonomy)
    plan = plan_months(start, end, tickets, growth)
    tickets_dir = _prepare_output(output, overwrite)

    clients = build_clients(
        random.Random(f"{seed}:clients"),
        cfg["clients"]["count"],
        cfg["clients"]["users_per_client"],
    )
    (output / "clients").mkdir(parents=True, exist_ok=True)
    pq.write_table(
        clients_table(seed, len(clients)),
        output / "clients" / "clients.parquet",
        compression="zstd",
    )

    report = HistoryReport(
        seed=seed,
        start=start.isoformat(),
        end=end.isoformat(),
        tickets_requested=tickets,
        compression=compression,
        growth=growth,
    )
    codec = None if compression == "none" else compression
    next_number = 1
    distinct_ids = 0
    rss_values: list[float] = []
    for month, first_day, days, count in plan:
        if count == 0:
            continue
        month_started = time.perf_counter()
        table = generate_month(
            cfg,
            taxonomy,
            clients,
            seed=seed,
            month=month,
            first_day=first_day,
            days=days,
            count=count,
            first_number=next_number,
        )
        partition = tickets_dir / f"{PARTITION_COLUMN}={month}"
        partition.mkdir(parents=True, exist_ok=True)
        file = partition / "part-0.parquet"
        pq.write_table(table, file, compression=codec, row_group_size=ROW_GROUP_SIZE)
        open_count = table.column("resolved_at").null_count
        info = {
            "rows": table.num_rows,
            "bytes": file.stat().st_size,
            "open_tickets": open_count,
            "seconds": round(time.perf_counter() - month_started, 2),
            "sha256": table_digest(table),
        }
        report.months[month] = info
        report.tickets_written += table.num_rows
        report.open_tickets += open_count
        report.bytes_total += info["bytes"]
        distinct_ids += len(set(table.column("id").to_pylist()))
        next_number += table.num_rows
        if (rss := _rss_mb()) is not None:
            rss_values.append(rss)
        if on_month:
            on_month(month, info)
        del table  # the batch is released before the next month
    report.duplicate_ids = report.tickets_written - distinct_ids
    report.rss_peak_mb = max(rss_values) if rss_values else None
    report.duration_seconds = round(time.perf_counter() - began, 2)
    (output / "history_report.json").write_text(
        json.dumps(asdict(report), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return report
