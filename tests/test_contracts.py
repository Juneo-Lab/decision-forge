import copy

import pytest
from pydantic import ValidationError

from decision_forge.generation import generate_family
from decision_forge.models import Candidate, Evidence, Node, Predicate, Project, SplitConfig, safe_name


@pytest.mark.parametrize(("op", "value"), [("exists", "yes"), ("in", "role"), ("gte", True)])
def test_invalid_operator_arguments_rejected_at_load(op, value):
    with pytest.raises(ValidationError):
        Predicate(path="state.field", op=op, value=value)


def test_candidate_id_cannot_be_shadowed():
    with pytest.raises(ValidationError, match="reserved"):
        Candidate(id="agent", description="Agent", attributes={"id": "human"})


def test_overlapping_dimensions_are_rejected(project):
    data = project.model_dump(mode="json")
    data["nodes"][0]["dimensions"] = [
        {"path": "state.person", "values": [{"role": "staff"}]},
        {"path": "state.person.role", "values": ["guest"]},
    ]
    with pytest.raises(ValidationError, match="overlap"):
        Project.model_validate(data)


def test_rule_change_changes_episode_identity(project):
    hashes = {s.id: "fixture" for s in project.sources}
    before = generate_family(project, project.scenarios[0], hashes, "train")
    updated = copy.deepcopy(project)
    updated.organization.rules[0].score = 100
    after = generate_family(updated, updated.scenarios[0], hashes, "train")
    assert {e.id for e in before}.isdisjoint(e.id for e in after)
    assert {e.family_id for e in before} == {e.family_id for e in after}


def test_duplicate_rule_ids_rejected(project):
    data = project.model_dump(mode="json")
    data["organization"]["rules"].append(data["organization"]["rules"][0])
    with pytest.raises(ValidationError, match="Duplicate"):
        Project.model_validate(data)


@pytest.mark.parametrize(
    ("start", "end", "message"),
    [
        pytest.param(0, None, "Evidence start and end must be supplied together", id="unpaired-offsets"),
        pytest.param(2, 1, "Evidence end must be greater than start", id="reversed-offsets"),
        pytest.param(0, 2, "Evidence offsets must delimit at least the whitespace-normalized quote", id="short-span"),
    ],
)
def test_evidence_span_rejections(start, end, message):
    with pytest.raises(ValidationError, match=message):
        Evidence(source_id="handbook", quote="A   B", start=start, end=end)


@pytest.mark.parametrize(
    ("attribute", "message"),
    [
        pytest.param("review.level", "Dimension path is ambiguous across candidates", id="ambiguous"),
        pytest.param("id", "Candidate IDs cannot be mutated", id="candidate-id"),
    ],
)
def test_candidate_dimension_rejections(project, attribute, message):
    node = project.nodes[0]
    first, second = node.candidates[:2]
    # Candidate parsing rejects dotted IDs. model_copy supplies an already-built
    # candidate with a dotted ID to exercise Node's defensive ambiguity check.
    dotted_candidate = second.model_copy(update={"id": f"{first.id}.review"})
    node_data = node.model_dump(mode="json")
    node_data["candidates"] = [first, dotted_candidate]
    node_data["dimensions"] = [{"path": f"candidates.{first.id}.{attribute}", "values": ["updated"]}]
    with pytest.raises(ValidationError, match=message):
        Node.model_validate(node_data)


@pytest.mark.parametrize(
    ("target_path", "value", "message"),
    [
        pytest.param(
            ("organization", "rules", 0, "evidence", 0, "source_id"),
            "missing-source",
            "Unknown evidence source: missing-source",
            id="unknown-evidence-source",
        ),
        pytest.param(
            ("nodes", 0, "rule_ids"),
            ["missing-rule"],
            "Unknown rule referenced by node",
            id="unknown-node-rule",
        ),
        pytest.param(
            ("scenarios", 0, "node_id"),
            "missing-node",
            "Unknown reference in scenario",
            id="unknown-scenario-node",
        ),
        pytest.param(
            ("recipe", "family_splits"),
            {"missing-family": "train"},
            "Split assignments reference unknown families",
            id="unknown-family",
        ),
    ],
)
def test_project_reference_rejections(project, target_path, value, message):
    data = project.model_dump(mode="json")
    target = data
    for part in target_path[:-1]:
        target = target[part]
    target[target_path[-1]] = value
    with pytest.raises(ValidationError, match=message):
        Project.model_validate(data)


@pytest.mark.parametrize(
    ("node_exists", "message"),
    [
        pytest.param(False, "Distribution target references an unknown node or candidate", id="unknown-node"),
        pytest.param(True, "Duplicate distribution target", id="duplicate-cell"),
    ],
)
def test_distribution_target_rejections(project, node_exists, message):
    node = project.nodes[0]
    target = {
        "node_id": node.id if node_exists else "missing-node",
        "stratum": "routine",
        "split": "train",
        "valid_choices": [node.candidates[0].id],
        "count": 1,
    }
    data = project.model_dump(mode="json")
    data["recipe"]["distribution"] = [target, target.copy()] if node_exists else [target]
    with pytest.raises(ValidationError, match=message):
        Project.model_validate(data)


@pytest.mark.parametrize(
    ("operation", "message"),
    [
        pytest.param(lambda _: SplitConfig(train=0.7), "Split fractions must sum to one", id="split-fractions"),
        pytest.param(lambda project: project.node("missing-node"), "Unknown node: missing-node", id="node-lookup"),
        pytest.param(lambda _: safe_name("invalid artifact"), "Invalid artifact identifier", id="artifact-name"),
    ],
)
def test_standalone_contract_rejections(project, operation, message):
    with pytest.raises(ValueError, match=message):
        operation(project)
