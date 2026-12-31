"""Tests of the benchmark data sets (invented files only)."""

import json
from collections import Counter

import pytest
from llm_benchmark_helpers import make_case

from src.llm import benchmark_cases as cases


@pytest.fixture
def urgency_file(tmp_path):
    rows = []
    groups = [
        ("yes", "urgent", "easy", 60),
        ("yes", "urgent", "hard", 30),
        ("no", "request", "easy", 30),
        ("no", "near_miss", "hard", 90),
    ]
    for split in ("test", "development"):
        for expected, category, difficulty, count in groups:
            for number in range(count):
                rows.append(
                    {
                        "id": f"{split}-{category}-{difficulty}-{number:03d}",
                        "split": split,
                        "body_fr": f"texte {number}",
                        "original_labels": {
                            "expected": expected,
                            "category": category,
                            "difficulty": difficulty,
                        },
                    }
                )
    path = tmp_path / "urgency.jsonl"
    path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    return path


def test_sample_is_balanced_stratified_and_reproducible(urgency_file):
    sample = cases.sample_urgency(urgency_file, "test", 60)
    assert Counter(c.expected_escalate for c in sample) == {True: 30, False: 30}
    strata = Counter(c.case_id.rsplit("-", 1)[0] for c in sample)
    assert strata == {
        "test-urgent-easy": 20,
        "test-urgent-hard": 10,
        "test-request-easy": 7,
        "test-near_miss-hard": 23,
    }
    assert sample == cases.sample_urgency(urgency_file, "test", 60)
    assert sample != cases.sample_urgency(urgency_file, "test", 60, seed=1)
    assert len({(c.title, c.current_priority, c.received_at) for c in sample}) == 1


def test_development_sample_never_shares_a_case_with_test(urgency_file):
    test = {c.case_id for c in cases.sample_urgency(urgency_file, "test", 60)}
    development = {c.case_id for c in cases.sample_urgency(urgency_file, "development", 60)}
    assert not test & development


def write_messages(tmp_path, **labels):
    fields = {"expected_priority": "P2", "expected_deadline": "none", **labels}
    lines = "".join(f"    {name}: {value}\n" for name, value in fields.items())
    path = tmp_path / "messages.yaml"
    path.write_text(
        'messages:\n  - id: T01\n    ticket: "Titre"\n    current_priority: P3\n'
        '    received_at: "2030-03-04 09:00"\n    message: "Texte"\n' + lines,
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize(
    ("written", "read"),
    [
        ("none", "none"),
        ("2030-03-05", "2030-03-05"),
        ('"2030-03-05 10:00"', "2030-03-05 10:00"),
        ("2030-03-05 10:00:00", "2030-03-05 10:00"),
    ],
)
def test_labels_are_read(tmp_path, written, read):
    [case] = cases.load_messages(write_messages(tmp_path, expected_deadline=written))
    assert case.expected_deadline == read
    assert case.expected_escalate is True


@pytest.mark.parametrize(
    ("labels", "reason"),
    [
        ({"expected_priority": ""}, "expected_priority non remplie"),
        ({"expected_priority": "P9"}, "expected_priority invalide"),
        ({"expected_deadline": ""}, "expected_deadline non remplie"),
        ({"expected_deadline": "vendredi"}, "expected_deadline invalide"),
    ],
)
def test_missing_or_invalid_labels_are_listed(tmp_path, labels, reason):
    path = write_messages(tmp_path, **labels)
    with pytest.raises(cases.LabelError, match=rf"{reason}.*T01"):
        cases.load_messages(path)
    assert len(cases.load_messages(path, require_labels=False)) == 1


def test_secrets_are_masked_and_the_unmasked_variant_is_only_for_changed_messages():
    secret = make_case("T01", message="mot de passe : Azerty12!")
    plain = make_case("T02")
    requests = cases.build_requests([secret, plain], include_unmasked=True)
    assert [(r.case.case_id, r.variant) for r in requests] == [
        ("T01", cases.MASKED),
        ("T01", cases.UNMASKED),
        ("T02", cases.MASKED),
    ]
    assert "Azerty12!" not in requests[0].prompt and "Azerty12!" in requests[1].prompt
    assert requests[0].input_hash != requests[1].input_hash
    assert len(cases.build_requests([secret, plain])) == 2


def test_the_public_set_is_never_sent_unmasked():
    case = make_case("A1", dataset="a", message="mot de passe : Azerty12!")
    [request] = cases.build_requests([case], include_unmasked=True)
    assert request.variant == cases.MASKED and "Azerty12!" not in request.prompt
