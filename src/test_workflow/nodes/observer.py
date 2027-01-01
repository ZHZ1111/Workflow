"""Built-in declarative observer. No imports or executable expressions from JSON."""

import json

from ..contracts import AgentResult, ArtifactRef
from ..storage import atomic_write, file_digest


class RoundObserver:
    def __init__(self, definition):
        self.definition = definition

    def run(self, context):
        state = context.state
        artifacts = ()
        if self.definition.writes == "report":
            candidate = state.agent_state.history[-1]
            report = {"node": context.agent_id, "phase": self.definition.stage, "round": context.round,
                      "task_status": state.task_status, "quality_status": state.quality_status,
                      "test_count": len(candidate.generated.mappings) if candidate.generated else 0,
                      "passed": candidate.execution.passed if candidate.execution else None,
                      "line_percent": candidate.coverage.line_percent if candidate.coverage else None,
                      "branch_percent": candidate.coverage.branch_percent if candidate.coverage else None,
                      "committed_messages": len(state.messages)}
            path = context.run_dir / "extensions" / f"{context.round:02d}" / f"{context.agent_id}.json"
            path.parent.mkdir(exist_ok=True, parents=True)
            if path.exists():
                raise FileExistsError("observer report already exists")
            atomic_write(path, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
            artifacts = (ArtifactRef(path=path.relative_to(context.run_dir).as_posix(), kind="report",
                                     round=context.round, candidate_id=f"{context.run_id}:{context.round}",
                                     sha256=file_digest(path)),)
        return AgentResult(agent_id=context.agent_id, round=context.round, run_id=context.run_id,
                           artifacts=artifacts)
