"""Count committed feedback handoffs; rejected proposals never use an allowance."""

from .agents.test_generation.core.models import AgentAction


def usage(state):
    used = {"repair": 0, "coverage": 0, "quality": 0}
    for message in state.messages:
        if message.type == "quality_feedback":
            used["quality"] += 1
        elif message.type == "execution_feedback":
            key = "repair" if message.payload.recommended_action == AgentAction.REPAIR_GENERATED_TEST else "coverage"
            used[key] += 1
    return used


def exhausted(state, key):
    return usage(state)[key] >= getattr(state.config.feedback_budget, key)


def calls(state):
    return len(state.agent_state.history) + len(state.quality_assessments)


def statistics(state, recorded_calls):
    return {"used": usage(state), "limits": state.config.feedback_budget.model_dump(),
            "model_calls": recorded_calls, "max_model_calls": state.config.max_model_calls,
            "max_rounds": state.config.max_rounds, "blocked": state.budget_stop}
