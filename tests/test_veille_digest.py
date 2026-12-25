"""Tests of the watch digest (Issue #55). No network: MockTransport and a fake LLM."""

from __future__ import annotations

import logging
import sys
from datetime import UTC, datetime
from urllib.parse import parse_qs

import httpx2
import pytest

from scripts import veille_digest
from src.llm import LLMError, LLMResult
from src.veille.digest import (
    AI_MENTION,
    Article,
    FreshRSSClient,
    FreshRSSError,
    Report,
    assign_theme,
    build_digest,
    load_themes,
    mark_period_read,
    parse_item,
    parse_since,
    parse_until,
    strip_html,
)

THEMES = [
    {"name": "LLM", "folders": ["Services LLM"], "keywords": ["ollama"]},
    {"name": "Sécurité", "folders": [], "keywords": ["cve", "glpi"]},
]


class FakeLLM:
    def __init__(self, fail_on: str = ""):
        self.prompts: list[str] = []
        self.fail_on = fail_on

    def complete(self, prompt: str) -> LLMResult:
        self.prompts.append(prompt)
        if self.fail_on and self.fail_on in prompt:
            raise LLMError("down")
        return LLMResult("Résumé fictif.", "ollama", "m", 10.0, 1, 1)


def article(title="T", text="corps", folder="", id_="1") -> Article:
    return Article(id_, title, "Source", folder, f"https://exemple.test/{id_}", None, text)


def test_strip_html():
    assert strip_html("<p>Un &amp; <b>deux</b><script>x()</script></p>") == "Un & deux"


def test_parse_item_tolerates_missing_keys():
    item = parse_item({"id": "tag:google.com,2005:reader/item/5", "title": "<i>A</i>"})
    assert item.title == "A" and item.url == "" and item.published is None


def test_parse_item_full():
    item = parse_item(
        {
            "id": "9",
            "title": "T",
            "published": 1_700_000_000,
            "canonical": [{"href": "https://x.test/a"}],
            "origin": {"title": "Blog"},
            "summary": {"content": "<p>Texte</p>"},
            "categories": ["user/-/state/com.google/reading-list", "user/-/label/Services LLM"],
        }
    )
    assert (item.url, item.source, item.text, item.folder) == (
        "https://x.test/a",
        "Blog",
        "Texte",
        "Services LLM",
    )
    assert item.published == datetime.fromtimestamp(1_700_000_000, UTC)


def test_assign_theme_folder_keywords_other():
    assert assign_theme(article(folder="Services LLM"), THEMES) == "LLM"
    assert assign_theme(article(text="faille CVE dans GLPI"), THEMES) == "Sécurité"
    assert assign_theme(article(text="recette de cuisine"), THEMES) == "Autres"


def test_real_themes_file_loads():
    assert len(load_themes()) == 3


def test_parse_since():
    now = datetime(2026, 11, 30, tzinfo=UTC)
    assert parse_since("7d", now) == datetime(2026, 11, 23, tzinfo=UTC)
    assert parse_since("2026-11-01") == datetime(2026, 11, 1, tzinfo=UTC)


def test_digest_marks_ai_and_leaves_sections_to_developer():
    report = Report()
    md = build_digest([article(text="ollama 0.40")], THEMES, FakeLLM(), report)
    assert AI_MENTION in md and md.count("généré par IA") >= 3  # header, theme draft, summary
    assert "## Ce que j'en retiens\n\n_À rédiger par le développeur._" in md
    assert "## Actions décidées" in md and "**Temps passé** : _à remplir_" in md
    assert report.llm_calls == 2 and report.provider == "ollama/m"  # 1 summary + 1 theme draft


def test_failed_summary_keeps_article_listed():
    report = Report()
    llm = FakeLLM(fail_on="ARTICLE_KO")
    md = build_digest(
        [article("Perdu ?", "ARTICLE_KO ollama", id_="1"), article("Ok", "ollama", id_="2")],
        THEMES,
        llm,
        report,
    )
    assert "#### Perdu ?" in md and "non disponible" in md and "#### Ok" in md
    assert report.llm_failures >= 1 and report.failed_titles == ["Perdu ?"]
    assert "échec du résumé" in md


def test_article_without_text_says_why_and_keeps_ia_upper_case():
    report = Report()
    md = build_digest([article("Vide", "", id_="1")], THEMES, FakeLLM(), report)
    assert "le flux ne fournit pas de texte" in md and "échec du résumé" not in md
    assert report.llm_failures == 0
    assert "généré par IA" in md and "généré par ia" not in md


def test_text_sent_to_llm_is_truncated():
    llm = FakeLLM()
    build_digest(
        [article(text="x" * 5000)], THEMES, llm, Report(), max_chars=100, with_theme_drafts=False
    )
    assert "x" * 100 in llm.prompts[0] and "x" * 101 not in llm.prompts[0]


def make_client(handler) -> FreshRSSClient:
    http = httpx2.Client(transport=httpx2.MockTransport(handler))
    return FreshRSSClient("http://rss.test/", "alice", "apipass", http)


def test_unread_and_mark_read_flow():
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        path = request.url.path
        if path.endswith("/accounts/ClientLogin"):
            assert b"Email=alice" in request.content and b"Passwd=apipass" in request.content
            return httpx2.Response(200, text="SID=alice/h\nAuth=alice/h\n")
        assert request.headers["Authorization"] == "GoogleLogin auth=alice/h"
        if path.endswith("/stream/contents/reading-list"):
            assert request.url.params["xt"] == "user/-/state/com.google/read"
            assert request.url.params["n"] == "5" and "ot" in request.url.params
            return httpx2.Response(
                200, json={"items": [{"id": "7", "title": "A"}], "continuation": "c"}
            )
        if path.endswith("/token"):
            return httpx2.Response(200, text="tok\n")
        if path.endswith("/edit-tag"):
            assert b"T=tok" in request.content and b"i=7" in request.content
            assert b"a=user%2F-%2Fstate%2Fcom.google%2Fread" in request.content
            return httpx2.Response(200, text="OK")
        return httpx2.Response(404)

    client = make_client(handler)
    articles, more = client.unread(datetime(2026, 11, 23, tzinfo=UTC), 5)
    assert [a.id for a in articles] == ["7"] and more
    client.mark_read(["7"])
    assert sum(r.url.path.endswith("ClientLogin") for r in seen) == 1  # login once


def test_freshrss_down_and_bad_login():
    def down(request):
        raise httpx2.ConnectError("refused")

    with pytest.raises(FreshRSSError):
        make_client(down).unread(None, 5)
    with pytest.raises(FreshRSSError):
        make_client(lambda r: httpx2.Response(401)).unread(None, 5)
    with pytest.raises(FreshRSSError):  # 200 without Auth line
        make_client(lambda r: httpx2.Response(200, text="nope")).unread(None, 5)


# --mark-read-only (Issue #112)


def stamp(day: int, hour: int = 12) -> int:
    return int(datetime(2026, 12, day, hour, tzinfo=UTC).timestamp())


def item(id_: str, published: int, received: int | None = None) -> dict:
    received = published if received is None else received
    return {
        "id": id_,
        "title": f"TITRE_SECRET_{id_}",
        "published": published,
        "timestampUsec": f"{received}000000",
        "summary": {"content": "CONTENU_SECRET"},
    }


class FakeFreshRSS:
    """In-memory Google Reader API: pagination by continuation, records what is marked."""

    def __init__(self, items: list[dict], fail_on_batch: int = 0, loop: bool = False):
        self.items = items
        self.fail_on_batch = fail_on_batch
        self.loop = loop
        self.batches: list[list[str]] = []
        self.queries: list[dict] = []

    @property
    def marked(self) -> list[str]:
        return [i for batch in self.batches for i in batch]

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        if path.endswith("/accounts/ClientLogin"):
            return httpx2.Response(200, text="Auth=alice/h\n")
        if path.endswith("/stream/contents/reading-list"):
            params = request.url.params
            self.queries.append(dict(params))
            start, size = int(params.get("c", 0)), int(params["n"])
            body = {"items": self.items[start : start + size]}
            if self.loop:
                body["continuation"] = "1"
            elif start + size < len(self.items):
                body["continuation"] = str(start + size)
            return httpx2.Response(200, json=body)
        if path.endswith("/token"):
            return httpx2.Response(200, text="tok\n")
        if path.endswith("/edit-tag"):
            if len(self.batches) + 1 == self.fail_on_batch:
                return httpx2.Response(500)
            self.batches.append(parse_qs(request.content.decode())["i"])
            return httpx2.Response(200, text="OK")
        return httpx2.Response(404)


def test_mark_period_read_follows_pagination_in_batches():
    server = FakeFreshRSS([item(str(n), stamp(15)) for n in range(250)])
    result = mark_period_read(make_client(server), parse_since("2026-12-14"))
    assert (result.marked, result.kept) == (250, 0)
    assert server.marked == [str(n) for n in range(250)]
    assert [len(b) for b in server.batches] == [100, 100, 50]
    assert len(server.queries) == 3 and server.queries[0]["ot"] == str(stamp(14, 0))


def test_until_is_excluded_for_publication_and_arrival():
    midnight = stamp(21, 0)
    server = FakeFreshRSS(
        [
            item("before", midnight - 1),
            item("at_bound", midnight),
            item("after", stamp(22)),
            item("late_arrival", stamp(18), received=stamp(22)),
            {"id": "no_date", "title": "T"},
        ]
    )
    result = mark_period_read(
        make_client(server), parse_since("2026-12-14"), parse_until("2026-12-21")
    )
    assert server.marked == ["before"] and (result.marked, result.kept) == (1, 4)


def test_partial_failure_says_how_many_were_marked():
    server = FakeFreshRSS([item(str(n), stamp(15)) for n in range(150)], fail_on_batch=2)
    with pytest.raises(FreshRSSError, match="100 of 150 already marked"):
        mark_period_read(make_client(server), parse_since("2026-12-14"))


def test_repeated_continuation_marks_nothing():
    server = FakeFreshRSS([item("1", stamp(15))], loop=True)
    with pytest.raises(FreshRSSError):
        mark_period_read(make_client(server), parse_since("2026-12-14"))
    assert server.batches == []


def run_cli(monkeypatch, server: FakeFreshRSS, *args: str) -> int:
    """Run the script against the fake server; any LLM use fails the test."""

    def forbidden(*_args, **_kwargs):
        raise AssertionError("the LLM must not be used")

    monkeypatch.setattr(veille_digest, "load_config", forbidden)
    monkeypatch.setattr(veille_digest, "LLMClient", forbidden)
    monkeypatch.setattr(veille_digest, "load_dotenv", lambda: None)  # never read .env
    monkeypatch.setattr(veille_digest, "FreshRSSClient", lambda *_: make_client(server))
    for name in ("FRESHRSS_URL", "FRESHRSS_USER", "FRESHRSS_API_PASSWORD"):
        monkeypatch.setenv(name, "fake")
    monkeypatch.setattr(sys, "argv", ["veille_digest.py", *args])
    return veille_digest.main()


def test_cli_mark_read_only_prints_counters_only(monkeypatch, capsys, caplog, tmp_path):
    monkeypatch.setattr(veille_digest, "OUTPUT_DIR", tmp_path)
    server = FakeFreshRSS([item("1", stamp(15)), item("2", stamp(22))])
    caplog.set_level(logging.DEBUG)
    code = run_cli(
        monkeypatch, server, "--since=2026-12-14", "--until=2026-12-21", "--mark-read-only"
    )
    out = capsys.readouterr().out
    assert code == 0 and server.marked == ["1"] and not list(tmp_path.iterdir())
    assert "1 article(s) marqué(s) comme lu(s), 1 laissé(s) non lu(s)" in out
    assert "SECRET" not in out + caplog.text


@pytest.mark.parametrize(
    "option",
    [
        ["--max-articles", "30"],
        ["--max-chars", "1500"],
        ["--provider", "ollama"],
        ["--mark-read"],
        ["--no-theme-drafts"],
    ],
)
def test_cli_refuses_summary_options(monkeypatch, capsys, option):
    server = FakeFreshRSS([item("1", stamp(15))])
    with pytest.raises(SystemExit) as exit_info:
        run_cli(monkeypatch, server, "--mark-read-only", *option)
    assert exit_info.value.code == 2 and server.batches == []
    assert f"retirer {option[0]}" in capsys.readouterr().err


def test_cli_until_needs_mark_read_only(monkeypatch, capsys):
    with pytest.raises(SystemExit):
        run_cli(monkeypatch, FakeFreshRSS([]), "--until", "2026-12-21")
    assert "--mark-read-only" in capsys.readouterr().err


@pytest.mark.parametrize("until", ["7d", "21/12/2026", "2026-12-14", "2026-12-01"])
def test_cli_rejects_bad_until(monkeypatch, until):
    server = FakeFreshRSS([item("1", stamp(15))])
    code = run_cli(
        monkeypatch, server, "--since=2026-12-14", f"--until={until}", "--mark-read-only"
    )
    assert code == 2 and server.batches == []


def test_cli_freshrss_error_exit_code(monkeypatch, capsys):
    server = FakeFreshRSS([item("1", stamp(15))], fail_on_batch=1)
    assert run_cli(monkeypatch, server, "--since=2026-12-14", "--mark-read-only") == 3
    assert "0 of 1 already marked" in capsys.readouterr().out
