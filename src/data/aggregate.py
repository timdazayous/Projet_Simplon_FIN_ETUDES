"""Aggregate the sources into one raw dataset of tickets and alerts (Issue #71, competence C3).

Steps of :func:`run_aggregation`: initialise (list the inputs, count the missing ones), load the
product reference (endoflife.date, CERT-FR, known Windows problems), read each ticket source in
priority order and, for each record, clean it, mask it, drop duplicates, find the products it
cites and attach their end of support, recent advisories and known problems; write
``tickets.parquet`` and ``products.parquet``; save a counters-only report.

Everything that is dropped or changed is counted **by reason** in the report. No text of a ticket
is ever logged or written to the report: counters, identifiers of rules and class names only.

Order of the sources (the first one wins when two records hold the same text): GLPI (a real
ticketing system), public datasets (real texts, translated), generator (tickets, then
alerts), big data
history. See ``docs/donnees/agregation.md`` for the reasons.
"""

from __future__ import annotations

import bisect
import hashlib
import json
import logging
import re
import secrets
import time
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.dataset as pa_dataset
import pyarrow.parquet as pq
import yaml

from src.data.label_mapping import LabelMapping, load_mapping
from src.data.pseudonymize import Pseudonymizer
from src.data.tags import apply_convention, leftover_tags
from src.data.taxonomy import Taxonomy, load_taxonomy

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = ROOT / "data"
DEFAULT_OUTPUT_DIR = ROOT / "data" / "processed" / "aggregated"
DEFAULT_ALIASES_PATH = ROOT / "config" / "product_aliases.yaml"
DEFAULT_EOL_CONFIG_PATH = ROOT / "config" / "eol_products.yaml"

logger = logging.getLogger("aggregate")

# Exit codes of scripts/aggregate.py
EXIT_OK = 0
EXIT_MISSING_SOURCES = 1  # finished, but some inputs are absent (tolerated without --require-all)
EXIT_CONFIG = 2  # invalid option or configuration
EXIT_NO_DATA = 3  # no ticket source at all, or nothing left to write
EXIT_REQUIRED = 4  # --require-all and a type of source is missing: nothing is written
EXIT_WRITE = 5  # the output cannot be written

BATCH_SIZE = 20_000  # rows per Parquet batch: memory stays flat whatever the history size
FIRST_YEAR, LAST_YEAR = 2000, 2100  # dates outside are placeholders or corruption
LANGUAGE_PATTERN = re.compile(r"^[a-z]{2}$")

TICKET_SCHEMA = pa.schema(
    [
        pa.field("id", pa.string(), nullable=False),
        pa.field("source", pa.string(), nullable=False),
        pa.field("origin_id", pa.string(), nullable=False),
        pa.field("kind", pa.string(), nullable=False),  # ticket | alert
        pa.field("created_at", pa.timestamp("us", tz="UTC")),  # null: public datasets have none
        pa.field("channel", pa.string()),
        pa.field("subject", pa.string(), nullable=False),
        pa.field("body", pa.string(), nullable=False),
        pa.field("language_source", pa.string()),
        pa.field("category", pa.string()),
        pa.field("type", pa.string()),
        pa.field("priority", pa.string()),
        pa.field("team", pa.string()),
        pa.field("label_origin", pa.string()),
        pa.field(
            "products",
            pa.list_(pa.struct([("product", pa.string()), ("version", pa.string())])),
            nullable=False,
        ),
        pa.field(
            "product_eol",
            pa.list_(
                pa.struct(
                    [
                        ("product", pa.string()),
                        ("version", pa.string()),
                        ("end_of_support", pa.string()),
                        ("eol_reached", pa.bool_()),
                    ]
                )
            ),
            nullable=False,
        ),
        pa.field("security_advisories", pa.list_(pa.string()), nullable=False),
        pa.field("known_issues", pa.list_(pa.string()), nullable=False),
        # Optional fields (Issue #82), filled when the source provides them, null otherwise.
        # They are copied as the source gives them: the mapping to the database (client, status
        # list) is done by the import, see IMPORT.md.
        pa.field(
            "client_ref", pa.string()
        ),  # C001..C060 (history, generator) or entity name (GLPI)
        pa.field("status", pa.string()),  # history: open | resolved; GLPI: status number as text
        pa.field("resolved_at", pa.timestamp("us", tz="UTC")),  # null: open or unknown
    ]
)
PRODUCT_SCHEMA = pa.schema(
    [
        pa.field("record_type", pa.string(), nullable=False),  # eol | advisory | known_issue
        pa.field("product", pa.string(), nullable=False),
        pa.field("version", pa.string()),
        pa.field("label", pa.string()),
        pa.field("reference", pa.string()),
        pa.field("title", pa.string()),
        pa.field("date", pa.string()),
        pa.field("end_of_support", pa.string()),
        pa.field("status", pa.string()),
        pa.field("url", pa.string()),
        pa.field("source", pa.string(), nullable=False),
    ]
)


class AggregationError(Exception):
    """Invalid configuration or unreadable reference input; ``exit_code`` for the script."""

    exit_code = EXIT_CONFIG


# --------------------------------------------------------------------------- the sources


@dataclass(frozen=True)
class SourceSpec:
    """One input of the aggregation: where it is, how it is treated."""

    name: str  # key of the report
    source_type: str  # file | api | database | scraping | bigdata (the five of the specification)
    ensemble: str  # tickets | products
    relative_path: str  # under <data dir>/raw
    output_source: str = ""  # value of the ``source`` column (tickets only)
    kind: str = "ticket"
    date_required: bool = True
    fictitious: bool = False  # the generator writes fictitious data in clear: tag it
    detect_names: bool = False  # run the name detector (texts of real origin)
    label_origin: str | None = None
    mapping_key: str | None = None  # entry of config/public_label_mapping.yaml
    report_file: str | None = None  # execution report next to the data (Issue #73), if any


# Priority order: the first source keeps a text that several sources hold.
TICKET_SOURCES: tuple[SourceSpec, ...] = (
    SourceSpec(
        "glpi",
        "database",
        "tickets",
        "glpi/tickets.jsonl",
        output_source="glpi",
        detect_names=True,
        label_origin="glpi_input",
    ),
    SourceSpec(
        "public_customer_support",
        "file",
        "tickets",
        "public/customer_support_fr.jsonl",
        output_source="public",
        date_required=False,
        detect_names=True,
        mapping_key="customer_support",
    ),
    SourceSpec(
        "public_it_support",
        "file",
        "tickets",
        "public/it_support_fr.jsonl",
        output_source="public",
        date_required=False,
        detect_names=True,
        mapping_key="it_support",
    ),
    SourceSpec(
        "public_support_urgency",
        "file",
        "tickets",
        "public/support_urgency_fr.jsonl",
        output_source="public",
        date_required=False,
        detect_names=True,
        mapping_key="support_urgency",
    ),
    SourceSpec(
        "synthetic_tickets",
        "generator",
        "tickets",
        "synthetic_tickets.jsonl",
        output_source="generator",
        fictitious=True,
        label_origin="generator",
    ),
    SourceSpec(
        "synthetic_alerts",
        "generator",
        "tickets",
        "synthetic_alerts.jsonl",
        output_source="generator",
        kind="alert",
        fictitious=True,
        label_origin="generator",
    ),
    SourceSpec(
        "bigdata",
        "bigdata",
        "tickets",
        "bigdata/tickets",
        output_source="bigdata",
        label_origin="generator",
    ),
)
REFERENCE_SOURCES: tuple[SourceSpec, ...] = (
    SourceSpec("eol", "api", "products", "eol/products.jsonl", report_file="report.json"),
    SourceSpec("certfr", "api", "products", "certfr/avis.jsonl", report_file="report.json"),
    SourceSpec(
        "windows_known_issues",
        "scraping",
        "products",
        "windows_known_issues/issues.jsonl",
        report_file="report.json",
    ),
)
# The five types of sources of the specification (the generator is an extra, never required).
REQUIRED_TYPES = ("file", "api", "database", "scraping", "bigdata")


@dataclass
class SourceReport:
    """Counters of one input (no text)."""

    source_type: str = ""
    path: str = ""
    status: str = "absent"  # read | absent | empty
    # Status written by the extraction script when it did not finish well (Issue #73): the file
    # is then treated as absent. ``None`` when the source has no report or no failure.
    failed_status: str | None = None
    read: int = 0
    kept: int = 0
    discarded: dict[str, int] = field(default_factory=dict)  # by reason
    normalized: dict[str, int] = field(default_factory=dict)  # records changed, by rule
    labels: dict[str, int] = field(default_factory=dict)  # labels emptied or derived, by reason
    masked: dict[str, int] = field(default_factory=dict)  # items hidden, by kind
    non_convention_tag_texts: int = 0  # texts with a tag outside the convention (to review)


@dataclass
class AggregationReport:
    as_of: str = ""
    require_all: bool = False
    limit: int | None = None
    names: str = "full"
    sources: dict[str, SourceReport] = field(default_factory=dict)
    missing_sources: list[str] = field(default_factory=list)
    failed_sources: dict[str, str] = field(default_factory=dict)  # name -> status of the report
    missing_types: list[str] = field(default_factory=list)
    tickets_read: int = 0
    tickets_written: int = 0
    discarded_by_reason: dict[str, int] = field(default_factory=dict)
    kept_by_source: dict[str, int] = field(default_factory=dict)
    kept_by_kind: dict[str, int] = field(default_factory=dict)
    products: dict[str, Any] = field(default_factory=dict)
    product_rows_written: int = 0
    duration_seconds: float = 0.0
    error: str | None = None  # exception class name only
    exit_code_value: int = EXIT_OK

    def exit_code(self) -> int:
        return self.exit_code_value


# --------------------------------------------------------------------------- text cleaning

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_BLANK_RUN = re.compile(r"[ \t]+")


def normalize_text(value: Any) -> tuple[str, list[str]]:
    """UTF-8 text with ``\\n`` line breaks and no control characters, plus the rules applied.

    A rule is reported only when it changed something, so the report counts real corrections.
    """
    if not isinstance(value, str):
        return "", []
    rules: list[str] = []
    text = value
    if "\r" in text:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        rules.append("newlines_normalized")
    if _CONTROL.search(text):
        text = _CONTROL.sub("", text)
        rules.append("control_chars_removed")
    composed = unicodedata.normalize("NFC", text)
    if composed != text:
        text = composed
        rules.append("unicode_nfc")
    if "�" in text:
        rules.append("replacement_char_found")  # information only: the text is kept
    return text.strip(), rules


def dedup_key(subject: str, body: str) -> bytes:
    """Hash of the normalised text: lower case, runs of blanks collapsed, everything else kept."""
    text = f"{subject}\n{body}".lower()
    text = "\n".join(_BLANK_RUN.sub(" ", line).strip() for line in text.splitlines())
    return hashlib.blake2b(text.strip().encode("utf-8"), digest_size=16).digest()


def parse_date(value: Any) -> tuple[datetime | None, str]:
    """Convert a date to an aware UTC datetime. Second item: ``ok`` or the reason it failed.

    Reasons: ``missing``, ``invalid_date`` (unreadable) and ``date_out_of_range``. A naive date is
    taken as UTC (the generator writes UTC without offset) and counted under ``naive`` ;
    a date with an offset is converted and counted under ``converted``.
    """
    if value is None or (isinstance(value, str) and not value.strip()):
        return None, "missing"
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.strip())
        except ValueError:
            return None, "invalid_date"
    else:
        return None, "invalid_date"
    status = "ok"
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
        status = "naive"
    elif parsed.utcoffset() != timedelta(0):
        status = "converted"
    parsed = parsed.astimezone(UTC)
    if not FIRST_YEAR <= parsed.year <= LAST_YEAR:
        return None, "date_out_of_range"
    return parsed, status


# --------------------------------------------------------------------------- masking (GDPR)


class TextMasker:
    """Last barrier before writing: tags the fictitious data, then masks what is still in clear.

    The aggregate holds no pseudonym (no requester identifier is kept), so no secret key is
    needed: the masking only replaces values by fixed placeholders. The ``Pseudonymizer`` is
    built with a throw-away random key that is never used and never stored.
    """

    def __init__(self, name_detector: Callable[[str], list[tuple[int, int]]] | None = None):
        throw_away_key = secrets.token_hex(32)
        self._plain = Pseudonymizer(throw_away_key)
        self._with_names = Pseudonymizer(throw_away_key, name_detector=name_detector)

    def clean(self, text: str, spec: SourceSpec, masked: Counter) -> str:
        if not text:
            return text
        text = apply_convention(text, fictitious=spec.fictitious)
        masker = self._with_names if spec.detect_names else self._plain
        result = masker.mask_text(text)
        masked.update(result.counts)
        return result.text


# --------------------------------------------------------------------------- product reference


def fold(text: str) -> str:
    """Lower case without accents, to compare names."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def _iso_date(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


@dataclass(frozen=True)
class Mention:
    """A product found in a text, with the end of support of its version when known."""

    product: str
    version: str | None
    end_of_support: date | None = None
    maintained: bool | None = None

    def eol_reached(self, at: date) -> bool | None:
        if self.end_of_support is not None:
            return at > self.end_of_support
        return False if self.maintained else None


@dataclass
class ProductConfig:
    advisory_window_days: int
    max_links: int
    aliases: dict[str, list[str]]  # product -> extra written forms
    certfr: dict[str, list[str]]  # product -> product_slug values of the CERT-FR
    # product -> beginnings of a system description, used only when its product_slug is empty
    certfr_description: dict[str, list[str]] = field(default_factory=dict)


def _words(text: str) -> list[str]:
    """Folded words of a name; spaces, ``-`` and ``_`` separate them."""
    return [word for word in re.split(r"[\s_-]+", fold(text)) if word]


def _words_pattern(text: str) -> str:
    return r"[\s_-]+".join(re.escape(word) for word in _words(text))


def _description_patterns(value: Any) -> list[str]:
    """The ``certfr_description`` of one product, refused when too general.

    A single word (``exchange``, ``office``, ``windows``) or an empty text would attach the
    advisories of other products, so at least two words are required.
    """
    if not isinstance(value, list):
        raise ValueError("certfr_description doit être une liste")
    for pattern in value:
        if not isinstance(pattern, str) or len(_words(pattern)) < 2:
            raise ValueError(f"motif certfr_description trop général : {pattern!r}")
    return value


def load_product_config(path: str | Path = DEFAULT_ALIASES_PATH) -> ProductConfig:
    """Read ``config/product_aliases.yaml`` and fail early on a wrong shape."""
    try:
        with open(path, encoding="utf-8") as handle:
            raw = yaml.safe_load(handle)
        products = raw["products"]
        config = ProductConfig(
            advisory_window_days=int(raw["advisory_window_days"]),
            max_links=int(raw["max_links_per_ticket"]),
            aliases={
                k: [str(a) for a in (v or {}).get("aliases", [])] for k, v in products.items()
            },
            certfr={k: [str(s) for s in (v or {}).get("certfr", [])] for k, v in products.items()},
            certfr_description={
                k: _description_patterns((v or {}).get("certfr_description", []))
                for k, v in products.items()
            },
        )
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as error:
        raise AggregationError(f"configuration des produits invalide : {error}") from error
    if config.advisory_window_days < 1 or config.max_links < 1:
        raise AggregationError("advisory_window_days et max_links_per_ticket doivent être positifs")
    return config


_VERSION_AFTER_NAME = re.compile(r"\s*(?:version\s+|v\s?)?(\d{1,4}(?:\.\d{1,3}){0,2})(?![\d])")


class ProductIndex:
    """Finds the products cited in a text and attaches their reference data.

    Built from the three reference sources (any of which may be empty): the versions of
    endoflife.date give the names and the end of support, the CERT-FR advisories give the recent
    security notices, the known Windows problems give the open problems.
    """

    def __init__(
        self,
        config: ProductConfig,
        eol_rows: Iterable[dict[str, Any]] = (),
        advisories: Iterable[dict[str, Any]] = (),
        issues: Iterable[dict[str, Any]] = (),
    ) -> None:
        self.config = config
        self.eol_rows = [r for r in eol_rows if r.get("product") and r.get("version") is not None]
        self._versions: dict[str, list[dict[str, Any]]] = defaultdict(list)
        labels: dict[str, str] = {}
        for row in self.eol_rows:
            self._versions[row["product"]].append(row)
            labels.setdefault(row["product"], str(row.get("product_label") or ""))
        self.products = sorted(set(config.aliases) | set(self._versions))

        names: dict[str, str] = {}  # folded written form -> product
        for product in self.products:
            forms = [product.replace("-", " "), product, *config.aliases.get(product, [])]
            label = fold(labels.get(product, ""))
            if label:
                forms.append(label)
                forms.append(re.sub(r"^microsoft\s+", "", label))
            for form in forms:
                form = re.sub(r"[\s_-]+", " ", fold(form)).strip()
                if len(form) >= 3:
                    names.setdefault(form, product)
        self._names = names
        parts = [_words_pattern(name) for name in sorted(names, key=lambda n: (-len(n), n))]
        self._pattern = (
            re.compile(r"(?<![a-z0-9])(?:" + "|".join(parts) + r")(?![a-z0-9])") if parts else None
        )

        self._advisories: dict[str, list[tuple[date, str]]] = defaultdict(list)
        self._advisory_rows: list[dict[str, Any]] = []
        slug_to_products: dict[str, list[str]] = defaultdict(list)
        for product, slugs in config.certfr.items():
            for slug in slugs:
                slug_to_products[slug].append(product)
        description_patterns = {
            product: re.compile(
                "(?:" + "|".join(_words_pattern(p) for p in patterns) + ")(?![a-z0-9])"
            )
            for product, patterns in config.certfr_description.items()
            if patterns
        }
        # Unit: one (advisory, product) pair, counted once, the slug taking precedence.
        self.advisory_by_slug = 0
        self.advisory_by_description = 0
        self.advisories_total = 0
        for advisory in advisories:
            self.advisories_total += 1
            published = _iso_date(advisory.get("first_version_date"))
            reference = advisory.get("reference")
            if published is None or not reference:
                continue
            by_slug: set[str] = set()
            by_description: set[str] = set()
            for system in advisory.get("affected_systems") or []:
                slug = system.get("product_slug")
                if slug:
                    by_slug.update(slug_to_products.get(slug, []))
                    continue
                description = fold(str(system.get("description") or "")).strip()
                by_description.update(
                    product
                    for product, pattern in description_patterns.items()
                    if pattern.match(description)  # match: at the start of the description only
                )
            by_description -= by_slug
            self.advisory_by_slug += len(by_slug)
            self.advisory_by_description += len(by_description)
            for product in sorted(by_slug | by_description):
                self._advisories[product].append((published, reference))
                self._advisory_rows.append(
                    {
                        "record_type": "advisory",
                        "product": product,
                        "reference": reference,
                        "title": advisory.get("title"),
                        "date": published.isoformat(),
                        "url": advisory.get("url"),
                        "source": "cert.ssi.gouv.fr",
                    }
                )
        for product in self._advisories:
            self._advisories[product].sort()

        self._issues: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
        self._issue_rows: list[dict[str, Any]] = []
        for issue in issues:
            if issue.get("status") not in ("open", "mitigated"):
                continue  # a resolved problem is no longer a known issue
            label = issue.get("windows_version") or ""
            product = "windows-server" if fold(label).startswith("windows server") else "windows"
            self._issue_rows.append(
                {
                    "record_type": "known_issue",
                    "product": product,
                    "version": label,
                    "reference": issue.get("id"),
                    "title": issue.get("title"),
                    "date": str(issue.get("last_updated_at") or "")[:10] or None,
                    "status": issue.get("status"),
                    "url": issue.get("url"),
                    "source": "learn.microsoft.com",
                }
            )
            self._issues[(product, fold(label))].append(
                (str(issue.get("last_updated_at") or ""), str(issue.get("id")))
            )

    # -- detection

    def _resolve(self, product: str, token: str) -> list[dict[str, Any]]:
        """Versions of endoflife.date that ``token`` (``22.04``, ``11``, ``2019``) designates."""
        rows = self._versions.get(product, [])
        parts = token.split(".")
        for size in range(len(parts), 0, -1):
            wanted = ".".join(parts[:size])
            found = [
                r
                for r in rows
                if str(r["version"]) == wanted
                or str(r["version"]).startswith((f"{wanted}-", f"{wanted}."))
                or str(r.get("version_label") or "").split(" ")[0] == wanted
            ]
            if found:
                return found
        return []

    def detect(self, text: str) -> tuple[list[Mention], Counter]:
        """Products cited in ``text`` (each product and version once) and counters."""
        counters: Counter = Counter()
        if self._pattern is None or not text:
            return [], counters
        folded = fold(text)
        mentions: dict[tuple[str, str | None], Mention] = {}
        for match in self._pattern.finditer(folded):
            product = self._names[re.sub(r"[\s_-]+", " ", match.group(0))]
            version_match = _VERSION_AFTER_NAME.match(folded, match.end())
            version: str | None = None
            end: date | None = None
            maintained: bool | None = None
            if version_match:
                candidates = self._resolve(product, version_match.group(1))
                if candidates:
                    version = version_match.group(1)
                    ends = [
                        d
                        for c in candidates
                        if (
                            d := _iso_date(
                                c.get("security_support_end") or c.get("active_support_end")
                            )
                        )
                    ]
                    end = max(ends) if ends else None
                    maintained = any(bool(c.get("is_maintained")) for c in candidates)
                else:
                    counters["version_unresolved"] += 1
            mentions.setdefault((product, version), Mention(product, version, end, maintained))
        # "windows 11" also gives ("windows", None) when the name appears alone elsewhere:
        # keep the unversioned mention only when no versioned one exists for the product.
        versioned = {p for (p, v) in mentions if v is not None}
        result = [
            m
            for (p, v), m in sorted(mentions.items(), key=_mention_order)
            if v or p not in versioned
        ]
        return result, counters

    # -- attachment

    def advisories_for(self, mention: Mention, at: date) -> list[str]:
        entries = self._advisories.get(mention.product, [])
        start = at - timedelta(days=self.config.advisory_window_days)
        low = bisect.bisect_left(entries, (start, ""))
        high = bisect.bisect_right(entries, (at, "￿"))
        recent = entries[low:high]
        return [ref for _, ref in reversed(recent)][: self.config.max_links]

    def known_issues_for(self, mention: Mention) -> list[str]:
        if mention.version is None:
            return []  # without a version, every problem of the product would match
        name = "windows server" if mention.product == "windows-server" else "windows"
        wanted = f"{name} {mention.version}"
        found: list[tuple[str, str]] = []
        for (product, label), entries in self._issues.items():
            if product == mention.product and (label == wanted or label.startswith(f"{wanted},")):
                found.extend(entries)
        return [ref for _, ref in sorted(found, reverse=True)][: self.config.max_links]

    # -- the reference table

    def product_rows(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for row in self.eol_rows:
            end = _iso_date(row.get("security_support_end") or row.get("active_support_end"))
            rows.append(
                {
                    "record_type": "eol",
                    "product": row["product"],
                    "version": str(row["version"]),
                    "label": row.get("version_label"),
                    "date": row.get("release_date"),
                    "end_of_support": end.isoformat() if end else None,
                    "status": "maintained" if row.get("is_maintained") else "unmaintained",
                    "source": "endoflife.date",
                }
            )
        rows.extend(self._advisory_rows)
        rows.extend(self._issue_rows)
        return sorted(rows, key=_row_order)


def _mention_order(item: tuple[tuple[str, str | None], Mention]) -> tuple[str, str]:
    (product, version), _ = item
    return product, version or ""


# --------------------------------------------------------------------------- reading the inputs


def iter_jsonl(path: Path, report: SourceReport, limit: int | None = None) -> Iterator[dict]:
    """Records of a JSON Lines file, one at a time. Bad lines are counted, never raised.

    A line that is not valid UTF-8, not valid JSON or not a JSON object is dropped with its reason.
    A last line cut in the middle (a file still being written) falls in ``invalid_json``.
    """
    with path.open("rb") as handle:
        for raw in handle:
            if limit is not None and report.read >= limit:
                return
            if not raw.strip():
                continue
            report.read += 1
            try:
                record = json.loads(raw.decode("utf-8"))
            except UnicodeDecodeError:
                _count(report.discarded, "invalid_encoding")
                continue
            except ValueError:
                _count(report.discarded, "invalid_json")
                continue
            if not isinstance(record, dict):
                _count(report.discarded, "invalid_json")
                continue
            yield record


def _count(counter: dict[str, int], key: str, number: int = 1) -> None:
    counter[key] = counter.get(key, 0) + number


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _optional_text(value: Any) -> str | None:
    """Text of a scalar (a status number becomes ``"1"``), ``None`` when the source has none."""
    if value is None or value == "":
        return None
    return str(value).strip() or None


def candidate_glpi(record: dict, spec: SourceSpec) -> dict[str, Any]:
    return {
        "id": record.get("id"),
        "origin_id": record.get("origin_id"),
        "created_at": record.get("created_at"),
        "channel": record.get("channel"),
        "subject": record.get("subject"),
        "body": record.get("body"),
        "language_source": record.get("language_source"),
        "category": record.get("category"),
        "type": record.get("type"),
        "priority": record.get("priority"),
        "team": record.get("team"),
        "label_origin": record.get("label_origin") or spec.label_origin,
        "client_ref": record.get("client"),
        "status": _optional_text(record.get("glpi_status")),
    }


def candidate_synthetic_ticket(record: dict, spec: SourceSpec) -> dict[str, Any]:
    return {
        "id": record.get("id"),
        "origin_id": record.get("id"),
        "created_at": record.get("created_at"),
        "channel": record.get("source"),
        "subject": record.get("subject"),
        "body": record.get("body"),
        "language_source": record.get("language"),
        "category": record.get("category"),
        "type": record.get("type"),
        "priority": record.get("priority"),
        "team": record.get("team"),
        "label_origin": spec.label_origin,
        "client_ref": record.get("client_id"),
    }


def candidate_synthetic_alert(record: dict, spec: SourceSpec) -> dict[str, Any]:
    candidate = candidate_synthetic_ticket(record, spec)
    candidate["language_source"] = None  # tool notifications: no language is declared
    return candidate


def candidate_bigdata(record: dict, spec: SourceSpec) -> dict[str, Any]:
    return {
        "id": record.get("id"),
        "origin_id": record.get("origin_id") or record.get("id"),
        "created_at": record.get("created_at"),
        "channel": record.get("channel"),
        "subject": record.get("subject"),
        "body": record.get("body"),
        "language_source": record.get("language_source"),
        "category": record.get("category"),
        "type": record.get("type"),
        "priority": record.get("priority"),
        "team": record.get("team"),
        "label_origin": record.get("label_origin") or spec.label_origin,
        "client_ref": record.get("client_id"),
        "status": _optional_text(record.get("status")),
        "resolved_at": record.get("resolved_at"),
    }


def candidate_public(record: dict, spec: SourceSpec, mapping: LabelMapping) -> dict[str, Any]:
    """Public ticket: translated text, labels recomputed from the mapping rules (as the corpus)."""
    proposal = mapping.propose(
        spec.mapping_key or "",
        record.get("original_labels") or {},
        _text(record.get("subject")),
        _text(record.get("body")),
    )
    excluded = bool(proposal.exclusion)
    return {
        "id": record.get("id"),
        "origin_id": record.get("origin_id"),
        "created_at": None,
        "channel": None,
        "subject": record.get("subject_fr"),
        "body": record.get("body_fr"),
        "language_source": record.get("language_source"),
        "category": None if excluded else proposal.category,
        "type": None if excluded else proposal.type,
        "priority": None if excluded else proposal.priority,
        "team": None,
        "label_origin": "mapping_rule" if proposal.category and not excluded else None,
        "_label_excluded": excluded,
    }


BIGDATA_COLUMNS = (
    "id",
    "origin_id",
    "created_at",
    "channel",
    "subject",
    "body",
    "language_source",
    "category",
    "type",
    "priority",
    "team",
    "label_origin",
    "client_id",
    "status",
    "resolved_at",
)


def iter_bigdata(path: Path, report: SourceReport, limit: int | None) -> Iterator[dict]:
    """Parquet history read in batches, only the columns of the common schema."""
    dataset = pa_dataset.dataset(path.as_posix(), format="parquet", partitioning=None)
    wanted = [c for c in BIGDATA_COLUMNS if c in dataset.schema.names]
    for batch in dataset.to_batches(columns=wanted, batch_size=BATCH_SIZE):
        for record in batch.to_pylist():
            if limit is not None and report.read >= limit:
                return
            report.read += 1
            yield record


# --------------------------------------------------------------------------- cleaning one record


@dataclass
class Context:
    taxonomy: Taxonomy
    masker: TextMasker
    products: ProductIndex
    as_of: date
    seen_ids: set[str] = field(default_factory=set)
    seen_texts: set[bytes] = field(default_factory=set)
    glpi_external_refs: set[str] = field(default_factory=set)
    product_counters: Counter = field(default_factory=Counter)


def _discard(report: SourceReport, reason: str) -> None:
    _count(report.discarded, reason)


def homogenize_labels(candidate: dict[str, Any], ctx: Context, report: SourceReport) -> dict:
    """Bring channel and labels back to the taxonomy; what does not fit is emptied and counted."""
    taxonomy = ctx.taxonomy
    out: dict[str, str | None] = {}
    vocabularies = {
        "channel": taxonomy.sources,
        "category": taxonomy.categories,
        "type": taxonomy.types,
        "priority": taxonomy.priorities,
        "team": taxonomy.teams,
    }
    for name, vocabulary in vocabularies.items():
        value = candidate.get(name)
        value = value.strip() if isinstance(value, str) else None
        if value and value not in vocabulary:
            _count(report.labels, f"unknown_{name}")
            value = None
        elif not value:
            value = None
        out[name] = value
    if candidate.get("_label_excluded"):
        _count(report.labels, "excluded_by_mapping_rule")
    if out["team"] is None and out["category"] and out["type"] and out["priority"]:
        out["team"] = taxonomy.route_team(out["category"], out["type"], out["priority"])
        _count(report.labels, "team_routed_from_rules")
    for name in ("category", "type", "priority", "team"):
        if out[name] is None:
            _count(report.labels, f"empty_{name}")
    return out


def clean_candidate(
    candidate: dict[str, Any], spec: SourceSpec, ctx: Context, report: SourceReport
) -> dict[str, Any] | None:
    """Return the record of the common schema, or ``None`` after counting why it was dropped."""
    identifier = candidate.get("id")
    if not isinstance(identifier, str) or not identifier.strip():
        identifier = None
    if identifier is None:
        _discard(report, "missing_id")
        return None
    identifier = identifier.strip()
    if spec.name == "synthetic_tickets" and identifier in ctx.glpi_external_refs:
        _discard(report, "injected_copy_in_glpi")  # same ticket, already kept as GLPI-n
        return None

    subject, subject_rules = normalize_text(candidate.get("subject"))
    body, body_rules = normalize_text(candidate.get("body"))
    if not subject and not body:
        _discard(report, "empty_text")
        return None
    for rule in set(subject_rules) | set(body_rules):
        _count(report.normalized, rule)

    created_at, date_status = parse_date(candidate.get("created_at"))
    if date_status == "missing" and not spec.date_required:
        _count(report.normalized, "date_absent_in_source")
    elif created_at is None:
        _discard(report, date_status)
        return None
    elif date_status in ("naive", "converted"):
        _count(
            report.normalized,
            "date_naive_taken_as_utc" if date_status == "naive" else "date_converted_to_utc",
        )

    # GDPR: every text goes through the convention and the masking before anything is stored.
    masked: Counter = Counter()
    subject = ctx.masker.clean(subject, spec, masked)
    body = ctx.masker.clean(body, spec, masked)
    for kind, number in masked.items():
        _count(report.masked, kind, number)
    if leftover_tags(subject) or leftover_tags(body):
        report.non_convention_tag_texts += 1
    if not subject and not body:
        _discard(report, "empty_text")
        return None

    if identifier in ctx.seen_ids:
        _discard(report, "duplicate_id")
        return None
    key = dedup_key(subject, body)
    if key in ctx.seen_texts:
        _discard(report, "duplicate_text")
        return None
    ctx.seen_ids.add(identifier)
    ctx.seen_texts.add(key)

    # Optional fields: an unreadable resolution date becomes null (counted, never fatal)
    resolved_at = None
    if candidate.get("resolved_at") is not None:
        resolved_at, resolved_status = parse_date(candidate.get("resolved_at"))
        if resolved_at is None:
            _count(report.normalized, f"resolved_at_{resolved_status}")

    language = candidate.get("language_source")
    language = language.strip().lower() if isinstance(language, str) else None
    if language and not LANGUAGE_PATTERN.match(language):
        _count(report.labels, "unknown_language")
        language = None

    labels = homogenize_labels(candidate, ctx, report)

    mentions, counters = ctx.products.detect(f"{subject}\n{body}")
    ctx.product_counters.update(counters)
    at = created_at.date() if created_at else ctx.as_of
    products, product_eol, advisories, issues = [], [], [], []
    for mention in mentions:
        products.append({"product": mention.product, "version": mention.version})
        if mention.version is not None:
            end = mention.end_of_support
            product_eol.append(
                {
                    "product": mention.product,
                    "version": mention.version,
                    "end_of_support": end.isoformat() if end else None,
                    "eol_reached": mention.eol_reached(at),
                }
            )
        for reference in ctx.products.advisories_for(mention, at):
            if reference not in advisories:
                advisories.append(reference)
        for reference in ctx.products.known_issues_for(mention):
            if reference not in issues:
                issues.append(reference)
    limit = ctx.products.config.max_links
    return {
        "id": identifier,
        "source": spec.output_source,
        "origin_id": str(candidate.get("origin_id") or identifier),
        "kind": spec.kind,
        "created_at": created_at,
        "channel": labels["channel"],
        "subject": subject,
        "body": body,
        "language_source": language,
        "category": labels["category"],
        "type": labels["type"],
        "priority": labels["priority"],
        "team": labels["team"],
        "label_origin": candidate.get("label_origin") if labels["category"] else None,
        "products": products,
        "product_eol": product_eol,
        "security_advisories": advisories[:limit],
        "known_issues": issues[:limit],
        "client_ref": _optional_text(candidate.get("client_ref")),
        "status": _optional_text(candidate.get("status")),
        "resolved_at": resolved_at,
    }


# --------------------------------------------------------------------------- the run


def _build_detector(names: str) -> Callable[[str], list[tuple[int, int]]]:
    from src.data.name_masking import NerUnavailableError, build_detector

    try:
        return build_detector(use_ner=names == "full")
    except NerUnavailableError as error:
        raise AggregationError(str(error)) from error


def _atomic_write(path: Path, rows: Iterable[list[dict]], schema: pa.Schema) -> int:
    """Write batches of rows through a temporary file, so a failure leaves no half file."""
    temporary = path.with_suffix(path.suffix + ".tmp")
    total = 0
    try:
        with pq.ParquetWriter(temporary, schema, compression="zstd") as writer:
            for batch in rows:
                writer.write_table(pa.Table.from_pylist(batch, schema=schema))
                total += len(batch)
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()
    return total


def run_aggregation(
    data_dir: Path = DEFAULT_DATA_DIR,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    *,
    require_all: bool = False,
    limit: int | None = None,
    names: str = "full",
    as_of: date | None = None,
    taxonomy: Taxonomy | None = None,
    mapping: LabelMapping | None = None,
    product_config: ProductConfig | None = None,
    name_detector: Callable[[str], list[tuple[int, int]]] | None = None,
) -> AggregationReport:
    """Aggregate the sources found under ``data_dir/raw`` into ``output_dir`` (never raises)."""
    began = time.perf_counter()
    report = AggregationReport(
        as_of=(as_of or date.today()).isoformat(), require_all=require_all, limit=limit, names=names
    )
    try:
        _run(data_dir, output_dir, report, taxonomy, mapping, product_config, name_detector)
    except AggregationError as error:
        report.error = type(error).__name__
        report.exit_code_value = error.exit_code
        logger.error("%s : %s", type(error).__name__, error)
    except OSError as error:
        report.error = type(error).__name__
        report.exit_code_value = EXIT_WRITE
        logger.error("Lecture ou écriture impossible (%s)", type(error).__name__)
    except Exception as error:  # a bug: the class name only, never record content
        report.error = type(error).__name__
        report.exit_code_value = EXIT_WRITE
        logger.error("Échec de l'agrégation (%s)", type(error).__name__)
    finally:
        report.duration_seconds = round(time.perf_counter() - began, 2)
        _save_report(output_dir, report)
    return report


def extraction_failure(path: Path, spec: SourceSpec) -> str | None:
    """Status of a failed extraction, read in the report next to the data; ``None`` otherwise.

    Every extraction script writes its report even when it stops, and the data file left by a
    stopped run is partial. A report without a ``status`` field, a missing or unreadable report
    keeps the previous behaviour (the file is read). Only the status is read, never other fields.
    """
    if spec.report_file is None:
        return None
    try:
        content = json.loads((path.parent / spec.report_file).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    status = content.get("status") if isinstance(content, dict) else None
    if isinstance(status, str) and status != "ok":
        return status
    return None


def _run(
    data_dir: Path,
    output_dir: Path,
    report: AggregationReport,
    taxonomy: Taxonomy | None,
    mapping: LabelMapping | None,
    product_config: ProductConfig | None,
    name_detector: Callable[[str], list[tuple[int, int]]] | None,
) -> None:
    raw = data_dir / "raw"
    if report.limit is not None and report.limit < 1:
        raise AggregationError("--limit doit être positif")

    # Initialisation: which inputs exist, before any cost.
    present_types: set[str] = set()
    for spec in (*TICKET_SOURCES, *REFERENCE_SOURCES):
        path = raw / spec.relative_path
        exists = path.is_dir() if spec.source_type == "bigdata" else path.is_file()
        failed = extraction_failure(path, spec) if exists else None
        if failed:
            exists = False
            report.failed_sources[spec.name] = failed
            logger.warning("Source en échec, traitée comme absente : %s (%s)", spec.name, failed)
        report.sources[spec.name] = SourceReport(
            source_type=spec.source_type,
            path=f"raw/{spec.relative_path}",
            status="read" if exists else "absent",
            failed_status=failed,
        )
        if exists:
            present_types.add(spec.source_type)
        else:
            report.missing_sources.append(spec.name)
            logger.warning("Source absente : %s", spec.name)
    report.missing_types = [t for t in REQUIRED_TYPES if t not in present_types]
    if report.require_all and report.missing_types:
        raise RequiredSourcesError(f"types de sources absents : {report.missing_types}")
    if not any(report.sources[s.name].status == "read" for s in TICKET_SOURCES):
        raise NoDataError("aucune source de tickets ou d'alertes présente")

    taxonomy = taxonomy or load_taxonomy()
    mapping = mapping or load_mapping(taxonomy=taxonomy)
    config = product_config or load_product_config()
    if name_detector is None and names_needed(report, raw):
        name_detector = _build_detector(report.names)

    eol_rows = _reference(raw, REFERENCE_SOURCES[0], report)
    advisories = _reference(raw, REFERENCE_SOURCES[1], report)
    issues = _reference(raw, REFERENCE_SOURCES[2], report)
    index = ProductIndex(config, eol_rows, advisories, issues)
    ctx = Context(
        taxonomy=taxonomy,
        masker=TextMasker(name_detector),
        products=index,
        as_of=date.fromisoformat(report.as_of),
    )

    output_dir.mkdir(parents=True, exist_ok=True)
    mentions_by_product: Counter = Counter()
    stats: Counter = Counter()

    def batches() -> Iterator[list[dict]]:
        batch: list[dict] = []
        for spec in TICKET_SOURCES:
            source_report = report.sources[spec.name]
            if source_report.status != "read":
                continue
            for record in _records(raw, spec, source_report, mapping, report.limit):
                cleaned = clean_candidate(record, spec, ctx, source_report)
                if cleaned is None:
                    continue
                source_report.kept += 1
                if spec.name == "glpi":
                    ref = record.get("_external_ref")
                    if ref:
                        ctx.glpi_external_refs.add(ref)
                if cleaned["products"]:
                    stats["with_product"] += 1
                    for item in cleaned["products"]:
                        mentions_by_product[item["product"]] += 1
                if cleaned["product_eol"]:
                    stats["with_eol"] += 1
                    if any(e["eol_reached"] for e in cleaned["product_eol"]):
                        stats["eol_reached"] += 1
                if cleaned["security_advisories"]:
                    stats["with_advisory"] += 1
                if cleaned["known_issues"]:
                    stats["with_known_issue"] += 1
                if cleaned["created_at"] is None:
                    stats["without_date"] += 1
                batch.append(cleaned)
                if len(batch) >= BATCH_SIZE:
                    yield batch
                    batch = []
            if source_report.read == 0:
                source_report.status = "empty"
        if batch:
            yield batch

    report.tickets_written = _atomic_write(output_dir / "tickets.parquet", batches(), TICKET_SCHEMA)
    _finish_counters(report, stats, mentions_by_product, ctx, index)
    if report.tickets_written == 0:
        (output_dir / "tickets.parquet").unlink(missing_ok=True)
        raise NoDataError("aucun enregistrement valide à écrire")
    product_rows = index.product_rows()
    report.product_rows_written = _atomic_write(
        output_dir / "products.parquet", [product_rows] if product_rows else [], PRODUCT_SCHEMA
    )
    if report.missing_sources:
        report.exit_code_value = EXIT_MISSING_SOURCES


class RequiredSourcesError(AggregationError):
    exit_code = EXIT_REQUIRED


class NoDataError(AggregationError):
    exit_code = EXIT_NO_DATA


def names_needed(report: AggregationReport, raw: Path) -> bool:
    """The detector is loaded only if a source of real origin is present (it costs seconds)."""
    return any(
        spec.detect_names and report.sources[spec.name].status == "read" for spec in TICKET_SOURCES
    )


def _reference(raw: Path, spec: SourceSpec, report: AggregationReport) -> list[dict[str, Any]]:
    source_report = report.sources[spec.name]
    if source_report.status != "read":
        return []
    records = []
    for record in iter_jsonl(raw / spec.relative_path, source_report):
        records.append(record)
    source_report.kept = len(records)
    if not records:
        source_report.status = "empty"
    return records


def _records(
    raw: Path,
    spec: SourceSpec,
    source_report: SourceReport,
    mapping: LabelMapping,
    limit: int | None,
) -> Iterator[dict[str, Any]]:
    path = raw / spec.relative_path
    if spec.name == "bigdata":
        for record in iter_bigdata(path, source_report, limit):
            yield candidate_bigdata(record, spec)
        return
    for record in iter_jsonl(path, source_report, limit):
        if spec.name == "glpi":
            candidate = candidate_glpi(record, spec)
            candidate["_external_ref"] = record.get("external_ref")
        elif spec.name == "synthetic_tickets":
            candidate = candidate_synthetic_ticket(record, spec)
        elif spec.name == "synthetic_alerts":
            candidate = candidate_synthetic_alert(record, spec)
        else:
            candidate = candidate_public(record, spec, mapping)
        yield candidate


def _finish_counters(
    report: AggregationReport, stats: Counter, mentions: Counter, ctx: Context, index: ProductIndex
) -> None:
    totals: Counter = Counter()
    for name, source_report in report.sources.items():
        if name in {s.name for s in TICKET_SOURCES}:
            report.tickets_read += source_report.read
            totals.update(source_report.discarded)
            if source_report.kept:
                report.kept_by_source[name] = source_report.kept
    report.discarded_by_reason = dict(sorted(totals.items()))
    written = report.tickets_written
    report.products = {
        "tickets_with_product": stats["with_product"],
        "share_with_product": round(stats["with_product"] / written, 4) if written else 0.0,
        "tickets_with_eol": stats["with_eol"],
        "tickets_with_eol_reached": stats["eol_reached"],
        "tickets_with_advisory": stats["with_advisory"],
        "tickets_with_known_issue": stats["with_known_issue"],
        "tickets_without_date": stats["without_date"],
        "mentions_by_product": dict(sorted(mentions.items())),
        "version_unresolved": ctx.product_counters["version_unresolved"],
        "eol_versions_in_reference": len(index.eol_rows),
        "certfr_advisories_read": index.advisories_total,
        "advisory_by_slug": index.advisory_by_slug,
        "advisory_by_description": index.advisory_by_description,
    }
    kinds: Counter = Counter()
    # Kinds are known from the specs: count them from the per-source kept figures.
    for spec in TICKET_SOURCES:
        kinds[spec.kind] += report.sources[spec.name].kept
    report.kept_by_kind = dict(kinds)


def _save_report(output_dir: Path, report: AggregationReport) -> None:
    payload = asdict(report)
    payload["generated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "aggregation_report.json").write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    except OSError as error:
        logger.error("Rapport non sauvegardé (%s)", type(error).__name__)


def _row_order(row: dict[str, Any]) -> tuple[str, str, str, str]:
    return (
        row["record_type"],
        row["product"],
        str(row.get("version")),
        str(row.get("reference")),
    )
