"""Public workflow settings. Credentials stay in model-client configuration."""

from typing import Annotated, Literal

from pydantic import Field, StrictBool, StrictInt, field_validator
from test_workflow.agents.test_generation.core.models import ContractModel, ModelInfo, RoundNumber

from .definitions import CORE, NodeDefinition

Limit = Annotated[StrictInt, Field(ge=0, le=2)]


class FeedbackBudget(ContractModel):
    repair: Limit = 2
    coverage: Limit = 2
    quality: Limit = 2


class WorkflowOptions(ContractModel):
    backend: Literal["local", "docker"] = "local"
    feedback_budget: FeedbackBudget = Field(default_factory=FeedbackBudget)
    max_model_calls: Annotated[StrictInt, Field(ge=1, le=6)] = 6
    observers: tuple[NodeDefinition, ...] = Field(default=(), max_length=12)

    @field_validator("observers")
    @classmethod
    def unique_extensions(cls, value):
        reserved = {*CORE, "result_summary"}
        for node in value:
            key = node.agent_id.casefold()
            if key in reserved:
                raise ValueError("observer IDs must be unique and cannot replace built-in roles")
            reserved.add(key)
        return value


class WorkflowPlan(WorkflowOptions):
    """Public JSON settings. A plan cannot supply paths, credentials or code."""
    max_rounds: RoundNumber = 3
    execution_timeout_seconds: Annotated[StrictInt, Field(ge=1, le=300)] = 60
    quality_review_enabled: StrictBool = False
    with_summary: StrictBool = False


class WorkflowConfig(WorkflowOptions):
    mode: Literal["demo", "offline", "real"] = "demo"
    max_rounds: RoundNumber = 3
    execution_timeout_seconds: Annotated[StrictInt, Field(ge=1, le=300)] = 60
    model: ModelInfo | None = None
    quality_review_enabled: StrictBool = False
    auto_requirements: StrictBool = False
