"""Tests of the benchmark runner: fake provider, fake clock, no network, no real wait."""

from types import SimpleNamespace

import httpx2 as httpx
import openai
import pytest
from llm_benchmark_helpers import answer_text, make_case

from src.llm import LLMClient
from src.llm import benchmark as bench
from src.llm.benchmark_cases import build_requests

GROQ_MODEL = "groq:vendor/model-x"
OLLAMA_MODEL = "ollama:small:4b"
ENV = {
    "GROQ_API_KEY": "fake-key",
    "GROQ_BASE_URL": "https://groq.example/v1",
    "GROQ_MODEL": "default",
    "OLLAMA_BASE_URL": "http://localhost:11434/v1",
    "OLLAMA_MODEL": "default",
    "LLM_FALLBACK_PROVIDER": "ollama",
}


def api_error(kind, status, headers=None, message="refused", body=None):
    request = httpx.Request("POST", "https://groq.example/v1/chat/completions")
    response = httpx.Response(status, headers=headers or {}, request=request)
    return kind(message, response=response, body=body)


def per_minute():
    return api_error(openai.RateLimitError, 429, {"retry-after": "7"})


def per_day():
    return api_error(openai.RateLimitError, 429, message="limit on requests per day (RPD)")


def reply(text=None):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=text or answer_text()))],
        usage=SimpleNamespace(prompt_tokens=500, completion_tokens=100),
    )


class Fake:
    """Fake provider, clock and memory around a Runner."""

    def __init__(self, tmp_path, outcomes=(), memory=8000, **limits):
        self.outcomes = list(outcomes)
        self.calls = []
        self.sleeps = []
        self.lines = []
        self.now = 0.0
        self.memory = memory
        self.store = bench.ResultStore(tmp_path / "results.jsonl")
        self.runner = bench.Runner(
            self.store,
            self.client,
            sleep=self.sleep,
            clock=lambda: self.now,
            memory_probe=lambda: self.memory,
            echo=self.lines.append,
            **limits,
        )

    def client(self, model):
        sdk = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=self.create)))
        return LLMClient(bench.benchmark_config(model, ENV), client_factory=lambda _: sdk)

    def create(self, **kwargs):
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0) if self.outcomes else reply()
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def requests(count=2):
    return build_requests([make_case(f"T{number:02d}") for number in range(count)])


def test_config_has_one_provider_and_no_retry_inside_the_client():
    config = bench.benchmark_config(OLLAMA_MODEL, ENV)
    assert (config.primary.name, config.primary.model) == ("ollama", "small:4b")
    assert config.fallback is None and config.max_retries == 0


@pytest.mark.parametrize("spec", ["model", "openai:model", "groq:"])
def test_model_spec_is_checked(spec):
    with pytest.raises(ValueError):
        bench.split_model(spec)


def test_results_are_stored_and_not_redone(tmp_path):
    fake = Fake(tmp_path)
    assert fake.runner.run_model(GROQ_MODEL, requests()) == 0
    assert fake.calls[0]["temperature"] == 0.0
    assert fake.calls[0]["model"] == "vendor/model-x"
    record = bench.ResultStore(fake.store.path).records[0]
    assert (record["status"], record["input_tokens"], record["rate_limit_hits"]) == ("ok", 500, 0)

    again = Fake(tmp_path)
    again.runner.run_model(GROQ_MODEL, requests())
    assert again.calls == []
    again.runner.run_model(OLLAMA_MODEL, requests())  # another model is not done
    assert len(again.calls) == 2


def test_limit_and_changed_input(tmp_path):
    fake = Fake(tmp_path)
    fake.runner.run_model(GROQ_MODEL, requests(3), limit=2)
    assert len(fake.calls) == 2
    changed = build_requests([make_case("T00", message="Autre texte")])
    assert not fake.store.is_done(GROQ_MODEL, changed[0])


def test_a_cut_line_does_not_break_the_file(tmp_path):
    path = tmp_path / "results.jsonl"
    path.write_text('{"model": "cut', encoding="utf-8")
    bench.ResultStore(path).append({"status": "ok"})
    assert bench.ResultStore(path).records == [{"status": "ok"}]


def test_minute_limit_is_retried_and_counted(tmp_path):
    fake = Fake(tmp_path, [per_minute()])
    fake.runner.run_model(GROQ_MODEL, requests(1))
    [record] = fake.store.records
    assert (record["status"], record["rate_limit_hits"]) == ("ok", 1)
    assert "error_code" not in record and 7 in fake.sleeps


@pytest.mark.parametrize(
    "error",
    [
        per_day(),
        api_error(openai.RateLimitError, 429, {"x-ratelimit-remaining-requests": "0"}),
        api_error(openai.RateLimitError, 429, {"retry-after": "3600"}),
    ],
)
def test_daily_quota_stops_at_once_and_can_be_resumed(tmp_path, error):
    fake = Fake(tmp_path, [reply(), error])
    with pytest.raises(bench.QuotaExhausted):
        fake.runner.run_model(GROQ_MODEL, requests(3))
    assert len(fake.calls) == 2  # no wasted retry
    assert [r["status"] for r in fake.store.records] == ["ok", "quota"]

    tomorrow = Fake(tmp_path)
    tomorrow.runner.run_model(GROQ_MODEL, requests(3))
    assert len(tomorrow.calls) == 2


def test_timeout_is_not_retried_and_failure_is_redone_later(tmp_path):
    timeout = openai.APITimeoutError(request=httpx.Request("POST", "https://groq.example"))
    fake = Fake(tmp_path, [timeout])
    assert fake.runner.run_model(GROQ_MODEL, requests(1)) == 1
    assert len(fake.calls) == 1
    assert fake.store.records[0]["status"] == "error"
    assert not fake.store.is_done(GROQ_MODEL, requests(1)[0])


def test_server_errors_are_retried_then_the_model_is_abandoned(tmp_path):
    errors = [api_error(openai.InternalServerError, 503) for _ in range(100)]
    fake = Fake(tmp_path, errors)
    assert fake.runner.run_model(GROQ_MODEL, requests(10)) == bench.MAX_CONSECUTIVE_FAILURES
    assert len(fake.calls) == bench.MAX_CONSECUTIVE_FAILURES * bench.MAX_ATTEMPTS


def test_refused_parameter_is_a_clear_error_without_the_provider_message(tmp_path):
    error = api_error(
        openai.BadRequestError, 400, message="texte du client", body={"param": "temperature"}
    )
    fake = Fake(tmp_path, [error])
    with pytest.raises(bench.ModelRejected, match="HTTP 400, paramètre temperature") as raised:
        fake.runner.run_model(GROQ_MODEL, requests(2))
    assert "texte du client" not in str(raised.value)
    assert len(fake.calls) == 1


def test_no_message_text_is_printed(tmp_path):
    fake = Fake(tmp_path)
    fake.runner.run_model(GROQ_MODEL, requests(2))
    assert not any("Message de test" in line for line in fake.lines)


def test_requests_per_minute_and_tokens_per_minute_are_respected():
    clock = SimpleNamespace(now=0.0)
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        clock.now += seconds

    pacer = bench.Pacer(3, 1000, sleep, lambda: clock.now)
    for _ in range(3):
        pacer.wait(100)
    assert sleeps == []
    pacer.wait(100)  # fourth request of the minute
    assert sleeps == [60]
    pacer.correct(950)
    pacer.wait(100)  # too many tokens
    assert sleeps == [60, 60]
    pacer = bench.Pacer(3, 1000, sleep, lambda: clock.now)
    pacer.wait(5000)  # larger than the limit: must not wait forever
    assert sleeps == [60, 60]


def test_local_model_is_not_called_below_one_gigabyte(tmp_path):
    fake = Fake(tmp_path, memory=900)
    with pytest.raises(bench.LowMemory):
        fake.runner.run_model(OLLAMA_MODEL, requests(2))
    assert fake.calls == []


def test_memory_falling_during_a_call_stops_after_saving_it(tmp_path):
    fake = Fake(tmp_path)

    def create(**kwargs):
        fake.memory = 700
        return reply()

    fake.create = create
    with pytest.raises(bench.LowMemory):
        fake.runner.run_model(OLLAMA_MODEL, requests(2))
    [record] = fake.store.records
    assert (record["status"], record["min_free_ram_mb"]) == ("ok", 700)


def test_memory_is_not_checked_for_groq(tmp_path):
    fake = Fake(tmp_path, memory=10)
    fake.runner.run_model(GROQ_MODEL, requests(1))
    assert "min_free_ram_mb" not in fake.store.records[0]
