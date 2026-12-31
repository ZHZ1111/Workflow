"""Observer stages, report capabilities and rejection at the commit boundary."""

import json

import pytest

from test_workflow.config import WorkflowConfig
from test_workflow.contracts import AgentResult, ArtifactRef, GenerationTelemetry, StatePatch
from test_workflow.definitions import FeedbackRoute, NodeDefinition, TESTING_WORKFLOW
from test_workflow.nodes.result_summary import ResultSummaryNode
from test_workflow.service import DATA_ROOT, fixture_client, fixture_review_client, run_workflow
from test_workflow.workflow import HandoffError, check_permissions


class Observer:
    def __init__(self, events, **proposals):
        self.events = events
        self.proposals = proposals

    def run(self, context):
        assert not context.inbox
        state = context.state
        self.events.append((context.agent_id, context.round, len(state.quality_assessments),
                            state.agent_state.history[-1].execution is not None))
        return AgentResult(agent_id=context.agent_id, run_id=context.run_id, round=context.round, **self.proposals)


def test_observers_on_each_round_and_two_summary_reports(tmp_path):
    seen = []
    observed = Observer(seen)
    extensions = tuple((NodeDefinition(agent_id=name, phase=phase), observed) for name, phase in (
        ("reviewed", "after_review"), ("pre", "before_execution"), ("done", "after_workflow"),
        ("post", "after_execution"), ("post2", "after_execution"),
    )) + ((NodeDefinition(agent_id="audit", writes="report"), ResultSummaryNode()),)
    state = run_workflow(
        source=DATA_ROOT / "quality_boundary.py", specification=DATA_ROOT / "quality_boundary.md",
        output=tmp_path / "job", config=WorkflowConfig(mode="offline", quality_review_enabled=True, max_rounds=2),
        client=fixture_client("quality_boundary", tuple(DATA_ROOT / f"quality_boundary_round_0{i}.json" for i in (1, 2))),
        review_client=fixture_review_client((DATA_ROOT / "boundary_revision.json", DATA_ROOT / "boundary_approve.json")),
        with_summary=True, extensions=extensions)
    assert state.workflow_status == "finished" and state.selected_round == 2
    assert seen == [
        ("pre", 1, 0, False), ("post", 1, 0, True), ("post2", 1, 0, True), ("reviewed", 1, 1, True),
        ("pre", 2, 1, False), ("post", 2, 1, True), ("post2", 2, 1, True), ("reviewed", 2, 2, True),
        ("done", 2, 2, True),
    ]
    reports = [ref.path for ref in state.artifacts if ref.kind == "report"]
    assert reports == ["extensions/02/result_summary.json", "extensions/02/audit.json"]
    for path in reports:
        assert json.loads((state.run_dir / path).read_bytes())["selected_round"] == 2


@pytest.mark.parametrize("proposal", [
    {"patch": StatePatch(api_calls_delta=5)},
    {"status": "error", "error_code": "bad", "generation": GenerationTelemetry(client_mode="real", request_attempts=3)},
])
def test_extension_cannot_inflate_usage_even_on_error(tmp_path, proposal):
    state = run_workflow(source=DATA_ROOT / "calculation.py", specification=DATA_ROOT / "calculation.md",
                         output=tmp_path / "job", config=WorkflowConfig(mode="offline"),
                         client=fixture_client("calculation"),
                         extensions=((NodeDefinition(agent_id="audit", phase="before_execution", writes="report"),
                                      Observer([], **proposal)),))
    assert state.workflow_status == "error" and state.error_code == "invalid_handoff"
    assert state.agent_state.api_calls == 0
    assert state.agent_state.history[0].execution is None


def test_capability_scoped_by_round_owner_and_artifact_kind():
    node = NodeDefinition(agent_id="audit")
    writer = node.updated(writes="report")
    ref = ArtifactRef(path="extensions/01/audit.json", kind="report", round=1, sha256="1" * 64, candidate_id="run:1")
    result = AgentResult(agent_id="audit", run_id="run", round=1, artifacts=(ref,))
    with pytest.raises(HandoffError):
        check_permissions(node, result)
    check_permissions(writer, result)
    check_permissions(writer, result.updated(artifacts=(ref.updated(path="extensions/01/audit/items.json"),)))
    for wrong in [ref.updated(kind="tests"), ref.updated(path="extensions/01/audit2.json"),
                  ref.updated(path="extensions/02/audit.json"), ref.updated(path="state.json")]:
        with pytest.raises(HandoffError):
            check_permissions(writer, result.updated(artifacts=(wrong,)))


def test_extension_definition_is_validated_before_run():
    node = NodeDefinition(agent_id="audit")
    definition = TESTING_WORKFLOW.with_extension(node)
    with pytest.raises(ValueError):
        definition.with_extension(node)
    with pytest.raises(ValueError):
        definition.with_extension(NodeDefinition(agent_id="test_generation"))
    with pytest.raises(ValueError):
        TESTING_WORKFLOW.with_extension(node.updated(phase="after_review"))
    with pytest.raises(ValueError):
        node.updated(receives_from="test_generation")
    with pytest.raises(ValueError):
        definition.updated(feedback_routes=(FeedbackRoute(sender="test_execution", receiver="audit"),))
