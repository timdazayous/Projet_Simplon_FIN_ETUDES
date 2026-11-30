"""Tests of the person-name masking (Issue #59). All names are fictitious.

The hand-written cases are in ``tests/fixtures/name_cases.json``: names between ``[[ ]]``,
everything else must stay. The cases of the category ``hors-liste`` (first names or surnames that
no list contains) are the known limit of the rules; only the named-entity model finds some.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

import pytest

from src.data.fictive import FIRST_NAMES, LAST_NAMES
from src.data.generator import generate
from src.data.name_masking import (
    NerDetector,
    NerUnavailableError,
    apply_spans,
    build_detector,
    combined_spans,
    first_name_spans,
    propagate,
    rule_spans,
)
from src.data.pseudonymize import Pseudonymizer

CASES_PATH = Path(__file__).parent / "fixtures" / "name_cases.json"
KEY = "k" * 40
# Names that neither the rules, nor the first-name list, nor the French model find (documented).
STILL_MISSED = {"Tiffany", "soraya"}
FICTITIOUS_NAME = re.compile(
    "(?<![\\w.@-])(?:" + "|".join(FIRST_NAMES + LAST_NAMES) + ")(?![\\w.@-])"
)


def parse(marked: str) -> tuple[str, list[tuple[int, int]]]:
    text, ranges, start = "", [], 0
    for part in re.split(r"(\[\[|\]\])", marked):
        if part == "[[":
            start = len(text)
        elif part == "]]":
            ranges.append((start, len(text)))
        else:
            text += part
    return text, ranges


def load_cases(
    *, only: str | None = None, skip: str | None = None
) -> list[tuple[str, str, list[tuple[int, int]]]]:
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))["cases"]
    return [
        (c["id"], *parse(c["text"]))
        for c in cases
        if (only is None or c["category"] == only) and c["category"] != skip
    ]


def evaluate(
    text: str, ranges: list[tuple[int, int]], spans: list[tuple[int, int]]
) -> tuple[list[str], list[str]]:
    """Names missed and spans that cover no expected name."""

    def hit(a: tuple[int, int], b: tuple[int, int]) -> bool:
        return a[0] < b[1] and b[0] < a[1]

    missed = [text[a:b] for a, b in ranges if not any(hit((a, b), s) for s in spans)]
    wrong = [text[a:b] for a, b in spans if not any(hit((a, b), r) for r in ranges)]
    return missed, wrong


@pytest.fixture(scope="module")
def ner() -> NerDetector:
    pytest.importorskip("spacy")
    detector = NerDetector()
    try:
        detector.load()
    except NerUnavailableError:
        pytest.skip("modèle français spaCy absent (uv sync --group ner)")
    return detector


# --------------------------------------------------------------------------- without a model


@pytest.mark.parametrize(("case_id", "text", "ranges"), load_cases(skip="hors-liste"))
def test_rules_and_first_names_find_every_name_and_nothing_else(
    case_id: str, text: str, ranges: list[tuple[int, int]]
) -> None:
    missed, wrong = evaluate(text, ranges, combined_spans(text))
    assert not missed and not wrong, case_id


def test_words_that_look_like_names_are_kept() -> None:
    for _, text, _ in load_cases(only="garder"):
        assert combined_spans(text) == [], text


def test_ambiguous_first_names_need_a_cue_or_a_surname() -> None:
    assert first_name_spans("La carte rose est prête.") == []
    assert first_name_spans("Rose est la couleur du témoin.") == []
    assert first_name_spans("Le badge de Rose est prêt.") != []
    assert first_name_spans("Rose Lanterval est arrivée.") != []


def test_a_first_name_inside_another_word_or_in_lower_case_is_left_alone() -> None:
    assert first_name_spans("La pierre est posée, Pierrette arrive, marc de café") == []


def test_signature_needs_a_closing_formula_and_a_name_shaped_line() -> None:
    assert rule_spans("Merci d'avance,\nService Comptabilité") == []
    assert rule_spans("Cordialement,\nsophie lanterval") == []  # not capitalised: not a name line
    assert rule_spans("Cordialement,\nSophie Lanterval") != []


def test_a_detected_name_is_hidden_everywhere_in_the_text() -> None:
    text = "Sophie a un souci. Appelez Sophie.\n\nCordialement,\nSophie Lanterval"
    masked, count = apply_spans(text, propagate(text, rule_spans(text)))
    assert "Sophie" not in masked and "Lanterval" not in masked
    assert count == 3


def test_the_rules_leave_a_known_limit_to_the_model() -> None:
    """Names that no list holds are missed without the model: this is documented."""
    missed: list[str] = []
    for _, text, ranges in load_cases(only="hors-liste"):
        missed += evaluate(text, ranges, combined_spans(text))[0]
    assert len(missed) >= 5


# --------------------------------------------------------------------------- with the model


def test_the_model_adds_the_names_that_no_list_holds(ner: NerDetector) -> None:
    missed_without: list[str] = []
    missed_with: list[str] = []
    for _, text, ranges in load_cases(only="hors-liste"):
        missed_without += evaluate(text, ranges, combined_spans(text))[0]
        missed_with += evaluate(text, ranges, combined_spans(text, ner))[0]
    assert len(missed_with) < len(missed_without)
    assert set(missed_with) <= STILL_MISSED


@pytest.mark.parametrize(("case_id", "text", "ranges"), load_cases())
def test_with_the_model_no_false_positive_and_only_known_misses(
    ner: NerDetector, case_id: str, text: str, ranges: list[tuple[int, int]]
) -> None:
    missed, wrong = evaluate(text, ranges, combined_spans(text, ner))
    assert not wrong, case_id
    assert set(missed) <= STILL_MISSED, case_id


def test_the_model_is_unavailable_with_a_clear_error() -> None:
    with pytest.raises(NerUnavailableError, match="uv sync --group ner"):
        NerDetector("modele_inexistant_xyz").load()


# --------------------------------------------------------------------------- in the pipeline


def masker() -> Pseudonymizer:
    return Pseudonymizer(KEY, name_detector=build_detector(use_ner=False))


def test_mask_text_hides_unknown_names_and_counts_them() -> None:
    result = masker().mask_text("Le poste de Mathieu plante.\n\nCordialement,\nSophie Lanterval")
    assert "Mathieu" not in result.text and "Sophie" not in result.text
    assert "Lanterval" not in result.text
    assert result.counts["unknown_name"] == 2
    assert "Le poste de [NAME] plante." in result.text


def test_known_and_unknown_names_are_both_masked_and_the_text_is_otherwise_kept() -> None:
    text = "Mail de camille@x.test : le VPN de Camille Vaudrelle et de Mathieu coupe."
    result = masker().mask_text(text, ["Camille Vaudrelle"])
    assert result.text == "Mail de [EMAIL] : le VPN de [NAME] et de [NAME] coupe."


def test_name_masking_is_idempotent() -> None:
    pseudo = masker()
    once = pseudo.mask_text("Merci de prévenir Inès Quesnavel.\n\nCordialement,\nHugo Belcourin")
    twice = pseudo.mask_text(once.text)
    assert twice.text == once.text
    assert twice.counts["unknown_name"] == 0


def test_placeholders_are_never_taken_for_names() -> None:
    text = "Contactez [NAME] au [PHONE] ou à [EMAIL] pour [PASSWORD]."
    assert masker().mask_text(text).text == text


def test_without_a_detector_nothing_changes() -> None:
    result = Pseudonymizer(KEY).mask_text("Le poste de Mathieu plante.")
    assert result.text == "Le poste de Mathieu plante." and "unknown_name" not in result.counts


def test_masking_writes_nothing_to_the_logs(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    masker().mask_text("Le poste de Mathieu plante.\n\nCordialement,\nSophie Lanterval")
    assert caplog.text == ""


def test_generated_tickets_leak_no_fictitious_name_with_the_rules_alone() -> None:
    tickets, _ = generate(seed=11, n_tickets=150, n_alerts=1)
    pseudo = masker()
    leaks = 0
    for ticket in tickets:
        masked = pseudo.mask_text(f"{ticket['subject']}\n{ticket['body']}").text
        leaks += len(FICTITIOUS_NAME.findall(masked))
    assert leaks == 0


def test_generated_tickets_leak_no_fictitious_name_with_the_model(ner: NerDetector) -> None:
    tickets, _ = generate(seed=12, n_tickets=40, n_alerts=1)
    pseudo = Pseudonymizer(KEY, name_detector=lambda t: combined_spans(t, ner))
    for ticket in tickets:
        masked = pseudo.mask_text(f"{ticket['subject']}\n{ticket['body']}").text
        assert not FICTITIOUS_NAME.findall(masked)
