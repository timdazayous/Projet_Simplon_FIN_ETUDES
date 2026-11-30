"""Tests of the watch digest (Issue #55). No network: MockTransport and a fake LLM."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx2
import pytest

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
    parse_item,
    parse_since,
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
