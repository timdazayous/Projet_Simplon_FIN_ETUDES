"""Run the LLM benchmark: rate limits, daily quota, resume and memory watch.

Each result is appended to a JSONL file as soon as it is known. A new run skips what has already
succeeded (same model, case, variant, prompt version and input). Nothing logged or printed here
contains the text of a message.
"""

from __future__ import annotations

import dataclasses
import json
import os
import threading
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path

import openai

from src.llm.benchmark_cases import Request
from src.llm.client import LLMClient, LLMError
from src.llm.config import PROVIDERS, LLMConfig, load_config
from src.llm.priority import PROMPT_VERSION

DEFAULT_MODELS = (
    "groq:openai/gpt-oss-20b",
    "groq:openai/gpt-oss-120b",
    "groq:qwen/qwen3.8-27b",
    "ollama:gemma3:4b",
)
TEMPERATURE = 0.0
# Free plan of Groq, per model (https://console.groq.com/docs/rate-limits).
REQUESTS_PER_MINUTE = 10
TOKENS_PER_MINUTE = 8000
REQUESTS_PER_DAY = 100
MAX_ATTEMPTS = 5
MAX_CONSECUTIVE_FAILURES = 3
MIN_FREE_RAM_MB = 1024
# A longer wait asked by the provider means that a daily quota is exhausted.
LONGEST_MINUTE_WAIT_SECONDS = 120


class QuotaExhausted(Exception):
    """The daily quota of this model is used up: resume tomorrow."""


class ModelRejected(Exception):
    """The provider refuses the request (unknown model, bad key or parameter)."""


class LowMemory(Exception):
    """Less than 1 GB of free RAM: the local model is stopped."""


def split_model(spec: str) -> tuple[str, str]:
    """("ollama", "gemma3:4b") from "ollama:gemma3:4b"."""
    provider, separator, model = spec.partition(":")
    if provider not in PROVIDERS or not separator or not model:
        raise ValueError(f"modèle attendu sous la forme fournisseur:modèle, reçu {spec!r}")
    return provider, model


def benchmark_config(spec: str, env: Mapping[str, str]) -> LLMConfig:
    """One provider, one model, no fallback, and no retry inside the client."""
    provider, model = split_model(spec)
    values = dict(env)
    values.update(
        {
            "LLM_PROVIDER": provider,
            "LLM_FALLBACK_PROVIDER": "",
            f"{provider.upper()}_MODEL": model,
        }
    )
    # Retries are done by the benchmark, which must count 429s and protect the daily quota.
    return dataclasses.replace(load_config(values), max_retries=0)


class ResultStore:
    """Append-only JSONL file of results."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.records = self._read()

    def _read(self) -> list[dict]:
        if not self.path.is_file():
            return []
        records = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                records.append(json.loads(line))
            except ValueError:  # line cut by an interrupted run: measured again
                continue
        return records

    def append(self, record: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a+b") as handle:
            if handle.seek(0, os.SEEK_END):
                handle.seek(-1, os.SEEK_END)
                if handle.read(1) != b"\n":  # do not glue to a cut line
                    handle.write(b"\n")
            handle.write((json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8"))
        self.records.append(record)

    def is_done(self, model: str, request: Request) -> bool:
        return any(
            record["status"] == "ok" and matches(record, model, request) for record in self.records
        )


def matches(record: dict, model: str, request: Request) -> bool:
    return (
        record["model"] == model
        and record["case_id"] == request.case.case_id
        and record["variant"] == request.variant
        and record["prompt_version"] == PROMPT_VERSION
        and record["input_hash"] == request.input_hash
    )


class Pacer:
    """Stay under the requests and tokens allowed in any window of 60 seconds."""

    def __init__(
        self,
        requests_per_minute: int = REQUESTS_PER_MINUTE,
        tokens_per_minute: int = TOKENS_PER_MINUTE,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.requests_per_minute = requests_per_minute
        self.tokens_per_minute = tokens_per_minute
        self._sleep = sleep
        self._clock = clock
        self._window: list[list[float]] = []  # [time, tokens] of the recent requests

    def wait(self, tokens: int) -> None:
        """Wait until one more request of about ``tokens`` tokens is allowed."""
        while True:
            now = self._clock()
            self._window = [event for event in self._window if now - event[0] < 60]
            used = sum(event[1] for event in self._window)
            # An empty window always passes, even for a request larger than the limit.
            if not self._window or (
                len(self._window) < self.requests_per_minute
                and used + tokens <= self.tokens_per_minute
            ):
                self._window.append([now, tokens])
                return
            self._sleep(self._window[0][0] + 60 - now)

    def correct(self, tokens: int) -> None:
        """Replace the estimate of the last request by what it really consumed."""
        self._window[-1][1] = tokens


def free_ram_mb() -> float:
    import psutil  # development and data dependency groups only

    return psutil.virtual_memory().available / 1024**2


class MemoryWatch:
    """Lowest free RAM seen while the block runs."""

    def __init__(self, probe: Callable[[], float], interval: float = 0.5) -> None:
        self._probe = probe
        self._interval = interval
        self._stop = threading.Event()
        self.minimum = float("inf")

    def _sample(self) -> None:
        self.minimum = min(self.minimum, self._probe())

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            self._sample()

    def __enter__(self) -> MemoryWatch:
        self._sample()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._stop.set()
        self._thread.join()
        self._sample()


def estimate_tokens(prompt: str) -> int:
    """Rough size of a request, answer and reasoning included, before knowing the real one."""
    return len(prompt) // 3 + 500


def is_daily_quota(error: openai.RateLimitError) -> bool:
    """A daily limit (requests or tokens), as opposed to a limit per minute."""
    headers = error.response.headers
    # For Groq, this header always counts the requests per day.
    if headers.get("x-ratelimit-remaining-requests") == "0":
        return True
    if (_retry_after(error) or 0) > LONGEST_MINUTE_WAIT_SECONDS:
        return True
    # The message is only searched, never logged.
    message = str(error).lower()
    return "per day" in message or "(rpd)" in message or "(tpd)" in message


def _retry_after(error: openai.APIStatusError) -> float | None:
    try:
        return float(error.response.headers.get("retry-after", ""))
    except ValueError:
        return None


class Runner:
    """Measure the requests of one or several models."""

    def __init__(
        self,
        store: ResultStore,
        make_client: Callable[[str], LLMClient],
        *,
        requests_per_minute: int = REQUESTS_PER_MINUTE,
        tokens_per_minute: int = TOKENS_PER_MINUTE,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        memory_probe: Callable[[], float] = free_ram_mb,
        echo: Callable[[str], None] = print,
    ) -> None:
        self.store = store
        self._make_client = make_client
        self._limits = (requests_per_minute, tokens_per_minute)
        self._sleep = sleep
        self._clock = clock
        self._memory_probe = memory_probe
        self._echo = echo

    def run_model(self, model: str, requests: list[Request], limit: int | None = None) -> int:
        """Send what is not done yet, ``limit`` requests at most. Returns the number of failures."""
        provider, _ = split_model(model)
        pending = [r for r in requests if not self.store.is_done(model, r)]
        self._echo(f"{model} : {len(requests) - len(pending)} déjà faites, {len(pending)} à faire")
        pending = pending[:limit]
        if not pending:
            return 0
        client = self._make_client(model)
        pacer = Pacer(*self._limits, sleep=self._sleep, clock=self._clock)
        largest, failures, in_a_row = 0, 0, 0
        for number, request in enumerate(pending, start=1):
            tokens = max(estimate_tokens(request.prompt), largest)
            record = self._measure(model, provider, client, pacer, request, tokens)
            largest = max(largest, record.get("input_tokens", 0) + record.get("output_tokens", 0))
            ok = record["status"] == "ok"
            failures += not ok
            in_a_row = 0 if ok else in_a_row + 1
            self._echo(
                f"  {number}/{len(pending)} {request.case.case_id} {request.variant} : "
                f"{'reçu' if ok else 'échec ' + record['error_code']}"
            )
            if provider == "ollama" and record["min_free_ram_mb"] < MIN_FREE_RAM_MB:
                raise LowMemory(f"RAM libre descendue à {record['min_free_ram_mb']:.0f} Mo")
            if in_a_row >= MAX_CONSECUTIVE_FAILURES:
                self._echo(f"{model} : {in_a_row} échecs de suite, modèle abandonné")
                break
        return failures

    def _measure(
        self,
        model: str,
        provider: str,
        client: LLMClient,
        pacer: Pacer,
        request: Request,
        tokens: int,
    ) -> dict:
        """Measure one request and store its result, retrying transient errors."""
        record = {
            "model": model,
            "dataset": request.case.dataset,
            "case_id": request.case.case_id,
            "variant": request.variant,
            "prompt_version": PROMPT_VERSION,
            "input_hash": request.input_hash,
            "temperature": TEMPERATURE,
            "rate_limit_hits": 0,
        }
        for attempt in range(1, MAX_ATTEMPTS + 1):
            if provider == "groq":
                pacer.wait(tokens)
            try:
                result = self._call(provider, client, request.prompt, record)
            except LLMError as failure:
                error = failure.__cause__
                status = getattr(error, "status_code", None)
                record["error_code"] = str(status or type(error).__name__)
                wait = 2.0**attempt
                if isinstance(error, openai.RateLimitError):
                    record["rate_limit_hits"] += 1
                    if is_daily_quota(error):
                        self._save(record, "quota")
                        raise QuotaExhausted(model) from None
                    wait = _retry_after(error) or 60.0
                elif isinstance(error, openai.APITimeoutError):
                    break  # a model too slow stays too slow
                elif status is not None and status < 500:
                    # Only the name of the refused parameter is shown, never the message.
                    parameter = getattr(error, "param", None)
                    raise ModelRejected(
                        f"{model} : requête refusée (HTTP {status}"
                        + (f", paramètre {parameter}" if parameter else "")
                        + "). Vérifier le nom du modèle, la clé et les paramètres envoyés "
                        f"(temperature={TEMPERATURE})."
                    ) from None
                if attempt < MAX_ATTEMPTS:
                    self._sleep(wait)
                continue
            if provider == "groq":
                pacer.correct(result.input_tokens + result.output_tokens)
            record.pop("error_code", None)
            record.update(
                response_text=result.text,
                latency_ms=round(result.latency_ms, 1),
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
            )
            return self._save(record, "ok")
        return self._save(record, "error")

    def _call(self, provider: str, client: LLMClient, prompt: str, record: dict):
        if provider != "ollama":
            return client.complete(prompt, temperature=TEMPERATURE)
        free = self._memory_probe()
        if free < MIN_FREE_RAM_MB:
            raise LowMemory(f"RAM libre : {free:.0f} Mo, appel non lancé")
        watch = MemoryWatch(self._memory_probe)
        try:
            with watch:
                return client.complete(prompt, temperature=TEMPERATURE)
        finally:
            record["min_free_ram_mb"] = round(
                min(watch.minimum, record.get("min_free_ram_mb", 1e12))
            )

    def _save(self, record: dict, status: str) -> dict:
        record["status"] = status
        record["timestamp"] = datetime.now(UTC).isoformat(timespec="seconds")
        self.store.append(record)
        return record
