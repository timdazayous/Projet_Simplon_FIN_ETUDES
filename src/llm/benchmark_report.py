"""Metrics of the LLM benchmark, as a dictionary and as Markdown tables.

An invalid answer or a failed call is an error: it stays in the denominator. A case never sent
is not an error, but the report says how many are missing. Only identifiers and counts are
written, never the text of a message or of an answer.
"""

from __future__ import annotations

import math
import statistics
from collections import Counter

from src.llm.benchmark_cases import MASKED, NO_DEADLINE, UNMASKED, Case, Request
from src.llm.priority import (
    CODE_BLOCK,
    INCONSISTENT,
    INVALID,
    PRIORITIES,
    PROMPT_VERSION,
    USABLE,
    VALID,
    Answer,
    is_higher,
    parse_answer,
    parse_deadline,
)

_DATASET_TITLES = {
    "a": "Jeu A : urgent ou non (échantillon public)",
    "b": "Jeu B : messages liés à un ticket (30 messages inventés)",
}
# Shown instead of a priority when there is no usable answer.
_NO_ANSWER = {
    "missing": "non mesuré",
    "failure": "échec",
    INVALID: "réponse invalide",
    INCONSISTENT: "réponse incohérente",
}


def wilson(successes: int, total: int, z: float = 1.96) -> tuple[float, float] | None:
    """95 % confidence interval of a proportion (Wilson score), sound for small samples."""
    if total == 0:
        return None
    share = successes / total
    denominator = 1 + z**2 / total
    centre = (share + z**2 / (2 * total)) / denominator
    margin = z * math.sqrt(share * (1 - share) / total + z**2 / (4 * total**2)) / denominator
    return max(0.0, centre - margin), min(1.0, centre + margin)


def proportion(successes: int, total: int) -> dict:
    return {
        "count": successes,
        "total": total,
        "value": successes / total if total else None,
        "ci95": wilson(successes, total),
    }


def percentile(values: list[float], share: float) -> float | None:
    """Nearest-rank percentile."""
    if not values:
        return None
    return sorted(values)[max(0, math.ceil(share * len(values)) - 1)]


def _outcome(records: list[dict], model: str, request: Request) -> tuple[dict | None, str, object]:
    """(record, status, answer) of a request: a success wins over a later or earlier failure."""
    found = [
        r
        for r in records
        if r["model"] == model
        and r["case_id"] == request.case.case_id
        and r["variant"] == request.variant
        and r["prompt_version"] == PROMPT_VERSION
        and r["input_hash"] == request.input_hash
        and r["status"] in ("ok", "error")
    ]
    if not found:
        return None, "missing", None
    successes = [r for r in found if r["status"] == "ok"]
    if not successes:
        return found[-1], "failure", None
    record = successes[-1]
    status, answer = parse_answer(record["response_text"], request.case.current_priority)
    return record, status, answer


def evaluate(records: list[dict], model: str, requests: list[Request]) -> dict:
    """Metrics of one model on the masked requests of one data set."""
    requests = [r for r in requests if r.variant == MASKED]
    dataset = requests[0].case.dataset
    outcomes = [(r.case, *_outcome(records, model, r)) for r in requests]
    measured = [o for o in outcomes if o[2] != "missing"]
    statuses = Counter(status for _, _, status, _ in measured)
    ok_records = [record for _, record, status, _ in measured if status != "failure"]
    ids = {r.case.case_id for r in requests}
    own = [
        r
        for r in records
        if r["model"] == model and r["prompt_version"] == PROMPT_VERSION and r["case_id"] in ids
    ]

    matrix = Counter(tp=0, fn=0, fp=0, tn=0)
    for case, _, _, answer in measured:
        expected = case.expected_escalate
        # Without a usable answer, the prediction counts as the wrong one.
        predicted = answer.escalate if answer else not expected
        matrix[("t" if predicted == expected else "f") + ("p" if predicted else "n")] += 1

    latencies = [r["latency_ms"] for r in ok_records]
    result = {
        "model": model,
        "cases": len(requests),
        "measured": len(measured),
        "missing": len(requests) - len(measured),
        "confusion": dict(matrix),
        "precision": proportion(matrix["tp"], matrix["tp"] + matrix["fp"]),
        "recall": proportion(matrix["tp"], matrix["tp"] + matrix["fn"]),
        "accuracy": proportion(matrix["tp"] + matrix["tn"], len(measured)),
        "answers": {key: statuses[key] for key in (VALID, CODE_BLOCK, INVALID, INCONSISTENT)},
        "usable_json": proportion(sum(statuses[key] for key in USABLE), len(measured)),
        "failures": statuses["failure"],
        "rate_limit_hits": sum(r.get("rate_limit_hits", 0) for r in own),
        "latency_median_ms": statistics.median(latencies) if latencies else None,
        "latency_p95_ms": percentile(latencies, 0.95),
        "input_tokens_mean": _mean([r["input_tokens"] for r in ok_records]),
        "output_tokens_mean": _mean([r["output_tokens"] for r in ok_records]),
        "min_free_ram_mb": min(
            (r["min_free_ram_mb"] for r in own if "min_free_ram_mb" in r), default=None
        ),
    }
    if dataset == "b":
        result.update(_priority_and_deadline(measured))
    return result


def _mean(values: list[float]) -> float | None:
    return statistics.mean(values) if values else None


def _priority_and_deadline(measured: list[tuple]) -> dict:
    counts = Counter()
    for case, _, _, answer in measured:
        _score_priority(case, answer, counts)
        _score_deadline(case, answer, counts)
    total = len(measured)
    return {
        "priority_exact": proportion(counts["exact"], total),
        "priority_off_by_one": proportion(counts["off_by_one"], total),
        "priority_off_by_more": proportion(counts["off_by_more"], total),
        "priority_underestimated": proportion(counts["underestimated"], total),
        "deadline_day": proportion(counts["day"], total),
        "deadline_day_when_expected": proportion(counts["expected_day"], counts["expected"]),
        "deadline_time_when_expected": proportion(counts["time"], counts["timed"]),
    }


def _score_priority(case: Case, answer: Answer | None, counts: Counter) -> None:
    if answer is None:
        # No proposal: the ticket keeps its priority, which may be too low.
        counts["underestimated"] += is_higher(case.expected_priority, case.current_priority)
        return
    gap = PRIORITIES.index(answer.priority) - PRIORITIES.index(case.expected_priority)
    counts["exact"] += gap == 0
    counts["off_by_one"] += abs(gap) == 1
    counts["off_by_more"] += abs(gap) > 1
    counts["underestimated"] += gap > 0


def _score_deadline(case: Case, answer: Answer | None, counts: Counter) -> None:
    expected = None
    if case.expected_deadline != NO_DEADLINE:
        expected = parse_deadline(case.expected_deadline)
    predicted = parse_deadline(answer.deadline) if answer and answer.deadline else None
    same_day = (
        answer is not None
        and (predicted is None) == (expected is None)
        and (expected is None or predicted.date() == expected.date())
    )
    counts["day"] += same_day
    if expected is None:
        return
    counts["expected"] += 1
    counts["expected_day"] += same_day
    if ":" in case.expected_deadline:
        counts["timed"] += 1
        counts["time"] += same_day and ":" in answer.deadline and predicted == expected


def masking_effect(records: list[dict], models: list[str], requests: list[Request]) -> list[dict]:
    """Priority proposed with and without masking, for the messages that masking changes."""
    masked = {r.case.case_id: r for r in requests if r.variant == MASKED}
    rows = []
    for model in models:
        for raw in (r for r in requests if r.variant == UNMASKED):
            case = raw.case
            row = {
                "model": model,
                "case_id": case.case_id,
                "current": case.current_priority,
                "expected": case.expected_priority,
            }
            for name, request in ((MASKED, masked[case.case_id]), (UNMASKED, raw)):
                _, status, answer = _outcome(records, model, request)
                row[name] = answer.priority if answer else _NO_ANSWER[status]
            rows.append(row)
    return rows


def build_report(records: list[dict], models: list[str], requests: list[Request]) -> dict:
    datasets = {}
    for dataset in sorted({r.case.dataset for r in requests}):
        selected = [r for r in requests if r.case.dataset == dataset]
        datasets[dataset] = {
            "case_ids": [r.case.case_id for r in selected if r.variant == MASKED],
            "models": [evaluate(records, model, selected) for model in models],
        }
    others = Counter(r["prompt_version"] for r in records if r["prompt_version"] != PROMPT_VERSION)
    hashes = {(r.case.case_id, r.variant): r.input_hash for r in requests}
    stale = sum(
        r["prompt_version"] == PROMPT_VERSION
        and (r["case_id"], r["variant"]) in hashes
        and r["input_hash"] != hashes[r["case_id"], r["variant"]]
        for r in records
    )
    return {
        "prompt_version": PROMPT_VERSION,
        "ignored_prompt_versions": dict(others),
        "stale_results": stale,
        "datasets": datasets,
        "masking_effect": masking_effect(records, models, requests),
    }


def _share(item: dict) -> str:
    if item["value"] is None:
        return "-"
    low, high = item["ci95"]
    return f"{item['value']:.0%} ({item['count']}/{item['total']}, IC 95 % {low:.0%} à {high:.0%})"


def _number(value: float | None) -> str:
    return "-" if value is None else f"{value:.0f}"


def _rows(dataset: str) -> list[tuple[str, object]]:
    """Label and cell of each line of the table of a data set."""
    rows = [
        ("Effectif mesuré", lambda m: f"{m['measured']}/{m['cases']}"),
        ("Vrais positifs (escalade)", lambda m: m["confusion"]["tp"]),
        ("Faux négatifs (escalade manquée)", lambda m: m["confusion"]["fn"]),
        ("Faux positifs (fausse escalade)", lambda m: m["confusion"]["fp"]),
        ("Vrais négatifs", lambda m: m["confusion"]["tn"]),
        ("Précision", lambda m: _share(m["precision"])),
        ("Rappel", lambda m: _share(m["recall"])),
        ("Exactitude", lambda m: _share(m["accuracy"])),
    ]
    if dataset == "b":
        rows += [
            (label, lambda m, key=key: _share(m[key]))
            for label, key in (
                ("Priorité exacte", "priority_exact"),
                ("Écart d'un niveau", "priority_off_by_one"),
                ("Écart de deux niveaux ou plus", "priority_off_by_more"),
                ("Priorité sous-estimée", "priority_underestimated"),
                ("Échéance : bon jour ou bonne absence", "deadline_day"),
                ("Échéance attendue : bon jour", "deadline_day_when_expected"),
                ("Heure attendue : jour et heure exacts", "deadline_time_when_expected"),
            )
        ]
    rows += [
        ("Réponses utilisables", lambda m: _share(m["usable_json"])),
        ("JSON valide directement", lambda m: m["answers"][VALID]),
        ("JSON récupéré d'un bloc de code", lambda m: m["answers"][CODE_BLOCK]),
        ("Réponses invalides", lambda m: m["answers"][INVALID]),
        ("Réponses incohérentes", lambda m: m["answers"][INCONSISTENT]),
        ("Échecs d'appel", lambda m: m["failures"]),
        ("Erreurs 429", lambda m: m["rate_limit_hits"]),
        ("Latence médiane (ms)", lambda m: _number(m["latency_median_ms"])),
        ("Latence p95 (ms)", lambda m: _number(m["latency_p95_ms"])),
        ("Tokens en entrée (moyenne)", lambda m: _number(m["input_tokens_mean"])),
        ("Tokens en sortie (moyenne)", lambda m: _number(m["output_tokens_mean"])),
        ("RAM libre minimale (Mo)", lambda m: _number(m["min_free_ram_mb"])),
    ]
    return rows


def _table(header: list[str], lines: list[list[object]]) -> list[str]:
    rows = [header, ["---"] * len(header), *lines]
    return ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]


def to_markdown(report: dict) -> str:
    out = ["# Résultats du benchmark LLM", "", f"Version du prompt : `{report['prompt_version']}`."]
    for version, count in report["ignored_prompt_versions"].items():
        out += [
            "",
            f"**Attention** : {count} résultats d'une autre version du prompt (`{version}`) "
            "sont ignorés ; des versions différentes ne sont pas comparables.",
        ]
    if report["stale_results"]:
        out += [
            "",
            f"**Attention** : {report['stale_results']} résultats ignorés, car le texte envoyé a "
            "changé depuis (message ou masquage).",
        ]
    for dataset, content in report["datasets"].items():
        models = content["models"]
        out += ["", f"## {_DATASET_TITLES[dataset]}", ""]
        if any(m["missing"] for m in models):
            out += ["**Mesure incomplète** : voir la ligne « Effectif mesuré ».", ""]
        lines = [[label, *(cell(m) for m in models)] for label, cell in _rows(dataset)]
        out += _table(["Mesure", *(m["model"] for m in models)], lines)
    if report["masking_effect"]:
        out += ["", "## Effet du masquage (messages inventés modifiés par le masquage)", ""]
        out += _table(
            ["Modèle", "Cas", "Actuelle", "Attendue", "Avec masquage", "Sans masquage"],
            [list(row.values()) for row in report["masking_effect"]],
        )
    return "\n".join(out) + "\n"
