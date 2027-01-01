"""P1 system checks. Network and model services are not needed."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from test_workflow.cli import main
from test_workflow.config import WorkflowConfig, WorkflowPlan
from test_workflow.demo.client import FixtureClient
from test_workflow.history import records
from test_workflow.recovery import exclusive_run
from test_workflow.reporting import inspect_summary
from test_workflow.service import DATA_ROOT, fixture_client, fixture_review_client, resume_workflow, run_workflow
from test_workflow.state import StateStore
from test_workflow.storage import file_digest

ROOT = Path(__file__).resolve().parents[1]


def run_case(output, name="calculation", *, pause=None, repair=False, **settings):
    quality = name == "quality_boundary"
    fixtures = ()
    if quality:
        fixtures = tuple(DATA_ROOT / f"quality_boundary_round_0{i}.json" for i in (1, 2))
    if repair:
        fixtures = (ROOT / "examples/fixtures/calculation_invalid_syntax.json", DATA_ROOT / "calculation_complete.json")
    config = WorkflowConfig(mode="offline", quality_review_enabled=quality, **settings)
    return run_workflow(source=DATA_ROOT / f"{name}.py", specification=DATA_ROOT / f"{name}.md", output=output,
                        config=config, client=fixture_client(name, fixtures), with_summary=True, pause=pause,
                        review_client=fixture_review_client((DATA_ROOT / "boundary_revision.json",
                                                           DATA_ROOT / "boundary_approve.json")) if quality else None)


@pytest.mark.parametrize("name,key,expected,executions", [
    ("calculation", "repair", "failed", 0), ("validation", "coverage", "partial", 1),
    ("quality_boundary", "quality", "partial", 1), ("quality_boundary", "model_calls", "partial", 1),
])
def test_budget_denies_new_handoff_before_next_call(tmp_path, name, key, expected, executions):
    limits = {"max_model_calls": 1} if key == "model_calls" else {"feedback_budget": {key: 0}}
    state = run_case(tmp_path / "job", name, repair=key == "repair", **limits)
    summary = inspect_summary(state)
    assert state.task_status == expected and state.budget_stop == key
    assert summary["pytest_processes"] == executions and summary["generation_calls"] == 1
    assert summary["review_calls"] == (1 if key == "quality" else 0)
    assert summary["budgets"]["blocked"] == key and not any(summary["budgets"]["used"].values())
    assert all(msg.message_id in state.consumed_message_ids for msg in state.messages)
    assert not summary["exported_quality_approved"]


def test_budget_for_another_category_does_not_block_repair(tmp_path):
    state = run_case(tmp_path / "job", repair=True, feedback_budget={"repair": 1, "coverage": 0, "quality": 0})
    assert state.task_status == "completed"
    assert inspect_summary(state)["budgets"]["used"] == {"repair": 1, "coverage": 0, "quality": 0}


def test_json_plan_two_pauses_restart_by_run_id_and_immutable_results(tmp_path, monkeypatch):
    plan = ROOT / "examples/workflow.json"
    monkeypatch.chdir(tmp_path)
    data = DATA_ROOT
    assert main(["run", "--demo", "--workflow", str(plan), "--pause-after", "test_quality_review",
                 "--source", str(data / "quality_boundary.py"), "--spec", str(data / "quality_boundary.md"),
                 "--fixture", str(data / "quality_boundary_round_01.json"),
                 "--fixture", str(data / "quality_boundary_round_02.json"),
                 "--review-fixture", str(data / "boundary_revision.json"),
                 "--review-fixture", str(data / "boundary_approve.json")]) == 0
    root, = (tmp_path / "outputs/workflow").iterdir()
    assert main(["history"]) == 0
    state = StateStore(root).load()
    assert state.workflow_status == "paused" and len(state.quality_assessments) == 1
    first = {path: file_digest(path) for path in (root / "node_results/01").glob("*/*.json")}
    second = resume_workflow(root, pause=lambda node: node == "test_execution")
    assert second.workflow_status == "paused" and second.current_round == 2
    with patch.object(FixtureClient, "generate_tests", side_effect=AssertionError), \
            patch("test_workflow.executors.LocalExecutor.__call__", side_effect=AssertionError):
        assert main(["resume", state.run_id]) == 0
    assert all(file_digest(path) == digest for path, digest in first.items())
    final = StateStore(root).load()
    summary = inspect_summary(final)
    assert summary["pytest_processes"] == 2 and summary["review_calls"] == summary["generation_calls"] == 2
    assert summary["exported_quality_approved"] and summary["budgets"]["used"]["quality"] == 1
    assert summary["budgets"]["model_calls"] == 4
    assert (root / "extensions/01/review_stats.json").is_file()
    assert (root / "extensions/02/coverage_stats.json").is_file()
    assert len(list((root / "extensions").glob("*/*.json"))) == 7
    events = [json.loads(line) for line in (root / "events.jsonl").read_bytes().splitlines()]
    assert [event["seq"] for event in events] == list(range(1, final.last_event_seq + 1))
    assert sum(event["type"] == "node_finished" for event in events) == 13
    assert len(final.messages) == len((root / "messages.jsonl").read_bytes().splitlines())
    assert main(["resume", state.run_id]) == 2


@pytest.mark.parametrize("change", ["fixture", "artifact", "event", "result", "state", "message"])
def test_refuse_corrupt_resume_without_new_work(tmp_path, change):
    root = tmp_path / "job"
    state = run_case(root, pause=lambda _: True)
    path = {"fixture": root / "resume/generation-0.json", "artifact": state.agent_state.history[0].test_path,
            "result": root / "node_results/01/test_generation/result.json", "event": root / "events.jsonl",
            "state": root / "state.json", "message": root / "messages.jsonl"}[change]
    if change == "state":
        path.write_text(state.updated(consumed_message_ids=(state.messages[0].message_id,)).canonical_json(), encoding="utf-8")
    elif change in {"event", "message"}:
        path.write_text("", encoding="utf-8")
    else:
        path.write_bytes(path.read_bytes() + b" ")
    checkpoint = (root / "state.json").read_bytes()
    with pytest.raises(ValueError):
        resume_workflow(root)
    assert (root / "state.json").read_bytes() == checkpoint
    assert not (root / "node_results/01/test_execution").exists()


def test_unclean_shutdown_after_client_result_reuses_saved_response(tmp_path):
    root = tmp_path / "job"
    original = StateStore.save

    def interrupt(store, state):
        original(store, state)
        if state.current_node == "test_generation" and (root / "node_results/01/test_generation/result.json").exists():
            raise KeyboardInterrupt

    with patch.object(StateStore, "save", interrupt), pytest.raises(KeyboardInterrupt):
        run_case(root)
    with (root / "events.jsonl").open("a") as stream:
        stream.write('{"seq":')
    with patch.object(FixtureClient, "generate_tests", side_effect=AssertionError):
        state = resume_workflow(root)
    assert state.task_status == "completed"
    assert inspect_summary(state)["generation_calls"] == 1


def test_resume_ignores_unrelated_directory(tmp_path):
    assert main(["resume", str(tmp_path)]) == 2
    assert not list(tmp_path.iterdir())


def test_resume_interrupted_execution_and_lock(tmp_path):
    root = tmp_path / "outputs/web" / ("a" * 32)
    with patch("test_workflow.executors.LocalExecutor.__call__", side_effect=KeyboardInterrupt), pytest.raises(KeyboardInterrupt):
        run_case(root, "validation")
    with exclusive_run(root):
        row, = records(tmp_path)
        assert row["status"] == "running" and not row["resumable"]
        with pytest.raises(OSError):
            resume_workflow(root)
    row, = records(tmp_path)
    assert row["status"] == "interrupted" and row["resumable"]
    final = resume_workflow(root)
    assert final.task_status == "completed" and final.selected_round == 2
    assert list(root.glob("interrupted/*/node_results/01/test_execution/context.json"))


def test_docker_failure_cannot_fall_back_or_expose_credentials(tmp_path):
    with patch("test_workflow.executors.subprocess.run", side_effect=FileNotFoundError("private-detail")) as run, \
            patch("test_workflow.executors.LocalExecutor.__call__", side_effect=AssertionError) as local:
        state = run_case(tmp_path / "run", backend="docker")
    local.assert_not_called()
    assert state.error_code == "docker_unavailable"
    assert "private-detail" not in state.canonical_json()
    command = run.call_args.args[0]
    assert "--network=none" in command and "--read-only" in command and "--pull=never" in command
    assert "--cap-drop=ALL" in command and "--security-opt=no-new-privileges" in command
    assert {"--user=65534:65534", "--cpus=1", "--pids-limit=64"} <= set(command)
    assert not any(arg.startswith(("-v", "--volume", "--mount", "--env")) for arg in command)
    assert set(json.loads(run.call_args.kwargs["input"])) == {"source", "tests", "round", "timeout", "plugin"}


def test_resume_of_real_mode_reloads_credentials_without_repeating_generation(tmp_path):
    from test_workflow.agents.test_generation.core.config import AppConfig
    from test_workflow.agents.test_generation.core.llm_client import DeepSeekClient
    from test_workflow.agents.test_generation.core.models import ModelInfo

    settings = AppConfig(model="review-test", api_key="never-save-this-value")
    model = DeepSeekClient(settings)
    root = tmp_path / "real"
    with patch.object(DeepSeekClient, "generate_tests", side_effect=fixture_client("calculation").generate_tests):
        state = run_workflow(source=DATA_ROOT / "calculation.py", specification=DATA_ROOT / "calculation.md",
                             output=root, client=model, config=WorkflowConfig(mode="real", model=ModelInfo.from_config(settings)),
                             pause=lambda _: True)
    assert state.workflow_status == "paused"
    assert "never-save-this-value" not in (root / "resume.json").read_text(encoding="utf-8")
    with patch("test_workflow.service.load_config", return_value=AppConfig(model="other", api_key="different")), \
            pytest.raises(ValueError):
        resume_workflow(root)
    with patch("test_workflow.service.load_config", return_value=settings), \
            patch.object(DeepSeekClient, "generate_tests", side_effect=AssertionError) as generation:
        final = resume_workflow(root)
    generation.assert_not_called()
    assert final.task_status == "completed" and inspect_summary(final)["generation_calls"] == 1


@pytest.mark.parametrize("options", [
    {"backend": "other"}, {"feedback_budget": {"repair": True}}, {"feedback_budget": {"coverage": 4}},
    {"max_model_calls": 0}, {"api_key": "not-a-setting"}, {"observers": [{"agent_id": "watch", "module": "x"}]},
    {"observers": [{"agent_id": "test_execution"}]}, {"observers": [{"agent_id": "audit"}, {"agent_id": "AUDIT"}]},
])
def test_json_plan_rejects_untrusted_settings(options):
    with pytest.raises(ValueError):
        WorkflowPlan.model_validate(options)
