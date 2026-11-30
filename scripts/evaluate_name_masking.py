"""Compare the person-name detectors (Issue #59).

Usage:
    uv run --group ner python scripts/evaluate_name_masking.py
    uv run --group ner python scripts/evaluate_name_masking.py --tickets 600 --seed 7

Two evaluation sets, both without any real data:
- hand-written cases (``tests/fixtures/name_cases.json``), names between ``[[ ]]``;
- tickets of the project generator (``src/data/generator.py``), whose fictitious names are known.

Metrics, per detector: recall (expected names found), false positives (spans that cover no
expected name), duration per text, peak memory of the process. The table is printed in Markdown.
Texts are never logged: only counts.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.data.fictive import FIRST_NAMES, LAST_NAMES  # noqa: E402
from src.data.generator import generate  # noqa: E402
from src.data.name_masking import (  # noqa: E402
    Detector,
    NerDetector,
    NerUnavailableError,
    combined_spans,
    first_name_spans,
    propagate,
    rule_spans,
)
from src.data.pseudonymize import Pseudonymizer  # noqa: E402

CASES_PATH = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "name_cases.json"
Range = tuple[int, int]


def parse_markup(marked: str) -> tuple[str, list[Range]]:
    """``"Merci,\\n[[Sophie Lanterval]]"`` -> (clean text, [(start, end)])."""
    text: list[str] = []
    ranges: list[Range] = []
    position = 0
    for part in re.split(r"(\[\[|\]\])", marked):
        if part == "[[":
            start = sum(len(t) for t in text)
            position = start
        elif part == "]]":
            ranges.append((position, sum(len(t) for t in text)))
        else:
            text.append(part)
    return "".join(text), ranges


def peak_memory_mb() -> float:
    """Peak resident memory of this process, in MB (Windows or Linux)."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [  # noqa: RUF012
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = Counters()
        counters.cb = ctypes.sizeof(Counters)
        kernel32, psapi = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
        psapi.GetProcessMemoryInfo(
            kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb
        )
        return counters.PeakWorkingSetSize / 1e6
    import resource

    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def overlaps(a: Range, b: Range) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def score(cases: list[tuple[str, list[Range]]], detector: Detector) -> dict[str, float]:
    expected = found = false_positives = 0
    start = time.perf_counter()
    for text, ranges in cases:
        spans = detector(text)
        expected += len(ranges)
        found += sum(1 for r in ranges if any(overlaps(r, s) for s in spans))
        false_positives += sum(1 for s in spans if not any(overlaps(s, r) for r in ranges))
    elapsed = time.perf_counter() - start
    return {
        "expected": expected,
        "found": found,
        "recall": found / expected if expected else 1.0,
        "false_positives": false_positives,
        "ms_per_text": 1000 * elapsed / len(cases),
    }


def generator_cases(count: int, seed: int) -> list[tuple[str, list[Range]]]:
    """Generated tickets; e-mails and phones are masked first, as in the pipeline."""
    tickets, _ = generate(seed=seed, n_tickets=count, n_alerts=1)
    base = Pseudonymizer("x" * 32)
    names = "|".join(sorted(set(FIRST_NAMES + LAST_NAMES), key=len, reverse=True))
    name_re = re.compile(rf"(?<![\w.@-])(?:{names})(?![\w.@-])")
    cases = []
    for ticket in tickets:
        text = base.mask_text(f"{ticket['subject']}\n{ticket['body']}").text
        cases.append((text, [m.span() for m in name_re.finditer(text)]))
    return cases


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tickets", type=int, default=400, help="generated tickets")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    raw = json.loads(CASES_PATH.read_text(encoding="utf-8"))["cases"]
    hand = [parse_markup(case["text"]) for case in raw]
    generated = generator_cases(args.tickets, args.seed)
    ner = NerDetector()
    detectors: dict[str, Detector] = {
        "Règles (signature, salutation, titre)": rule_spans,
        "Règles + propagation": lambda t: propagate(t, rule_spans(t)),
        "Prénoms courants seuls": first_name_spans,
        "Règles + prénoms + propagation": lambda t: combined_spans(t),
    }
    try:
        ner([c for c, _ in hand][0])  # load the model, its time is not counted below
        before = peak_memory_mb()
        detectors["spaCy seul (PER)"] = ner
        detectors["Règles + spaCy + propagation"] = lambda t: combined_spans(t, ner)
    except NerUnavailableError as error:
        print(f"spaCy indisponible, mesures partielles : {error}")
        before = peak_memory_mb()

    print("| Méthode | Jeu | Rappel | Noms trouvés | Faux positifs | ms par texte |")
    print("|---|---|---|---|---|---|")
    for label, detector in detectors.items():
        for name, cases in (("cas écrits", hand), ("générateur", generated)):
            s = score(cases, detector)
            print(
                f"| {label} | {name} | {s['recall']:.1%} | {s['found']}/{s['expected']} | "
                f"{s['false_positives']} | {s['ms_per_text']:.2f} |"
            )
    print(
        f"\nPic mémoire du processus : {peak_memory_mb():.0f} Mo (après chargement : {before:.0f})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
