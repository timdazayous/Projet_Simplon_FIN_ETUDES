"""Invented cases and answers shared by the benchmark tests (never the benchmark messages)."""

import json
from datetime import datetime

from src.llm.benchmark_cases import Case


def make_case(case_id="T01", current="P3", expected="P2", deadline="none", **changes) -> Case:
    values = {
        "dataset": "b",
        "case_id": case_id,
        "title": "Ticket de test",
        "current_priority": current,
        "received_at": datetime(2030, 3, 4, 9, 0),
        "message": f"Message de test {case_id}",
        "expected_escalate": expected < current,
        "expected_priority": expected,
        "expected_deadline": deadline,
    }
    return Case(**{**values, **changes})


def answer_text(priority="P2", escalate=True, deadline=None) -> str:
    return json.dumps(
        {
            "escalate": escalate,
            "priority": priority,
            "deadline": deadline,
            "justification": "Phrase de test.",
        }
    )
