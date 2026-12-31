"""Cases of the LLM benchmark (Issue #130) and the requests sent for them.

- Set A: a stratified sample of the public "support urgency" set (urgent or not).
- Set B: the 30 invented messages of ``config/benchmark/priority_messages.yaml``, labelled by
  the developer (the human reference).
"""

from __future__ import annotations

import hashlib
import json
import random
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import yaml

from src.data.pseudonymize import MIN_KEY_LENGTH, Pseudonymizer
from src.llm.priority import PRIORITIES, build_prompt, is_higher, parse_deadline

SEED = 130
SAMPLE_SIZE = 100
SPLITS = ("test", "development")
NO_DEADLINE = "none"
MASKED = "masked"
UNMASKED = "unmasked"

# Set A has neither ticket nor priority: the same neutral context is used for every message.
NEUTRAL_TITLE = "Demande d'assistance informatique"
NEUTRAL_PRIORITY = "P3"
NEUTRAL_RECEIVED_AT = datetime(2027, 1, 11, 9, 0)


class LabelError(ValueError):
    """Set B has missing or invalid labels."""


@dataclass(frozen=True)
class Case:
    dataset: str  # "a" or "b"
    case_id: str
    title: str
    current_priority: str
    received_at: datetime
    message: str
    expected_escalate: bool | None = None
    expected_priority: str | None = None  # set B only
    expected_deadline: str | None = None  # set B only: "none", a date, or a date and a time


@dataclass(frozen=True)
class Request:
    """One prompt to send: a case, masked or not."""

    case: Case
    variant: str
    prompt: str

    @property
    def input_hash(self) -> str:
        """Fingerprint of the prompt: a result is only reused for exactly the same input."""
        return hashlib.sha256(self.prompt.encode("utf-8")).hexdigest()[:16]


def sample_urgency(
    path: Path, split: str = "test", size: int = SAMPLE_SIZE, seed: int = SEED
) -> list[Case]:
    """Half urgent, half not, each half spread over category and difficulty like the split."""
    with path.open(encoding="utf-8") as handle:
        rows = [json.loads(line) for line in handle if line.strip()]
    strata: dict[str, dict[tuple[str, str], list[dict]]] = {"yes": {}, "no": {}}
    for row in rows:
        if row["split"] == split:
            labels = row["original_labels"]
            key = (labels["category"], labels["difficulty"])
            strata[labels["expected"]].setdefault(key, []).append(row)

    cases = []
    for expected, groups in strata.items():
        quotas = _allocate({key: len(rows) for key, rows in groups.items()}, size // 2)
        for key, quota in quotas.items():
            ordered = sorted(groups[key], key=lambda row: row["id"])
            generator = random.Random(f"{seed}:{split}:{expected}:{key}")
            cases += [
                Case(
                    dataset="a",
                    case_id=row["id"],
                    title=NEUTRAL_TITLE,
                    current_priority=NEUTRAL_PRIORITY,
                    received_at=NEUTRAL_RECEIVED_AT,
                    message=row["body_fr"],
                    expected_escalate=expected == "yes",
                )
                for row in generator.sample(ordered, quota)
            ]
    return sorted(cases, key=lambda case: case.case_id)


def _allocate(counts: dict[tuple[str, str], int], size: int) -> dict[tuple[str, str], int]:
    """Proportional quotas that add up to ``size`` (largest remainder method)."""
    total = sum(counts.values())
    if total < size:
        raise ValueError(f"pas assez de cas : {total} disponibles pour {size} demandés")
    quotas = {key: count * size // total for key, count in counts.items()}
    by_remainder = sorted(counts, key=lambda key: (-(counts[key] * size % total), key))
    for key in by_remainder[: size - sum(quotas.values())]:
        quotas[key] += 1
    return quotas


def load_messages(path: Path, *, require_labels: bool = True) -> list[Case]:
    """Read set B. With ``require_labels``, every label must be filled and valid."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    cases, errors = [], defaultdict(list)
    for item in data["messages"]:
        priority = item.get("expected_priority")
        deadline = _normalise_deadline(item.get("expected_deadline"))
        if priority in (None, ""):
            errors["expected_priority non remplie"].append(item["id"])
        elif priority not in PRIORITIES:
            errors["expected_priority invalide (P1 à P4)"].append(item["id"])
            priority = None
        if item.get("expected_deadline") in (None, ""):
            errors["expected_deadline non remplie (écrire none s'il n'y en a pas)"].append(
                item["id"]
            )
        elif deadline is None:
            errors["expected_deadline invalide"].append(item["id"])
        current = item["current_priority"]
        cases.append(
            Case(
                dataset="b",
                case_id=item["id"],
                title=item["ticket"],
                current_priority=current,
                received_at=datetime.strptime(item["received_at"], "%Y-%m-%d %H:%M"),
                message=item["message"],
                expected_escalate=is_higher(priority, current) if priority else None,
                expected_priority=priority or None,
                expected_deadline=deadline,
            )
        )
    if errors and require_labels:
        details = "\n".join(f"- {reason} : {', '.join(ids)}" for reason, ids in errors.items())
        raise LabelError(f"Jeu B non mesurable, étiquettes à corriger dans {path} :\n{details}")
    return cases


def _normalise_deadline(value: object) -> str | None:
    """ "none", "AAAA-MM-JJ" or "AAAA-MM-JJ HH:MM"; None when empty or invalid.

    YAML turns an unquoted date into a date object, hence the two first branches.
    """
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, date):
        return value.isoformat()
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.lower() == NO_DEADLINE:
        return NO_DEADLINE
    return text if parse_deadline(text) else None


def build_requests(cases: list[Case], *, include_unmasked: bool = False) -> list[Request]:
    """One masked request per case, as in production.

    With ``include_unmasked``, the invented messages of set B that masking changes are also
    sent unmasked, to measure the effect of masking (Issue #132). Never for set A.
    """
    # The key only serves pseudonyms, which are not used here: masking does not depend on it.
    masker = Pseudonymizer("0" * MIN_KEY_LENGTH)
    requests = []
    for case in cases:
        title = masker.mask_text(case.title).text
        message = masker.mask_text(case.message).text
        prompt = build_prompt(title, case.current_priority, case.received_at, message)
        requests.append(Request(case, MASKED, prompt))
        if (
            include_unmasked
            and case.dataset == "b"
            and (title, message)
            != (
                case.title,
                case.message,
            )
        ):
            raw = build_prompt(case.title, case.current_priority, case.received_at, case.message)
            requests.append(Request(case, UNMASKED, raw))
    return requests
