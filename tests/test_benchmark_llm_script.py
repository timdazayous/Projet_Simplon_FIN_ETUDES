"""Tests of the command line (invented data, nothing sent)."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "benchmark_llm.py"
spec = importlib.util.spec_from_file_location("benchmark_llm", SCRIPT)
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)


@pytest.fixture
def messages(tmp_path, monkeypatch):
    path = tmp_path / "messages.yaml"
    path.write_text(
        'messages:\n  - id: T01\n    ticket: "Titre"\n    current_priority: P3\n'
        '    received_at: "2030-03-04 09:00"\n    message: "Texte"\n'
        "    expected_priority:\n    expected_deadline:\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(cli, "MESSAGES_PATH", path)
    monkeypatch.setattr(cli, "load_dotenv", lambda *a: pytest.fail("no .env in tests"))
    return path


def test_dry_run_sends_nothing_and_warns_about_labels(tmp_path, messages, capsys):
    argv = ["run", "--sets", "b", "--dry-run", "--output", str(tmp_path)]
    assert cli.main(argv) == 0
    out = capsys.readouterr().out
    assert "1 à envoyer" in out and "expected_priority non remplie : T01" in out
    assert not (tmp_path / "results.jsonl").exists()


@pytest.mark.parametrize("command", ["run", "report"])
def test_set_b_is_refused_without_labels(tmp_path, messages, capsys, command):
    assert cli.main([command, "--sets", "b", "--output", str(tmp_path)]) == 1
    assert "T01" in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == [messages]


def test_report_files_are_written(tmp_path, messages):
    text = messages.read_text(encoding="utf-8")
    text = text.replace("expected_priority:", "expected_priority: P2")
    messages.write_text(
        text.replace("expected_deadline:", "expected_deadline: none"), encoding="utf-8"
    )
    assert cli.main(["report", "--sets", "b", "--output", str(tmp_path)]) == 0
    assert (tmp_path / "report.md").is_file() and (tmp_path / "report.json").is_file()


def test_development_split_is_set_a_only():
    assert cli.parse_args(["run", "--split", "development"]).sets == ["a"]
    with pytest.raises(SystemExit):
        cli.parse_args(["run", "--split", "development", "--sets", "b"])


def test_missing_set_a_file_is_explained(tmp_path, capsys):
    argv = ["run", "--sets", "a", "--dry-run", "--data", str(tmp_path / "absent.jsonl")]
    assert cli.main(argv) == 1
    assert "introuvable" in capsys.readouterr().out
