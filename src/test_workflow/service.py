"""Shared application entry point for CLI and the local Web workbench."""

from pathlib import Path

from test_workflow.agents.test_generation.core.models import GeneratedTests, ModelInfo
from test_workflow.agents.test_generation.core.config import load_config
from test_workflow.agents.test_generation.core.llm_client import DeepSeekClient

from .agents.test_execution import TestExecutionAgent
from .agents.test_generation import TestGenerationAgent
from .agents.test_quality_review import TestQualityReviewAgent
from .config import WorkflowConfig
from .agents.base import Agent
from .definitions import QUALITY_SUMMARY_WORKFLOW, QUALITY_WORKFLOW, SUMMARY_WORKFLOW, TESTING_WORKFLOW, NodeDefinition
from .demo.client import FixtureClient
from .demo.quality_client import FixtureReviewClient
from .quality_client import DeepSeekReviewClient, ReviewClient, parse_review_decision
from .nodes.result_summary import ResultSummaryNode
from .nodes.observer import RoundObserver
from .recovery import exclusive_run, load_recipe, save_recipe
from .registry import AgentRegistry
from .state import StateStore, WorkflowState
from .workflow import WorkflowRunner, create_run

DATA_ROOT = Path(__file__).parent / "demo" / "data"
DEMO_FIXTURES = {
    "calculation": ("calculation_complete.json",),
    "validation": ("validation_round_01.json", "validation_round_02.json"),
    "discount": ("discount_defect.json",),
}


def sample_inputs() -> dict:
    """Bundled CLI/acceptance inputs; the Web form never preloads samples."""
    return {name: {"source": (DATA_ROOT / f"{name}.py").read_text(encoding="utf-8"),
                   "spec": (DATA_ROOT / f"{name}.md").read_text(encoding="utf-8")}
            for name in DEMO_FIXTURES}


def fixture_client(sample: str, fixtures: tuple[Path, ...] = ()) -> FixtureClient:
    paths = fixtures or tuple(DATA_ROOT / name for name in DEMO_FIXTURES.get(sample, ()))
    if not paths:
        raise ValueError("this source requires an explicit offline fixture")
    for path in paths:
        GeneratedTests.model_validate_json(path.read_text(encoding="utf-8"))
    return FixtureClient(paths)


def fixture_review_client(fixtures: tuple[Path, ...]) -> FixtureReviewClient:
    if not fixtures:
        raise ValueError("offline quality review requires explicit review fixtures")
    for path in fixtures:
        parse_review_decision(path.read_text(encoding="utf-8"))
    return FixtureReviewClient(fixtures)


def _runner(config, client, review_client, with_summary, extensions):
    if config.quality_review_enabled and review_client is None:
        raise ValueError("quality review is enabled but review_client is missing")
    if not config.quality_review_enabled and review_client is not None:
        raise ValueError("review_client requires quality_review_enabled")
    registry = AgentRegistry()
    registry.register("test_generation", TestGenerationAgent(client, client_mode=config.mode))
    registry.register("test_execution", TestExecutionAgent())
    if config.quality_review_enabled:
        registry.register("test_quality_review", TestQualityReviewAgent(review_client))
    if with_summary:
        registry.register("result_summary", ResultSummaryNode())
    if config.quality_review_enabled:
        definition = QUALITY_SUMMARY_WORKFLOW if with_summary else QUALITY_WORKFLOW
    else:
        definition = SUMMARY_WORKFLOW if with_summary else TESTING_WORKFLOW
    for node in config.observers:
        definition = definition.with_extension(node)
        registry.register(node.agent_id, RoundObserver(node))
    for node, agent in extensions:
        definition = definition.with_extension(node)
        registry.register(node.agent_id, agent)
    return WorkflowRunner(registry, definition)


def run_workflow(*, source: Path, specification: Path, output: Path,
                 config: WorkflowConfig, client, exact_output: bool = True,
                 with_summary: bool = False, review_client: ReviewClient | None = None,
                 extensions: tuple[tuple[NodeDefinition, Agent], ...] = (), pause=None) -> WorkflowState:
    if isinstance(review_client, DeepSeekReviewClient):
        config = config.updated(auto_requirements=True)
    runner = _runner(config, client, review_client, with_summary, extensions)
    resumable = not extensions and (
        (config.mode == "offline" and isinstance(client, FixtureClient)
         and (review_client is None or isinstance(review_client, FixtureReviewClient)))
        or (config.mode == "real" and isinstance(client, DeepSeekClient) and config.model is not None
            and (review_client is None or isinstance(review_client, DeepSeekReviewClient)))
    )
    state = create_run(source=source, specification=specification, output=output,
                       config=config, exact_output=exact_output)
    with exclusive_run(state.run_dir):
        if resumable:
            save_recipe(state, with_summary, client, review_client)
        return runner.run(state, pause=pause if resumable else None)


def resume_workflow(root: Path, *, env_file=None, pause=None) -> WorkflowState:
    root = root.resolve(strict=True)
    if not (root / "resume.json").is_file():
        raise ValueError("task has no restart recipe")
    with exclusive_run(root):
        saved = StateStore(root).load()
        if saved.workflow_status not in {"paused", "running", "pending"}:
            raise ValueError("task has already stopped")
        initial, recipe = load_recipe(root)
        config = initial.config
        review = None
        if config.mode == "offline":
            if env_file:
                raise ValueError("offline mode does not use credentials")
            client = fixture_client("", recipe["generation"])
            if config.quality_review_enabled:
                review = fixture_review_client(recipe["review"])
            for role, provider in (("test_generation", client), ("test_quality_review", review)):
                if provider is not None:
                    used = len(list((root / "node_results").glob(f"*/{role}/result.json")))
                    provider.fixtures = iter(provider.paths[used:])
        else:
            model = load_config(env_file=env_file)
            if config.model != ModelInfo.from_config(model):
                raise ValueError("model metadata changed")
            client = DeepSeekClient(model)
            if config.quality_review_enabled:
                review = DeepSeekReviewClient(model)
        runner = _runner(config, client, review, recipe["summary"], ())
        return runner.run(initial, checkpoint=saved, pause=pause)
