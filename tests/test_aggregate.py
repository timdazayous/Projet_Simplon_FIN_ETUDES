"""Tests of the aggregation of the sources (Issue #71). Hand-written fixtures, no real data.

Every cleaning rule, the product attachment, the duplicates, an absent source and the
determinism have their own test. The name detector is replaced by a function that finds
nothing, so the tests do not need the spaCy model.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from src.data import aggregate
from src.data.aggregate import (
    EXIT_MISSING_SOURCES,
    EXIT_NO_DATA,
    EXIT_REQUIRED,
    ProductConfig,
    ProductIndex,
    dedup_key,
    normalize_text,
    parse_date,
    run_aggregation,
)

AS_OF = date(2026, 11, 30)
NO_NAMES = lambda text: []  # noqa: E731  (detector that finds nothing)


# --------------------------------------------------------------------------- fixtures


def config() -> ProductConfig:
    return ProductConfig(
        advisory_window_days=90,
        max_links=5,
        aliases={"windows": [], "windows-server": ["serveur windows"], "ubuntu": [], "php": []},
        certfr={"windows": ["windows"], "windows-server": ["windows"], "ubuntu": ["ubuntu"]},
    )


def eol_row(product: str, version: str, label: str, end: str | None, **extra) -> dict:
    return {
        "product": product,
        "product_label": {"windows": "Windows", "windows-server": "Windows Server"}.get(
            product, product.title()
        ),
        "version": version,
        "version_label": label,
        "release_date": "2020-01-01",
        "security_support_end": end,
        "active_support_end": None,
        "is_maintained": extra.get("is_maintained", end is None),
    }


EOL = [
    eol_row("windows", "10-22h2-w", "10 22H2 (W)", "2025-10-14"),
    eol_row("windows", "10-22h2-e", "10 22H2 (E)", "2026-10-13"),
    eol_row("windows", "11-24h2-w", "11 24H2 (W)", "2027-10-12"),
    eol_row("windows-server", "2019", "Windows Server 2019", "2029-01-09"),
    eol_row("windows-server", "2012", "Windows Server 2012", "2023-10-10"),
    eol_row("ubuntu", "22.04", "22.04 LTS", "2027-06-01"),
    eol_row("php", "8.2", "8.2", None, is_maintained=True),
]
ADVISORIES = [
    {
        "reference": "CERTFR-2026-AVI-0100",
        "title": "Vulnérabilités dans Microsoft Windows",
        "first_version_date": "2026-10-20",
        "url": "https://example.test/avis/100",
        "affected_systems": [{"product_slug": "windows"}],
    },
    {
        "reference": "CERTFR-2026-AVI-0001",
        "title": "Ancien avis Windows",
        "first_version_date": "2026-01-10",
        "affected_systems": [{"product_slug": "windows"}],
    },
    {
        "reference": "CERTFR-2026-AVI-0200",
        "title": "Produit non suivi",
        "first_version_date": "2026-10-25",
        "affected_systems": [{"product_slug": "sterling"}],
    },
]
ISSUES = [
    {
        "id": "windows-11-24h2:W1",
        "windows_version": "Windows 11, version 24H2",
        "title": "Problème ouvert",
        "status": "open",
        "last_updated_at": "2026-11-01T10:00:00+00:00",
        "url": "https://example.test/w1",
    },
    {
        "id": "windows-11-24h2:W2",
        "windows_version": "Windows 11, version 24H2",
        "title": "Problème résolu",
        "status": "resolved",
        "last_updated_at": "2026-10-01T10:00:00+00:00",
    },
]


def index(**kwargs) -> ProductIndex:
    return ProductIndex(
        config(),
        kwargs.get("eol", EOL),
        kwargs.get("advisories", ADVISORIES),
        kwargs.get("issues", ISSUES),
    )


def write_jsonl(path: Path, records: list, raw_lines: list[bytes] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False).encode("utf-8") + b"\n")
        for raw in raw_lines or []:
            handle.write(raw + b"\n")


def glpi_ticket(number: int, **fields) -> dict:
    base = {
        "id": f"GLPI-{number}",
        "source": "glpi",
        "origin_id": str(number),
        "external_ref": f"GEN-T-{number:06d}",
        "created_at": "2026-02-03T09:00:00+01:00",
        "channel": None,
        "subject": f"Imprimante en panne {number}",
        "body": "L'imprimante du couloir ne répond plus.",
        "language_source": "fr",
        "category": "printing",
        "type": "incident",
        "priority": "P3",
        "team": None,
        "label_origin": "glpi_input",
        "client": "Maison Fictive",
        "glpi_status": 1,
    }
    return {**base, **fields}


def synthetic_ticket(number: int, **fields) -> dict:
    base = {
        "id": f"GEN-T-{number:06d}",
        "created_at": "2026-03-04T08:30:00",
        "source": "support_email",
        "subject": f"Mot de passe oublié {number}",
        "body": "Bonjour, je n'arrive plus à me connecter.",
        "language": "fr",
        "category": "accounts",
        "type": "service_request",
        "priority": "P3",
        "team": "service_desk",
        "client_id": "C007",
    }
    return {**base, **fields}


def build_raw(
    data_dir: Path,
    *,
    with_bigdata: bool = False,
    with_issues: bool = False,
    with_public: bool = False,
) -> None:
    raw = data_dir / "raw"
    write_jsonl(raw / "eol" / "products.jsonl", EOL)
    write_jsonl(raw / "certfr" / "avis.jsonl", ADVISORIES)
    if with_issues:
        write_jsonl(raw / "windows_known_issues" / "issues.jsonl", ISSUES)
    if with_public:
        write_jsonl(
            raw / "public" / "support_urgency_fr.jsonl",
            [
                {
                    "id": "PUB-URG-00001",
                    "origin_id": "urgency-1",
                    "language_source": "en",
                    "subject": "",
                    "body": "No rush",
                    "original_labels": {},
                    "subject_fr": "",
                    "body_fr": "Pas de précipitation, tout fonctionne.",
                }
            ],
        )
    write_jsonl(raw / "glpi" / "tickets.jsonl", [glpi_ticket(1), glpi_ticket(2)])
    write_jsonl(raw / "synthetic_tickets.jsonl", [synthetic_ticket(5)])
    write_jsonl(raw / "synthetic_alerts.jsonl", [])
    if with_bigdata:
        folder = raw / "bigdata" / "tickets"
        folder.mkdir(parents=True)
        table = pa.Table.from_pylist(
            [
                {
                    "id": "GEN-H-0000001",
                    "origin_id": "GEN-H-0000001",
                    "created_at": datetime(2026, 5, 1, 10, 0, tzinfo=UTC),
                    "channel": "client_portal",
                    "subject": "Écran noir",
                    "body": "Le poste ne démarre plus.",
                    "language_source": "fr",
                    "category": "workstation",
                    "type": "incident",
                    "priority": "P2",
                    "team": "service_desk",
                    "label_origin": "generator",
                    "client_id": "C012",
                    "status": "resolved",
                    "resolved_at": datetime(2026, 5, 1, 14, 30),  # naive, taken as UTC
                }
            ]
        )
        pq.write_table(table, folder / "part-0.parquet")


def run(data_dir: Path, output: Path, **kwargs):
    kwargs.setdefault("name_detector", NO_NAMES)
    kwargs.setdefault("product_config", config())
    kwargs.setdefault("as_of", AS_OF)
    return run_aggregation(data_dir, output, **kwargs)


def rows(output: Path) -> list[dict]:
    return pq.read_table(output / "tickets.parquet").to_pylist()


# --------------------------------------------------------------------------- text and dates


def test_normalize_text_counts_only_real_corrections():
    text, rules = normalize_text("  ligne un\r\nligne deux\x00 \r")
    assert text == "ligne un\nligne deux"
    assert set(rules) == {"newlines_normalized", "control_chars_removed"}
    assert normalize_text("déjà propre")[1] == []
    assert normalize_text(None) == ("", [])
    composed = normalize_text("é")  # e + combining accent
    assert composed == ("é", ["unicode_nfc"])


def test_dedup_key_ignores_case_and_spacing_but_not_digits():
    assert dedup_key("Panne  SQL03", "Texte\r\nsuite") == dedup_key("panne sql03", "texte\nsuite")
    assert dedup_key("Panne SQL03", "x") != dedup_key("Panne SQL04", "x")


@pytest.mark.parametrize(
    ("value", "expected", "status"),
    [
        ("2026-01-05T10:00:00+01:00", datetime(2026, 1, 5, 9, 0, tzinfo=UTC), "converted"),
        ("2026-01-05T10:00:00", datetime(2026, 1, 5, 10, 0, tzinfo=UTC), "naive"),
        ("2026-01-05T10:00:00Z", datetime(2026, 1, 5, 10, 0, tzinfo=UTC), "ok"),
        ("pas une date", None, "invalid_date"),
        (12345, None, "invalid_date"),
        ("0001-01-01T00:00:00", None, "date_out_of_range"),
        ("", None, "missing"),
        (None, None, "missing"),
    ],
)
def test_parse_date(value, expected, status):
    assert parse_date(value) == (expected, status)


# --------------------------------------------------------------------------- products


def test_detect_picks_the_longest_name_and_resolves_the_version():
    mentions, _ = index().detect("Le Serveur Windows 2019 est lent, et Windows 11 aussi")
    assert [(m.product, m.version) for m in mentions] == [
        ("windows", "11"),
        ("windows-server", "2019"),
    ]


def test_detect_without_version_keeps_the_bare_product():
    mentions, _ = index().detect("Windows ne démarre plus")
    assert [(m.product, m.version) for m in mentions] == [("windows", None)]
    assert mentions[0].eol_reached(date(2026, 1, 1)) is None


def test_unknown_version_is_counted_not_invented():
    mentions, counters = index().detect("Ubuntu 99.99 et Windows 95")
    assert {(m.product, m.version) for m in mentions} == {("ubuntu", None), ("windows", None)}
    assert counters["version_unresolved"] == 2


def test_word_boundaries_avoid_false_positives():
    assert index().detect("Le phpmyadmin et windowsill")[0] == []


def test_end_of_support_uses_the_latest_date_of_the_variants():
    (mention,) = index().detect("Windows 10 en fin de vie ?")[0]
    assert mention.end_of_support == date(2026, 10, 13)  # latest of the two variants
    assert mention.eol_reached(date(2026, 11, 30)) is True
    assert mention.eol_reached(date(2026, 1, 1)) is False


def test_maintained_product_without_end_date_is_not_eol():
    (mention,) = index().detect("php 8.2.4")[0]
    assert (mention.version, mention.end_of_support) == ("8.2.4", None)
    assert mention.eol_reached(AS_OF) is False


def test_recent_advisories_are_those_of_the_window_before_the_ticket():
    idx = index()
    (windows,) = idx.detect("Windows 11")[0]
    assert idx.advisories_for(windows, date(2026, 11, 2)) == ["CERTFR-2026-AVI-0100"]
    assert idx.advisories_for(windows, date(2026, 10, 19)) == []  # published after the ticket
    assert idx.advisories_for(windows, date(2027, 3, 1)) == []  # older than 90 days


def test_known_issues_need_a_version_and_skip_resolved_ones():
    idx = index()
    (versioned,) = idx.detect("Windows 11")[0]
    (bare,) = idx.detect("Windows")[0]
    assert idx.known_issues_for(versioned) == ["windows-11-24h2:W1"]
    assert idx.known_issues_for(bare) == []
    assert [r["reference"] for r in idx.product_rows() if r["record_type"] == "known_issue"] == [
        "windows-11-24h2:W1"
    ]


def test_product_rows_cover_eol_advisories_of_tracked_products_only():
    rows_ = index().product_rows()
    kinds = {r["record_type"] for r in rows_}
    assert kinds == {"eol", "advisory", "known_issue"}
    advisories = [r["reference"] for r in rows_ if r["record_type"] == "advisory"]
    assert "CERTFR-2026-AVI-0200" not in advisories  # product not tracked
    assert advisories.count("CERTFR-2026-AVI-0100") == 2  # windows and windows-server


def test_detection_works_without_any_reference_source():
    idx = ProductIndex(config())
    (mention,) = idx.detect("Windows 10")[0]
    assert (mention.product, mention.version) == ("windows", None)  # version cannot be checked


# --------------------------------------------------------------------------- the run


def test_full_run_writes_the_common_schema(tmp_path):
    build_raw(tmp_path / "data", with_bigdata=True, with_issues=True, with_public=True)
    report = run(tmp_path / "data", tmp_path / "out", require_all=True)
    # The five types are present (--require-all passes); two public files are still absent.
    assert report.exit_code() == EXIT_MISSING_SOURCES
    assert report.missing_types == []
    assert report.missing_sources == ["public_customer_support", "public_it_support"]
    table = pq.read_table(tmp_path / "out" / "tickets.parquet")
    assert table.schema.equals(aggregate.TICKET_SCHEMA)
    assert pq.read_table(tmp_path / "out" / "products.parquet").schema.equals(
        aggregate.PRODUCT_SCHEMA
    )
    by_id = {r["id"]: r for r in table.to_pylist()}
    # GLPI date with an offset becomes UTC; the team is deduced from the routing rules.
    assert by_id["GLPI-1"]["created_at"] == datetime(2026, 2, 3, 8, 0, tzinfo=UTC)
    assert by_id["GLPI-1"]["team"] == "service_desk"
    assert by_id["GEN-T-000005"]["channel"] == "support_email"
    assert by_id["GEN-H-0000001"]["source"] == "bigdata"
    assert report.tickets_written == 5  # 2 GLPI + 1 public + 1 generator + 1 big data


def test_optional_fields_are_copied_when_the_source_gives_them(tmp_path):
    build_raw(tmp_path / "data", with_bigdata=True, with_public=True)
    run(tmp_path / "data", tmp_path / "out")
    by_id = {r["id"]: r for r in rows(tmp_path / "out")}
    # History: client, status and resolution date (naive date taken as UTC)
    history = by_id["GEN-H-0000001"]
    assert (history["client_ref"], history["status"]) == ("C012", "resolved")
    assert history["resolved_at"] == datetime(2026, 5, 1, 14, 30, tzinfo=UTC)
    # GLPI: entity name and status number kept as text; generator: client identifier
    assert (by_id["GLPI-1"]["client_ref"], by_id["GLPI-1"]["status"]) == ("Maison Fictive", "1")
    assert by_id["GLPI-1"]["resolved_at"] is None
    assert by_id["GEN-T-000005"]["client_ref"] == "C007"
    # Public datasets know none of the three
    public = by_id["PUB-URG-00001"]
    assert (public["client_ref"], public["status"], public["resolved_at"]) == (None, None, None)


def test_unreadable_resolution_date_becomes_null_and_is_counted(tmp_path):
    build_raw(tmp_path / "data", with_bigdata=True)
    folder = tmp_path / "data" / "raw" / "bigdata" / "tickets"
    table = pq.read_table(folder / "part-0.parquet").to_pylist()
    table[0]["resolved_at"] = "n'importe quoi"
    for file in folder.iterdir():
        file.unlink()
    pq.write_table(pa.Table.from_pylist(table), folder / "part-0.parquet")
    report = run(tmp_path / "data", tmp_path / "out")
    assert report.sources["bigdata"].normalized["resolved_at_invalid_date"] == 1
    by_id = {r["id"]: r for r in rows(tmp_path / "out")}
    assert by_id["GEN-H-0000001"]["resolved_at"] is None


def test_absent_sources_are_counted_and_do_not_stop_the_run(tmp_path):
    build_raw(tmp_path / "data")
    report = run(tmp_path / "data", tmp_path / "out")
    assert report.exit_code() == EXIT_MISSING_SOURCES
    assert report.missing_sources == [
        "public_customer_support",
        "public_it_support",
        "public_support_urgency",
        "bigdata",
        "windows_known_issues",
    ]
    assert report.missing_types == ["file", "scraping", "bigdata"]
    assert report.sources["bigdata"].status == "absent"
    assert report.tickets_written > 0
    saved = json.loads((tmp_path / "out" / "aggregation_report.json").read_text("utf-8"))
    assert saved["missing_sources"] == report.missing_sources


def test_require_all_stops_before_writing(tmp_path):
    build_raw(tmp_path / "data")
    report = run(tmp_path / "data", tmp_path / "out", require_all=True)
    assert report.exit_code() == EXIT_REQUIRED
    assert not (tmp_path / "out" / "tickets.parquet").exists()
    assert (tmp_path / "out" / "aggregation_report.json").exists()


def write_report(directory: Path, content: dict | str) -> None:
    text = content if isinstance(content, str) else json.dumps(content)
    (directory / "report.json").write_text(text, encoding="utf-8")


def test_source_with_failed_extraction_is_treated_as_absent(tmp_path):
    # Issue #73: a stopped scraping leaves a partial file and a report with a failure status.
    data = tmp_path / "data"
    build_raw(data, with_issues=True)
    write_report(data / "raw" / "windows_known_issues", {"status": "format_changed"})
    report = run(data, tmp_path / "out")
    assert "windows_known_issues" in report.missing_sources
    assert report.failed_sources == {"windows_known_issues": "format_changed"}
    source = report.sources["windows_known_issues"]
    assert (source.status, source.failed_status, source.kept) == ("absent", "format_changed", 0)
    assert report.exit_code() == EXIT_MISSING_SOURCES
    assert "scraping" in report.missing_types
    saved = json.loads((tmp_path / "out" / "aggregation_report.json").read_text("utf-8"))
    assert saved["failed_sources"] == {"windows_known_issues": "format_changed"}


def test_require_all_stops_on_failed_source(tmp_path):
    data = tmp_path / "data"
    build_raw(data, with_bigdata=True, with_issues=True, with_public=True)
    for name in ("customer_support", "it_support"):
        write_jsonl(data / "raw" / "public" / f"{name}_fr.jsonl", [])
    ok = run(data, tmp_path / "ok", require_all=True)
    assert ok.exit_code() != EXIT_REQUIRED and not ok.failed_sources
    write_report(data / "raw" / "windows_known_issues", {"status": "format_changed"})
    report = run(data, tmp_path / "out", require_all=True)
    assert report.exit_code() == EXIT_REQUIRED
    assert report.missing_types == ["scraping"]
    assert not (tmp_path / "out" / "tickets.parquet").exists()


@pytest.mark.parametrize("content", [{"status": "ok"}, {"requests": 3}, "not json", "[1]"])
def test_report_without_failure_keeps_the_source(tmp_path, content):
    data = tmp_path / "data"
    build_raw(data, with_issues=True)
    write_report(data / "raw" / "windows_known_issues", content)
    report = run(data, tmp_path / "out")
    assert report.sources["windows_known_issues"].status == "read"
    assert report.failed_sources == {}


def test_no_ticket_source_at_all(tmp_path):
    write_jsonl(tmp_path / "data" / "raw" / "eol" / "products.jsonl", EOL)
    report = run(tmp_path / "data", tmp_path / "out")
    assert report.exit_code() == EXIT_NO_DATA
    assert not (tmp_path / "out" / "tickets.parquet").exists()


def test_corrupt_entries_are_dropped_and_counted_by_reason(tmp_path):
    raw = tmp_path / "data" / "raw"
    write_jsonl(
        raw / "synthetic_tickets.jsonl",
        [
            synthetic_ticket(1),
            synthetic_ticket(2, subject="  ", body=""),  # empty text
            synthetic_ticket(3, created_at="hier soir"),  # unreadable date
            synthetic_ticket(4, created_at=None),  # missing date, required here
            synthetic_ticket(5, created_at="0001-01-01T00:00:00"),  # placeholder date
            synthetic_ticket(6, id=""),  # no identifier
            synthetic_ticket(7),
        ],
        raw_lines=[b'{"id": "GEN-T-9", "subj', b"[1, 2]", b"\xff\xfe invalid utf-8"],
    )
    report = run(tmp_path / "data", tmp_path / "out")
    source = report.sources["synthetic_tickets"]
    assert source.discarded == {
        "empty_text": 1,
        "invalid_date": 1,
        "missing": 1,
        "date_out_of_range": 1,
        "missing_id": 1,
        "invalid_json": 2,
        "invalid_encoding": 1,
    }
    assert source.read == 10
    assert source.kept == 2
    assert report.discarded_by_reason["invalid_json"] == 2


def test_formats_are_homogenised_and_counted(tmp_path):
    raw = tmp_path / "data" / "raw"
    write_jsonl(
        raw / "synthetic_tickets.jsonl",
        [
            synthetic_ticket(
                1,
                body="Ligne un\r\nLigne deux",
                category="paper_jam",  # not in the taxonomy
                priority="urgent",
                source="fax",
                language="FR",
                team=None,
            )
        ],
    )
    report = run(tmp_path / "data", tmp_path / "out")
    (row,) = rows(tmp_path / "out")
    assert row["body"] == "Ligne un\nLigne deux"
    assert (row["category"], row["priority"], row["channel"], row["team"]) == (None,) * 4
    assert row["type"] == "service_request"
    assert row["language_source"] == "fr"
    assert row["label_origin"] is None  # no category: no label to attribute
    source = report.sources["synthetic_tickets"]
    assert source.normalized == {"newlines_normalized": 1, "date_naive_taken_as_utc": 1}
    assert source.labels == {
        "unknown_category": 1,
        "unknown_priority": 1,
        "unknown_channel": 1,
        "empty_category": 1,
        "empty_priority": 1,
        "empty_team": 1,
    }


def test_same_text_keeps_the_source_of_highest_priority(tmp_path):
    raw = tmp_path / "data" / "raw"
    same = {"subject": "Imprimante HS", "body": "Elle  ne répond plus."}
    write_jsonl(raw / "glpi" / "tickets.jsonl", [glpi_ticket(1, **same)])
    write_jsonl(
        raw / "synthetic_tickets.jsonl",
        [
            synthetic_ticket(10, subject="imprimante hs", body="Elle ne répond plus."),
            synthetic_ticket(11),
            synthetic_ticket(12, id="GEN-T-000011"),  # same identifier, other text
        ],
    )
    report = run(tmp_path / "data", tmp_path / "out")
    kept = {r["id"]: r["source"] for r in rows(tmp_path / "out")}
    assert kept == {"GLPI-1": "glpi", "GEN-T-000011": "generator"}
    assert report.sources["synthetic_tickets"].discarded == {
        "duplicate_text": 1,
        "duplicate_id": 1,
    }


def test_generator_copy_injected_in_glpi_is_dropped(tmp_path):
    raw = tmp_path / "data" / "raw"
    write_jsonl(raw / "glpi" / "tickets.jsonl", [glpi_ticket(1, external_ref="GEN-T-000001")])
    write_jsonl(raw / "synthetic_tickets.jsonl", [synthetic_ticket(1), synthetic_ticket(2)])
    report = run(tmp_path / "data", tmp_path / "out")
    assert report.sources["synthetic_tickets"].discarded == {"injected_copy_in_glpi": 1}
    assert sorted(r["id"] for r in rows(tmp_path / "out")) == ["GEN-T-000002", "GLPI-1"]


def test_public_ticket_without_date_is_kept_with_mapped_labels(tmp_path):
    raw = tmp_path / "data" / "raw"
    write_jsonl(
        raw / "public" / "customer_support_fr.jsonl",
        [
            {
                "id": "PUB-CS-00001",
                "dataset": "Tobi-Bueck/customer-support-tickets",
                "origin_id": "f.csv:1",
                "language_source": "de",
                "subject": "Drucker kaputt",
                "body": "...",
                "original_labels": {"tags": ["Printer"], "type": "Incident", "priority": "high"},
                "subject_fr": "Imprimante en panne",
                "body_fr": "L'imprimante <name> ne fonctionne plus. <tel_num>",
                "translation_flags": [],
            },
            {
                "id": "PUB-CS-00002",
                "origin_id": "f.csv:2",
                "language_source": "en",
                "subject": "x",
                "body": "x",
                "original_labels": {"tags": ["Unknown tag"]},
                "subject_fr": "",
                "body_fr": "Question sans étiquette connue.",
            },
        ],
    )
    report = run(tmp_path / "data", tmp_path / "out")
    by_id = {r["id"]: r for r in rows(tmp_path / "out")}
    first = by_id["PUB-CS-00001"]
    assert first["created_at"] is None
    assert (first["category"], first["type"], first["priority"]) == ("printing", "incident", "P2")
    assert first["label_origin"] == "mapping_rule"
    assert first["team"] == "service_desk"
    assert first["language_source"] == "de"
    assert "<name>" not in first["body"] and "[NAME]" in first["body"]  # old tag spelling
    assert by_id["PUB-CS-00002"]["category"] is None
    assert report.sources["public_customer_support"].normalized == {"date_absent_in_source": 2}
    assert report.products["tickets_without_date"] == 2


# --------------------------------------------------------------------------- GDPR


def test_personal_data_is_masked_before_writing_and_never_reported(tmp_path):
    raw = tmp_path / "data" / "raw"
    secret_text = (
        "Mon mot de passe est Zx9-Secret ; écrivez à anne.durand@client.test ou 01 99 00 12 34"
    )
    write_jsonl(
        raw / "synthetic_tickets.jsonl",
        [synthetic_ticket(1, subject="Accès", body=secret_text)],
    )
    write_jsonl(
        raw / "glpi" / "tickets.jsonl",
        [glpi_ticket(1, body="Contact : jean.martin@client.test, token=abcdef123456")],
    )
    report = run(tmp_path / "data", tmp_path / "out")
    texts = " ".join(r["subject"] + " " + r["body"] for r in rows(tmp_path / "out"))
    for leaked in ("Zx9-Secret", "anne.durand", "jean.martin", "01 99 00 12 34", "abcdef123456"):
        assert leaked not in texts
    assert "[EMAIL]" in texts and "[PASSWORD]" in texts
    saved = (tmp_path / "out" / "aggregation_report.json").read_text("utf-8")
    assert "Zx9-Secret" not in saved and "Accès" not in saved
    # The convention already replaced the e-mail addresses: the safety net found the token only.
    assert report.sources["glpi"].masked.get("email", 0) == 0
    assert report.sources["glpi"].masked["secret"] == 1


def test_known_names_of_the_generator_become_tags(tmp_path):
    raw = tmp_path / "data" / "raw"
    write_jsonl(
        raw / "synthetic_tickets.jsonl",
        [synthetic_ticket(1, body="Voici mon numéro : 01 99 00 53 00. Ticket #12345.")],
    )
    run(tmp_path / "data", tmp_path / "out")
    (row,) = rows(tmp_path / "out")
    assert "[PHONE]" in row["body"] and "[TICKET ID]" in row["body"]


def test_name_detector_runs_on_real_origin_sources_only(tmp_path):
    raw = tmp_path / "data" / "raw"
    write_jsonl(
        raw / "glpi" / "tickets.jsonl",
        [glpi_ticket(1, body="Signé Zélie Quoibon", external_ref="X")],
    )
    write_jsonl(raw / "synthetic_tickets.jsonl", [synthetic_ticket(1, body="Signé Zélie Quoibon")])

    def detector(text: str) -> list[tuple[int, int]]:
        start = text.find("Zélie Quoibon")
        return [(start, start + len("Zélie Quoibon"))] if start >= 0 else []

    report = run(tmp_path / "data", tmp_path / "out", name_detector=detector)
    by_id = {r["id"]: r["body"] for r in rows(tmp_path / "out")}
    assert by_id["GLPI-1"] == "Signé [NAME]"
    assert by_id["GEN-T-000001"] == "Signé Zélie Quoibon"  # not in the generator vocabulary
    assert report.sources["glpi"].masked["unknown_name"] == 1


# --------------------------------------------------------------------------- products in the run


def test_products_are_attached_to_tickets(tmp_path):
    raw = tmp_path / "data" / "raw"
    write_jsonl(raw / "eol" / "products.jsonl", EOL)
    write_jsonl(raw / "certfr" / "avis.jsonl", ADVISORIES)
    write_jsonl(raw / "windows_known_issues" / "issues.jsonl", ISSUES)
    write_jsonl(
        raw / "synthetic_tickets.jsonl",
        [
            synthetic_ticket(
                1, body="Windows 10 ne démarre plus", created_at="2026-11-02T08:00:00"
            ),
            synthetic_ticket(
                2, body="Windows 11 plante après la mise à jour", created_at="2026-11-02T09:00:00"
            ),
            synthetic_ticket(3, body="Rien à signaler ici"),
        ],
    )
    report = run(tmp_path / "data", tmp_path / "out")
    by_id = {r["id"]: r for r in rows(tmp_path / "out")}
    win10 = by_id["GEN-T-000001"]
    assert win10["products"] == [{"product": "windows", "version": "10"}]
    assert win10["product_eol"] == [
        {
            "product": "windows",
            "version": "10",
            "end_of_support": "2026-10-13",
            "eol_reached": True,
        }
    ]
    assert win10["security_advisories"] == ["CERTFR-2026-AVI-0100"]
    assert by_id["GEN-T-000002"]["known_issues"] == ["windows-11-24h2:W1"]
    assert by_id["GEN-T-000002"]["product_eol"][0]["eol_reached"] is False
    assert by_id["GEN-T-000003"]["products"] == []
    assert report.products["tickets_with_product"] == 2
    assert report.products["share_with_product"] == pytest.approx(2 / 3, abs=1e-4)
    assert report.products["tickets_with_eol_reached"] == 1
    assert report.products["tickets_with_known_issue"] == 1


def test_products_table_is_written_even_without_reference_sources(tmp_path):
    raw = tmp_path / "data" / "raw"
    write_jsonl(raw / "synthetic_tickets.jsonl", [synthetic_ticket(5)])
    report = run(tmp_path / "data", tmp_path / "out")
    assert report.product_rows_written == 0
    assert pq.read_table(tmp_path / "out" / "products.parquet").num_rows == 0
    assert report.sources["eol"].status == "absent"


# --------------------------------------------------------------------------- determinism, limit


def test_two_runs_give_the_same_files(tmp_path):
    build_raw(tmp_path / "data", with_bigdata=True, with_issues=True, with_public=True)
    run(tmp_path / "data", tmp_path / "one")
    run(tmp_path / "data", tmp_path / "two")
    for name in ("tickets.parquet", "products.parquet"):
        assert pq.read_table(tmp_path / "one" / name).equals(pq.read_table(tmp_path / "two" / name))


def test_limit_caps_each_ticket_source(tmp_path):
    raw = tmp_path / "data" / "raw"
    write_jsonl(raw / "synthetic_tickets.jsonl", [synthetic_ticket(n) for n in range(1, 8)])
    report = run(tmp_path / "data", tmp_path / "out", limit=3)
    assert report.sources["synthetic_tickets"].read == 3
    assert report.tickets_written == 3


def test_invalid_limit_is_a_configuration_error(tmp_path):
    build_raw(tmp_path / "data")
    report = run(tmp_path / "data", tmp_path / "out", limit=0)
    assert report.exit_code() == aggregate.EXIT_CONFIG


def test_batches_larger_than_one_write_everything(tmp_path, monkeypatch):
    monkeypatch.setattr(aggregate, "BATCH_SIZE", 2)
    raw = tmp_path / "data" / "raw"
    write_jsonl(raw / "synthetic_tickets.jsonl", [synthetic_ticket(n) for n in range(1, 6)])
    report = run(tmp_path / "data", tmp_path / "out")
    assert report.tickets_written == 5
    assert len(rows(tmp_path / "out")) == 5


def test_product_config_file_is_valid_and_references_known_products():
    cfg = aggregate.load_product_config()
    assert cfg.advisory_window_days > 0
    tracked = {
        line.strip()[2:]
        for line in Path("config/eol_products.yaml").read_text("utf-8").splitlines()
        if line.startswith("  - ")
    }
    assert tracked <= set(cfg.aliases)  # every tracked product has an entry
    assert set(cfg.aliases) <= tracked


# --------------------------------------------------------------------------- CERT-FR descriptions


def system(description: str, slug: str | None = None) -> dict:
    return {
        "vendor": "Microsoft",
        "product": None,
        "product_slug": slug,
        "description": description,
    }


def advisory(*systems: dict, reference: str = "CERTFR-2026-AVI-1684") -> dict:
    """Shape of CERTFR-2026-AVI-1684: published on 2026-12-07, Microsoft without product_slug."""
    return {
        "reference": reference,
        "first_version_date": "2026-12-07",
        "affected_systems": list(systems),
    }


def attached(*advisories: dict) -> tuple[ProductIndex, list[str]]:
    """Index built with the real configuration, and the products of its advisory rows."""
    idx = ProductIndex(aggregate.load_product_config(), [], list(advisories), [])
    return idx, sorted(r["product"] for r in idx.product_rows())


def test_advisory_without_slug_is_attached_by_its_description():
    idx, products = attached(advisory(system("Microsoft Exchange Server Subscription Edition RTM")))
    assert products == ["msexchange"]
    assert (idx.advisory_by_slug, idx.advisory_by_description) == (0, 1)
    mention = idx.detect("Exchange Server affiche des messages bizarres")[0][0]
    assert idx.advisories_for(mention, date(2026, 12, 8)) == ["CERTFR-2026-AVI-1684"]


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ("Microsoft SQL Server 2022 pour systèmes x64 (GDR)", ["mssqlserver"]),
        ("Microsoft Office LTSC 2024 pour éditions 64 bits", ["office"]),
        ("Windows Server 2016 (Server Core installation)", ["windows-server"]),
        ("Windows 11 Version 24H2 pour systèmes x64", ["windows"]),
        ("Red Hat Enterprise Linux for x86_64 8 x86_64", ["rhel"]),
        ("NGINX Open Source versions antérieures à 1.31.3", ["nginx"]),
        # case, accents and separators do not matter
        ("MICROSOFT  EXCHANGE-SERVER 2019", ["msexchange"]),
        ("Micrósoft Éxchange Server 2019", ["msexchange"]),
    ],
)
def test_description_patterns_of_the_configuration(description, expected):
    assert attached(advisory(system(description)))[1] == expected


@pytest.mark.parametrize(
    "description",
    [
        "Microsoft Exchange Online",
        "Exchange Online",
        "Exchange",
        "Microsoft Exchange Serverless",  # word boundary
        "Microsoft JDBC Driver 13.4 pour SQL Server",
        "SQL Server Management Studio 22",
        "Office Online Server",
        "pilotes Data Center Graphics pour VMware ESXi",
        ".NET 8.0 installé sur Windows Server",  # the motif is not at the start
        "Plugin pour Microsoft Exchange Server",
        "Microsoft Edge pour Windows",
        "cbl2 mariadb 10.6.24-1",
    ],
)
def test_description_negative_cases(description):
    idx, products = attached(advisory(system(description)))
    assert products == []
    assert idx.advisory_by_description == 0


def test_description_is_ignored_when_the_slug_is_filled():
    # Unknown slug: no fallback on the description.
    _, products = attached(advisory(system("Microsoft Exchange Server 2019", slug="autre")))
    assert products == []
    # Known slug: the slug decides, whatever the description says.
    idx, products = attached(advisory(system("Microsoft Exchange Server 2019", slug="ubuntu")))
    assert products == ["ubuntu"]
    assert (idx.advisory_by_slug, idx.advisory_by_description) == (1, 0)


def test_advisory_matched_by_both_methods_is_attached_once_and_counted_as_slug():
    idx, products = attached(
        advisory(
            system("Windows Server 2016", slug="windows"),
            system("Windows Server 2019"),
            system("Microsoft Exchange Server 2019"),
            system("Microsoft Exchange Server 2016"),
        )
    )
    assert products == ["msexchange", "windows", "windows-server"]
    # Unit: (advisory, product) pairs. windows and windows-server by slug, msexchange by text.
    assert (idx.advisory_by_slug, idx.advisory_by_description) == (2, 1)


@pytest.mark.parametrize("pattern", ['""', '"  "', "exchange", '"office "', '"windows-"', "12"])
def test_too_general_description_pattern_is_refused(tmp_path, pattern):
    path = tmp_path / "aliases.yaml"
    path.write_text(
        "advisory_window_days: 90\nmax_links_per_ticket: 5\n"
        f"products:\n  msexchange:\n    certfr_description: [{pattern}]\n",
        encoding="utf-8",
    )
    with pytest.raises(aggregate.AggregationError, match="trop général"):
        aggregate.load_product_config(path)


def test_description_pattern_must_be_a_list(tmp_path):
    path = tmp_path / "aliases.yaml"
    path.write_text(
        "advisory_window_days: 90\nmax_links_per_ticket: 5\n"
        "products:\n  msexchange:\n    certfr_description: exchange server\n",
        encoding="utf-8",
    )
    with pytest.raises(aggregate.AggregationError, match="liste"):
        aggregate.load_product_config(path)


def test_report_counts_advisories_by_method_without_any_text(tmp_path):
    raw = tmp_path / "data" / "raw"
    description = "Windows 11 Version 24H2 pour systèmes x64"
    write_jsonl(
        raw / "certfr" / "avis.jsonl",
        [*ADVISORIES, advisory(system(description), reference="CERTFR-2026-AVI-0300")],
    )
    write_jsonl(raw / "synthetic_tickets.jsonl", [synthetic_ticket(5)])
    run(tmp_path / "data", tmp_path / "out", product_config=aggregate.load_product_config())
    text = (tmp_path / "out" / "aggregation_report.json").read_text(encoding="utf-8")
    counters = json.loads(text)["products"]
    # AVI-0100 and AVI-0001 go to windows and windows-server by slug; AVI-0300 by description.
    assert counters["advisory_by_slug"] == 4
    assert counters["advisory_by_description"] == 1
    assert "pour systèmes" not in text
