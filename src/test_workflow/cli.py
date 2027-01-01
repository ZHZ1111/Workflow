"""Testing workflow CLI, P1 handoff demonstration and read-only inspection."""

import argparse
import json
from pathlib import Path

from test_workflow.agents.test_generation.core.config import load_config
from test_workflow.agents.test_generation.core.llm_client import DeepSeekClient
from test_workflow.agents.test_generation.core.models import ModelInfo, TaskStatus

from .config import WorkflowConfig, WorkflowPlan
from .history import find_task, records
from .demo.agents import FakeExecutionAgent, FakeGenerationAgent
from .definitions import DEMO_WORKFLOW
from .reporting import inspect_summary
from .registry import AgentRegistry
from .state import StateStore
from .workflow import WorkflowRunner, create_run
from .service import fixture_client, fixture_review_client, run_workflow, resume_workflow
from .quality_client import DeepSeekReviewClient


def _show(state):
    print(f"run_id={state.run_id} mode={state.config.mode} workflow_status={state.workflow_status} task_status={state.task_status}")
    print(f"stop_reason={state.stop_reason} selected_round={state.selected_round} backend={state.config.backend}")
    print(f"state={state.run_dir / 'state.json'}")
    if state.workflow_status == "paused":
        print(f'Paused. Resume with: python -m test_workflow resume "{state.run_dir}"')
        return 0
    print(f"report={state.run_dir / 'report.md'}")
    if state.budget_stop:
        print(f"budget_stop={state.budget_stop}")
    if state.error_code:
        print(f"error_code={state.error_code}")
    return 0 if state.workflow_status == "finished" and state.task_status == TaskStatus.COMPLETED else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Multi-agent testing workflow")
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="Run two fake agents without model calls or pytest")
    demo.add_argument("--source", type=Path, required=True)
    demo.add_argument("--spec", type=Path, required=True)
    demo.add_argument("--output", type=Path, default=Path("outputs/p1"))
    demo.add_argument("--fixture", type=Path, help="GeneratedTests JSON compatible with the source; default: calculation")
    run = commands.add_parser("run", help="Generate, execute, evaluate and revise up to three rounds")
    run.add_argument("--source", type=Path, required=True)
    run.add_argument("--spec", type=Path, required=True)
    run.add_argument("--output", type=Path, help="New exact run directory; existing paths are rejected")
    run.add_argument("--max-rounds", type=int, choices=range(1, 4), help="Override configured rounds, 1..3")
    run.add_argument("--timeout", type=int, help="Override per-round pytest timeout, 1..300 seconds")
    run.add_argument("--demo", action="store_true", help="Offline fixture generation with real pytest/coverage")
    run.add_argument("--workflow", type=Path, help="Declarative JSON workflow plan")
    run.add_argument("--backend", choices=("local", "docker"))
    run.add_argument("--max-model-calls", type=int, choices=range(1, 7))
    for key in ("repair", "coverage", "quality"):
        run.add_argument(f"--{key}-budget", type=int, choices=range(3))
    run.add_argument("--pause-after", choices=("test_generation", "test_execution", "test_quality_review"))
    resume = commands.add_parser("resume", help="Continue a paused or interrupted run")
    resume.add_argument("task", help="Task directory, run ID or Web ID")
    resume.add_argument("--env-file", type=Path)
    resume.add_argument("--project-root", type=Path, default=Path.cwd())
    history = commands.add_parser("history", help="List local CLI and Web tasks")
    history.add_argument("--project-root", type=Path, default=Path.cwd())
    run.add_argument("--fixture", type=Path, action="append", help="Offline JSON response, repeat in round order")
    run.add_argument("--env-file", type=Path, help="Explicit model settings file for real mode")
    run.add_argument("--with-summary", action="store_true", help="Register a model-free summary extension before export")
    run.add_argument("--with-quality-review", action="store_true", help="Review passing tests for specification gaps before completion")
    run.add_argument("--review-fixture", type=Path, action="append", help="Explicit offline ReviewDecision JSON, repeat in review order; requires --demo --with-quality-review")
    web = commands.add_parser("web", help="Start the local workflow Web workbench")
    web.add_argument("--host", choices=("127.0.0.1", "localhost"), default="127.0.0.1")
    web.add_argument("--port", type=int, default=8765)
    web.add_argument("--project-root", type=Path, default=Path.cwd())
    web.add_argument("--env-file", type=Path)
    inspect = commands.add_parser("inspect", help="Validate and print persisted state; does not resume")
    inspect.add_argument("run_dir", type=Path)
    inspect.add_argument("--summary", action="store_true", help="Verify saved evidence and print a read-only summary")
    args = parser.parse_args(argv)
    try:
        if args.command == "web":
            from .web import serve
            return serve(args.host, args.port, args.project_root, args.env_file)
        if args.command == "inspect":
            state = StateStore(args.run_dir).load()
            print(json.dumps(inspect_summary(state), ensure_ascii=False, indent=2) if args.summary else state.canonical_json(indent=2))
            return 0
        if args.command == "history":
            rows = sorted(records(args.project_root), key=lambda row: row["started_at"], reverse=True)
            print(json.dumps(rows, ensure_ascii=False, indent=2))
            return 0
        if args.command == "resume":
            return _show(resume_workflow(find_task(args.project_root, args.task), env_file=args.env_file))
        if args.command == "run":
            plan = WorkflowPlan.model_validate_json(args.workflow.read_bytes()) if args.workflow else WorkflowPlan()
            args.with_quality_review |= plan.quality_review_enabled
            if args.pause_after == "test_quality_review" and not args.with_quality_review:
                raise ValueError("pause requires review")
            changes = {key: getattr(args, key + "_budget") for key in ("repair", "coverage", "quality")
                       if getattr(args, key + "_budget") is not None}
            options = dict(backend=args.backend or plan.backend, max_model_calls=args.max_model_calls or plan.max_model_calls,
                           observers=plan.observers, feedback_budget=plan.feedback_budget.updated(**changes))
            if args.max_rounds is None and "max_rounds" in plan.model_fields_set:
                args.max_rounds = plan.max_rounds
            if args.timeout is None and "execution_timeout_seconds" in plan.model_fields_set:
                args.timeout = plan.execution_timeout_seconds
            if args.review_fixture and (not args.demo or not args.with_quality_review):
                print("--review-fixture requires --demo and --with-quality-review.")
                return 2
            if args.demo and args.with_quality_review and not args.review_fixture:
                print("Offline quality review requires explicit --review-fixture JSON responses in review order.")
                return 2
            if args.fixture and not args.demo:
                raise ValueError("fixtures require offline demo mode")
            if args.demo and args.env_file:
                raise ValueError("offline mode does not use environment files")
            if args.demo:
                config = WorkflowConfig(mode="offline", quality_review_enabled=args.with_quality_review, **options,
                                        max_rounds=args.max_rounds if args.max_rounds is not None else 3,
                                        execution_timeout_seconds=args.timeout if args.timeout is not None else 60)
                client = fixture_client(args.source.stem, tuple(args.fixture or ()))
                review_client = fixture_review_client(tuple(args.review_fixture)) if args.with_quality_review else None
            else:
                model_config = load_config(env_file=args.env_file)
                config = WorkflowConfig(mode="real", model=ModelInfo.from_config(model_config), quality_review_enabled=args.with_quality_review, **options,
                                        max_rounds=args.max_rounds if args.max_rounds is not None else model_config.max_rounds,
                                        execution_timeout_seconds=args.timeout if args.timeout is not None else model_config.execution_timeout_seconds)
                client = DeepSeekClient(model_config)
                review_client = DeepSeekReviewClient(model_config) if args.with_quality_review else None
            state = run_workflow(source=args.source, specification=args.spec,
                                 output=args.output if args.output is not None else Path("outputs/workflow"),
                                 config=config, client=client, exact_output=args.output is not None,
                                 with_summary=args.with_summary or plan.with_summary, review_client=review_client,
                                 pause=(lambda name: name == args.pause_after) if args.pause_after else None)
            return _show(state)
        registry = AgentRegistry()
        registry.register("test_generation", FakeGenerationAgent(args.fixture))
        registry.register("test_execution", FakeExecutionAgent())
        state = create_run(source=args.source, specification=args.spec, output=args.output)
        state = WorkflowRunner(registry, DEMO_WORKFLOW).run(state)
        print(f"mode=demo workflow_status={state.workflow_status} task_status=unmeasured")
        print(f"state={state.run_dir / 'state.json'}")
        if state.error_code:
            print(f"error_code={state.error_code}")
        return 0 if state.workflow_status == "finished" else 1
    except (OSError, ValueError, TypeError, KeyError):
        # Do not echo exception text or input configuration into logs/console.
        print("Unable to read or validate inputs/configuration/state, or persist output. Check paths and workflow contracts.")
        return 2
