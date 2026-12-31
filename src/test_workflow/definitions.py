"""Sequential nodes and explicit permitted feedback edges."""

from typing import Annotated, Literal

from pydantic import Field, model_validator
from test_workflow.agents.test_generation.core.models import ContractModel

from .contracts import StableId


CORE = ("test_generation", "test_execution", "test_quality_review")
Phase = Literal["before_execution", "after_execution", "after_review", "after_workflow"]
ORDER = {"test_generation": 0, "before_execution": 1, "test_execution": 2,
         "after_execution": 3, "test_quality_review": 4, "after_review": 5, "after_workflow": 6}


class NodeDefinition(ContractModel):
    agent_id: StableId
    receives_from: StableId | None = None
    phase: Phase | None = None
    writes: Literal["none", "report"] = "none"

    @property
    def stage(self) -> str:
        return self.agent_id if self.agent_id in CORE else (self.phase or "after_workflow")

    @model_validator(mode="after")
    def validate_role(self):
        if self.agent_id in CORE and (self.phase is not None or self.writes != "none"):
            raise ValueError("core roles have fixed stages and permissions")
        if self.agent_id not in CORE and self.receives_from is not None:
            raise ValueError("observers use snapshots, not core messages")
        return self


class FeedbackRoute(ContractModel):
    sender: StableId
    receiver: StableId


class WorkflowDefinition(ContractModel):
    name: StableId
    nodes: Annotated[tuple[NodeDefinition, ...], Field(min_length=1)]
    feedback_routes: tuple[FeedbackRoute, ...] = ()

    def with_extension(self, node: NodeDefinition):
        if node.agent_id in CORE:
            raise ValueError("extension cannot replace a core role")
        nodes = sorted((*self.nodes, node), key=lambda item: ORDER[item.stage])
        return self.updated(nodes=tuple(nodes))

    def at(self, phase: Phase):
        return tuple(node for node in self.nodes if node.stage == phase)

    @model_validator(mode="after")
    def ordered_dependencies(self):
        preceding = set()
        for node in self.nodes:
            if node.agent_id in preceding:
                raise ValueError("sequential node IDs must be unique")
            if node.receives_from is not None and node.receives_from not in preceding:
                raise ValueError("a dependency must precede its consumer")
            preceding.add(node.agent_id)
        stages = [ORDER[node.stage] for node in self.nodes]
        if stages != sorted(stages):
            raise ValueError("node order disagrees with phase")
        if self.at("after_review") and "test_quality_review" not in preceding:
            raise ValueError("after_review requires a review node")
        pairs = {(route.sender, route.receiver) for route in self.feedback_routes}
        if len(pairs) != len(self.feedback_routes) or any(
            route.sender not in preceding or route.receiver not in preceding
            or route.sender not in CORE or route.receiver not in CORE or route.sender == route.receiver
            for route in self.feedback_routes
        ):
            raise ValueError("feedback routes must uniquely connect registered distinct core nodes")
        return self


DEMO_WORKFLOW = WorkflowDefinition(name="p1_handoff", nodes=(
    NodeDefinition(agent_id="test_generation"),
    NodeDefinition(agent_id="test_execution", receives_from="test_generation"),
))

EVALUATION_WORKFLOW = DEMO_WORKFLOW.updated(name="p3_evaluation", feedback_routes=(
    FeedbackRoute(sender="test_execution", receiver="test_generation"),
))

TESTING_WORKFLOW = EVALUATION_WORKFLOW.updated(name="testing_workflow")

SUMMARY_WORKFLOW = TESTING_WORKFLOW.updated(name="testing_with_summary", nodes=(
    *TESTING_WORKFLOW.nodes, NodeDefinition(agent_id="result_summary", writes="report"),
))

QUALITY_WORKFLOW = TESTING_WORKFLOW.updated(name="quality_workflow", nodes=(
    *TESTING_WORKFLOW.nodes, NodeDefinition(agent_id="test_quality_review", receives_from="test_execution"),
), feedback_routes=(
    *TESTING_WORKFLOW.feedback_routes, FeedbackRoute(sender="test_quality_review", receiver="test_generation"),
))

QUALITY_SUMMARY_WORKFLOW = QUALITY_WORKFLOW.updated(name="quality_with_summary", nodes=(
    *QUALITY_WORKFLOW.nodes, NodeDefinition(agent_id="result_summary", writes="report"),
))
