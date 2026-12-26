from pathlib import Path

import pytest

from decision_forge.io import read_jsonl
from decision_forge.pipeline import build

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.mark.parametrize(
    "spec", sorted(EXAMPLES.rglob("project.yaml")), ids=lambda p: str(p.parent.relative_to(EXAMPLES))
)
def test_example_builds_with_locked_splits(spec, tmp_path):
    report = build(spec, tmp_path / "run", locked_splits=True)["report"]
    assert report["accepted"] > 0


def test_expense_routing(tmp_path):
    run = tmp_path / "run"
    report = build(EXAMPLES / "expense_approval/project.yaml", run, locked_splits=True)["report"]
    assert report["rejected_no_valid_choice"] == 0
    assert report["by_split"] == {"train": 9, "development": 9, "test": 9}

    for episode in read_jsonl(run / "episodes.jsonl"):
        state = episode["state"]
        expected = {
            "documented": "manager" if state["amount"] <= 100 else "finance",
            "missing-receipt": "return",
            "personal": "reject",
        }
        assert episode["valid_choices"] == [expected[state["status"]]]
