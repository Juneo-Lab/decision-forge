import json
import tomllib

import pytest
from typer.testing import CliRunner

from decision_forge import __version__
from decision_forge.cli import app
from decision_forge.harness import export_harbor, replay
from decision_forge.io import write_json
from decision_forge.pipeline import build, load_run


@pytest.mark.parametrize("arguments", [["version"], ["--version"]])
def test_cli_prints_version(arguments):
    result = CliRunner().invoke(app, arguments)
    assert result.exit_code == 0
    assert result.output.strip() == __version__


def test_cli_without_arguments_still_prints_help():
    result = CliRunner().invoke(app, [])
    assert result.exit_code == 2
    assert "Usage:" in result.output
    assert "Commands" in result.output


def test_cli_full_offline_workflow(example_path, tmp_path):
    runner = CliRunner()
    assert runner.invoke(app, ["validate", str(example_path)]).exit_code == 0
    result = runner.invoke(app, ["build", str(example_path), "--output", str(tmp_path / "run")])
    assert result.exit_code == 0, result.output
    result = runner.invoke(app, ["export", str(tmp_path / "run"), "--output", str(tmp_path / "export")])
    assert result.exit_code == 0, result.output
    assert (
        runner.invoke(
            app,
            [
                "export",
                str(tmp_path / "run"),
                "--output",
                str(tmp_path / "bad"),
                "--format",
                "unknown",
            ],
        ).exit_code
        == 1
    )


def test_harbor_tasks_separate_model_context_and_labels(example_path, tmp_path):
    build(example_path, tmp_path / "run")
    assert export_harbor(tmp_path / "run", tmp_path / "tasks", 3, "train") == 3
    tasks = list((tmp_path / "tasks").glob("ep-*"))
    assert len(tasks) == 3
    for task in tasks:
        assert "gold" not in json.loads((task / "environment/context.json").read_text())
        assert "valid_choices" not in (task / "environment/context.json").read_text()
        assert "tests" not in (task / "environment/Dockerfile").read_text()
        assert tomllib.loads((task / "task.toml").read_text())["version"] == "1.0"
        compile((task / "tests/verify.py").read_text(), "verify.py", "exec")


def test_replay_records_missing_and_wrong_choices(example_path, tmp_path):
    build(example_path, tmp_path / "run")
    episodes = load_run(tmp_path / "run")
    write_json(
        tmp_path / "predictions.json",
        {episodes[0].id: episodes[0].valid_choices[0], episodes[1].id: "unknown"},
    )
    result = replay(tmp_path / "run", tmp_path / "predictions.json")
    assert result["answered"] == 2
    assert result["correct"] == 1
    assert result["coverage"] == 2 / 336


def test_evaluate_decisions_rejects_non_object_bindings(example_path, tmp_path):
    bindings = tmp_path / "bindings.json"
    write_json(bindings, [])
    reference = example_path.parent / "decision-reference.json"
    result = CliRunner().invoke(app, ["evaluate-decisions", str(example_path), str(reference), str(bindings)])
    assert result.exit_code == 1
    assert "JSON object keyed by node ID" in result.output
    assert result.exception is None or isinstance(result.exception, SystemExit)


@pytest.mark.parametrize("payload", [5, "events", {"event_id": "e1"}], ids=["number", "string", "object"])
@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["events-ingest", "{input}", "--database", "{tmp}/events.sqlite"], "Events file must be a JSON array"),
        (
            ["plan-recipe", "{spec}", "--mode", "explicit", "--targets", "{input}", "--output", "{tmp}/plan.json"],
            "Targets file must be a JSON array",
        ),
    ],
    ids=["events-ingest", "plan-recipe"],
)
def test_commands_reject_non_array_json_inputs(example_path, tmp_path, arguments, message, payload):
    source = tmp_path / "input.json"
    write_json(source, payload)
    values = [argument.format(input=source, spec=example_path, tmp=tmp_path) for argument in arguments]
    result = CliRunner().invoke(app, values)
    assert result.exit_code == 1, result.output
    assert result.output.strip() == f"Error: {message}"
    assert isinstance(result.exception, SystemExit)
    assert not (tmp_path / "events.sqlite").exists()


@pytest.mark.parametrize(
    "arguments",
    [
        ["validate", "{missing}/project.yaml"],
        ["build", "{missing}/project.yaml", "--output", "{tmp}/run"],
        ["export", "{missing}", "--output", "{tmp}/export"],
        ["impact", "{missing}/project.yaml", "{missing}"],
        ["replay", "{missing}", "{missing}/predictions.json"],
        ["harbor-export", "{missing}", "--output", "{tmp}/tasks"],
        ["ingest", "{missing}/corpus.yaml", "--output", "{tmp}/documents.json"],
        ["review-status", "{missing}/project.json"],
        ["events-ingest", "{missing}/events.json", "--database", "{tmp}/events.sqlite"],
        ["feedback-plan", "{missing}", "{missing}/events.sqlite", "--output", "{tmp}/plan.json"],
        ["update", "{missing}/project.yaml", "{missing}", "--output", "{tmp}/update"],
        ["dedup", "{missing}"],
    ],
    ids=lambda arguments: arguments[0],
)
def test_commands_report_missing_inputs_as_errors_not_tracebacks(tmp_path, arguments):
    values = [argument.format(missing=tmp_path / "missing", tmp=tmp_path) for argument in arguments]
    result = CliRunner().invoke(app, values)
    assert result.exit_code == 1, result.output
    assert "Error:" in result.output
    assert isinstance(result.exception, SystemExit)
