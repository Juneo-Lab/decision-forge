from pathlib import Path

import pytest

from decision_forge.exporters import export_run
from decision_forge.io import write_json
from decision_forge.pipeline import build, load_run
from decision_forge.sources import ingest_manifest, locate

HEADING = "费用报销制度"
QUESTION = "该笔报销应采取哪种操作？"
QUOTES = {
    "allow": "报销金额不超过100元时，直接批准。",
    "escalate": "报销金额超过100元时，提交主管审批。",
}
POLICY_TEXT = "\n\n".join([f"# {HEADING}", *QUOTES.values()]) + "\n"


@pytest.fixture
def policy_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "policy"
    (folder / "sources").mkdir(parents=True)
    (folder / "sources/policy.md").write_text(POLICY_TEXT, encoding="utf-8")
    rules = [
        {
            "id": f"{cid}-rule",
            "description": QUOTES[cid],
            "when": {
                "all_of": [
                    {"path": "candidate.id", "op": "eq", "value": cid},
                    {"path": "state.amount", "op": op, "value": 100},
                ]
            },
            "effect": "allow",
            "score": 2,
            "evidence": [{"source_id": "handbook", "quote": QUOTES[cid]}],
        }
        for cid, op in [("allow", "lte"), ("escalate", "gt")]
    ]
    sources = [{"id": "handbook", "path": "sources/policy.md", "version": "1"}]
    project = {
        "schema_version": "1.0",
        "organization": {
            "id": "expense-co",
            "name": "Expense Co",
            "policy_version": "1",
            "rules": rules,
        },
        "sources": sources,
        "nodes": [
            {
                "id": "expense",
                "kind": "select_actions",
                "question": QUESTION,
                "candidates": [
                    {"id": "allow", "description": "Allow expense."},
                    {"id": "escalate", "description": "Escalate expense."},
                ],
                "rule_ids": [rule["id"] for rule in rules],
                "dimensions": [{"path": "state.amount", "values": [100, 101]}],
            }
        ],
        "scenarios": [
            {
                "id": "seed",
                "node_id": "expense",
                "family_id": "family",
                "state": {"amount": 100},
                "source_ids": ["handbook"],
                "stratum": "routine",
            }
        ],
        "recipe": {"seed": 7, "variants_per_scenario": 8},
    }
    write_json(folder / "project.json", project)
    write_json(folder / "manifest.json", {"sources": sources})
    return folder


def test_chinese_policy_ingest(policy_dir: Path) -> None:
    document = ingest_manifest(policy_dir / "manifest.json")[0]
    expected = f"section:# {HEADING}"
    for quote in QUOTES.values():
        start = document.text.index(quote)
        locator = locate(document, start, start + len(quote))
        assert expected in locator


def test_chinese_policy_pipeline(policy_dir: Path) -> None:
    run_dir = policy_dir / "run"
    export_dir = policy_dir / "export"
    build(policy_dir / "project.json", run_dir)
    episodes = load_run(run_dir)
    expected = {100: ["allow"], 101: ["escalate"]}
    assert {ep.state["amount"] for ep in episodes} == {100, 101}
    for ep in episodes:
        assert ep.valid_choices == expected[ep.state["amount"]]
    export_run(run_dir, export_dir, "decision")
    rows = [
        line
        for path in sorted(export_dir.glob("*.jsonl"))
        for line in path.read_text(encoding="utf-8").splitlines()
        if line
    ]
    assert rows
    assert all(QUESTION in row for row in rows)
