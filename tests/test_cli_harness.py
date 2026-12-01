import json
import tomllib

import pytest
import typer
from typer.testing import CliRunner

from decision_forge.cli import app
from decision_forge.harness import export_harbor, replay
from decision_forge.io import write_json
from decision_forge.pipeline import build, load_run

OFFLINE_COMMANDS = (
    "schema",
    "validate",
    "build",
    "export",
    "impact",
    "audit-trace",
    "replay",
    "harbor-export",
    "ingest",
    "review-status",
    "review-record",
    "evaluate-extraction",
    "evaluate-decisions",
    "workflow-grade",
    "events-ingest",
    "feedback-plan",
    "update",
    "lineage",
    "orchestrate",
    "designer-process",
    "transform",
    "plan-recipe",
    "dedup",
)

FIXED_VALUE_OPTIONS = [
    ("export", "--format", ("typed", "sft", "canonical", "decision")),
    ("harbor-export", "--split", ("train", "development", "test")),
    ("review-record", "--decision", ("accepted", "rejected")),
    ("plan-recipe", "--mode", ("uniform_cells", "explicit")),
    ("plan-recipe", "--stratum", ("routine", "boundary", "change", "feedback")),
]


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


def test_offline_commands_document_every_option():
    root = typer.main.get_command(app)
    assert set(OFFLINE_COMMANDS) <= set(root.commands)
    missing = [
        (command_name, param.opts)
        for command_name in OFFLINE_COMMANDS
        for param in root.commands[command_name].params
        if param.param_type_name == "option" and not (param.help and param.help.strip())
    ]
    assert missing == []


@pytest.mark.parametrize("command_name", OFFLINE_COMMANDS)
def test_offline_commands_render_help(command_name):
    result = CliRunner().invoke(app, [command_name, "--help"])
    assert result.exit_code == 0, result.output


@pytest.mark.parametrize(("command_name", "option_flag", "expected_values"), FIXED_VALUE_OPTIONS)
def test_fixed_value_options_list_allowed_values_in_help(command_name, option_flag, expected_values):
    root = typer.main.get_command(app)
    option = next(
        param
        for param in root.commands[command_name].params
        if param.param_type_name == "option" and option_flag in param.opts
    )
    assert option.help
    for value in expected_values:
        assert value in option.help

    result = CliRunner().invoke(app, [command_name, "--help"], env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    normalized = " ".join(result.output.replace("│", " ").split())
    for value in expected_values:
        assert value in normalized


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["export", "{tmp}/run", "--output", "{tmp}/out", "--format", "unknown"], "Format must be"),
        (["harbor-export", "{tmp}/run", "--output", "{tmp}/out", "--split", "unknown"], "Choose train"),
        (
            [
                "review-record",
                "{tmp}/project.json",
                "--item",
                "rule:1",
                "--decision",
                "unknown",
                "--reviewer",
                "reviewer",
                "--reason",
                "reason",
                "--fingerprint",
                "abc",
            ],
            "Decision must be",
        ),
        (["plan-recipe", "{tmp}/project.yaml", "--output", "{tmp}/plan", "--mode", "unknown"], "Choose uniform_cells"),
    ],
    ids=["export-format", "harbor-export-split", "review-record-decision", "plan-recipe-mode"],
)
def test_fixed_value_options_reject_invalid_values_with_exit_code_1(tmp_path, arguments, message):
    values = [argument.format(tmp=tmp_path) for argument in arguments]
    result = CliRunner().invoke(app, values)
    assert result.exit_code == 1, result.output
    assert f"Error: {message}" in result.output
    assert isinstance(result.exception, SystemExit)
