"""Tests of the metrics and of the report (invented cases only)."""

import pytest
from llm_benchmark_helpers import answer_text, make_case

from src.llm import benchmark_report as rep
from src.llm.benchmark_cases import build_requests
from src.llm.priority import PROMPT_VERSION

MODEL = "groq:model-x"


def record(request, text=None, status="ok", **changes):
    values = {
        "model": MODEL,
        "case_id": request.case.case_id,
        "variant": request.variant,
        "prompt_version": PROMPT_VERSION,
        "input_hash": request.input_hash,
        "status": status,
        "rate_limit_hits": 0,
    }
    if status == "ok":
        values.update(response_text=text, latency_ms=100, input_tokens=400, output_tokens=50)
    return {**values, **changes}


def test_wilson_interval():
    low, high = rep.wilson(8, 10)
    assert (round(low, 3), round(high, 3)) == (0.49, 0.943)
    assert rep.wilson(0, 0) is None
    assert rep.wilson(0, 5)[0] == 0.0 and rep.wilson(5, 5)[1] == 1.0


def test_percentile_nearest_rank():
    assert rep.percentile(list(range(1, 21)), 0.95) == 19
    assert rep.percentile([], 0.95) is None


def test_metrics_count_invalid_answers_and_failures_as_errors():
    requests = build_requests(
        [
            make_case("T1", "P3", "P2", "2030-03-05 10:00"),  # found, one level above expected
            make_case("T2", "P3", "P3"),  # true negative
            make_case("T3", "P3", "P1"),  # invalid answer
            make_case("T4", "P3", "P3"),  # failed call
            make_case("T5", "P4", "P2"),  # never sent
        ]
    )
    records = [
        record(requests[0], answer_text("P1", True, "2030-03-05 10:00"), latency_ms=200),
        record(requests[1], answer_text("P3", False), rate_limit_hits=2),
        record(requests[2], "pas du JSON", latency_ms=300),
        record(requests[3], status="error"),
        record(requests[0], status="quota", rate_limit_hits=1),
    ]
    result = rep.evaluate(records, MODEL, requests)
    assert (result["cases"], result["measured"], result["missing"]) == (5, 4, 1)
    assert result["confusion"] == {"tp": 1, "fn": 1, "fp": 1, "tn": 1}
    assert result["precision"]["value"] == 0.5 and result["recall"]["value"] == 0.5
    assert result["priority_exact"]["count"] == 1
    assert result["priority_off_by_one"]["count"] == 1
    assert result["priority_underestimated"] == rep.proportion(1, 4)  # T3 stays in P3
    assert result["deadline_day"] == rep.proportion(2, 4)
    assert result["deadline_time_when_expected"] == rep.proportion(1, 1)
    assert result["usable_json"] == rep.proportion(2, 4)
    assert (result["failures"], result["rate_limit_hits"]) == (1, 3)
    assert (result["latency_median_ms"], result["latency_p95_ms"]) == (200, 300)
    assert result["input_tokens_mean"] == 400


@pytest.mark.parametrize(
    ("expected", "predicted", "day", "time"),
    [
        ("2030-03-05 10:00", "2030-03-05 11:00", 1, 0),
        ("2030-03-05 10:00", "2030-03-05", 1, 0),
        ("2030-03-05", "2030-03-05 10:00", 1, None),
        ("2030-03-05", "2030-03-06", 0, None),
        ("2030-03-05", None, 0, None),
        ("none", "2030-03-05", 0, None),
        ("none", None, 1, None),
    ],
)
def test_deadline(expected, predicted, day, time):
    [request] = build_requests([make_case(deadline=expected)])
    result = rep.evaluate([record(request, answer_text(deadline=predicted))], MODEL, [request])
    assert result["deadline_day"]["count"] == day
    if time is not None:
        assert result["deadline_time_when_expected"]["count"] == time


def test_report_flags_old_results_and_never_prints_texts():
    requests = build_requests(
        [make_case("T1", message="mot de passe : Azerty12!")], include_unmasked=True
    )
    records = [
        record(requests[0], answer_text("P2")),
        record(requests[1], answer_text("P1")),
        record(requests[0], answer_text(), prompt_version="v0-old"),
        record(requests[0], answer_text(), input_hash="other"),
    ]
    report = rep.build_report(records, [MODEL], requests)
    assert report["ignored_prompt_versions"] == {"v0-old": 1}
    assert report["stale_results"] == 1
    assert report["datasets"]["b"]["case_ids"] == ["T1"]
    [row] = report["masking_effect"]
    assert (row["masked"], row["unmasked"]) == ("P2", "P1")
    markdown = rep.to_markdown(report)
    assert "v0-old" in markdown and "Effet du masquage" in markdown
    for text in ("Azerty12", "Phrase de test", "Ticket de test"):
        assert text not in markdown and text not in str(report)


def test_report_of_a_model_without_results():
    requests = build_requests([make_case()])
    report = rep.build_report([], [MODEL], requests)
    assert "Mesure incomplète" in rep.to_markdown(report)
