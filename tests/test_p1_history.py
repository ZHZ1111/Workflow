"""Exercise real loopback HTTP, simulated server restarts and bounded history."""

from contextlib import contextmanager
import json
from hashlib import sha256
import threading
import time
from unittest.mock import patch
from urllib.error import HTTPError

import pytest

from test_workflow.executors import LocalExecutor
from test_workflow.web import WebServer, validate_payload
from test_workflow_web import call, wait_job


@contextmanager
def web(root):
    with WebServer(("127.0.0.1", 0), root) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join(5)


def test_pause_and_resume_across_two_restarts(tmp_path):
    entered, release = threading.Event(), threading.Event()
    original = LocalExecutor.__call__

    def hold(self, *args, **kwargs):
        entered.set()
        assert release.wait(15)
        return original(self, *args, **kwargs)

    with web(tmp_path) as base, patch.object(LocalExecutor, "__call__", hold):
        _, created = call(base, "/api/runs", {"demo": "quality_boundary"})
        identity = created["id"]
        route = "/api/runs/" + identity
        assert entered.wait(15)
        try:
            assert call(base, route + "/pause", {})[0] == 202
            assert call(base, route)[1]["pauseRequested"]
        finally:
            release.set()
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            _, paused = call(base, route)
            if paused["status"] not in {"queued", "running"}:
                break
            time.sleep(0.1)
        assert paused["status"] == "paused" and paused["resumable"]
        assert paused["state"]["current_node"] == "test_execution"
    with web(tmp_path) as base, patch("test_workflow.service.load_config", side_effect=AssertionError):
        history = call(base, "/api/runs")[1]["runs"]
        assert len(history) == 1 and history[0]["id"] == identity and history[0]["resumable"]
        assert "agent_state" not in json.dumps(history)
        assert call(base, route)[1]["status"] == "paused"
        with pytest.raises(HTTPError) as changed:
            call(base, route + "/resume", {"backend": "docker"})
        assert changed.value.code == 400
        assert call(base, route + "/resume", {})[0] == 202
        finished = wait_job(base, identity)
        assert finished["status"] == "finished" and not finished["resumable"]
        assert finished["summary"]["pytest_processes"] == 2 and finished["summary"]["review_calls"] == 2
        assert finished["summary"]["exported_quality_approved"]
    with web(tmp_path) as base:
        row, = call(base, "/api/runs")[1]["runs"]
        assert row["task_status"] == "completed" and row["status"] == "finished"
        download = call(base, route + "/files/tests")[1]
        assert sha256(download).hexdigest() == finished["summary"]["final_test_sha256"]
        assert download.decode().splitlines() == finished["testCode"].splitlines()
        assert call(base, route)[1]["summary"] == finished["summary"]
        with pytest.raises(HTTPError) as stopped:
            call(base, route + "/resume", {})
        assert stopped.value.code == 409


def test_history_ignores_malformed_and_unrelated_directories(tmp_path):
    for name in ("foreign", "a" * 32):
        directory = tmp_path / "outputs/web" / name
        directory.mkdir(parents=True)
        (directory / "state.json").write_text("bad data", encoding="utf-8")
    with web(tmp_path) as base:
        assert call(base, "/api/runs")[1] == {"runs": []}
        with pytest.raises(HTTPError) as absent:
            call(base, "/api/runs/" + "a" * 32 + "/resume", {})
        assert absent.value.code == 404


def test_http_budget_and_backend_contract():
    config = validate_payload({"source": "x", "spec": "x", "backend": "docker",
                               "max_model_calls": 2, "feedback_budget": {"quality": 0}})["config"]
    assert config.backend == "docker" and config.max_model_calls == 2 and config.feedback_budget.quality == 0
    assert validate_payload({"demo": "calculation", "backend": "docker"})["config"].backend == "docker"
    for bad in ({"demo": "validation", "backend": "shell"}, {"demo": "calculation", "image": "unknown"},
                {"source": "x", "spec": "x", "max_model_calls": False}):
        with pytest.raises(ValueError):
            validate_payload(bad)
