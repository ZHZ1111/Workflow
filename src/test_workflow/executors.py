"""Production execution backends share the same host-side observation contract."""

import base64
import json
import subprocess
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from .adapters.execution import ExecutionGateError
from .agents.test_generation.core.models import CoverageResult, ExecutionResult
from .agents.test_generation.core.tools import run_tests_with_coverage
from .agents.test_generation.core.tools.coverage_runner import CoverageRunResult, parse_coverage_json
from .agents.test_generation.core.tools.coverage_mapper import build_coverage_source_hints
from .agents.test_generation.core.tools.source_reader import read_source
from .agents.test_generation.core.tools.test_runner import (
    _classify, _create_artifacts, _read_observations, _truncate_text, _validate_workspace,
)
from .storage import atomic_write

IMAGE = "test-workflow-runner:1"
FILES = {"stdout.txt", "stderr.txt", "pytest.xml", "pytest_result.json", "coverage.json"}


class LocalExecutor:
    def __init__(self, run=run_tests_with_coverage):
        self.run = run

    def __call__(self, workspace, *, timeout, round_number):
        return self.run(workspace, timeout=timeout, round_number=round_number)


class DockerExecutor:
    """Pass only the two inputs and the recorder by stdin. No host volume or key."""

    def __call__(self, workspace, *, timeout, round_number):
        root, tests = _validate_workspace(Path(workspace), round_number)
        target = root / "subject.py"
        plugin = Path(__file__).parent / "agents/test_generation/core/tools/_pytest_results.py"
        payload = {key: base64.b64encode(path.read_bytes()).decode("ascii")
                   for key, path in (("source", target), ("tests", tests), ("plugin", plugin))}
        payload.update(timeout=timeout, round=round_number)
        name = "workflow-" + uuid4().hex
        command = ["docker", "run", "--rm", "-i", "--name", name, "--pull=never", "--network=none",
                   "--read-only", "--user=65534:65534", "--cap-drop=ALL", "--security-opt=no-new-privileges",
                   "--cpus=1", "--memory=384m", "--memory-swap=384m", "--pids-limit=64",
                   "--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=64m,mode=1777", IMAGE]
        started = perf_counter()
        try:
            process = subprocess.run(command, input=json.dumps(payload).encode(), capture_output=True,
                                     timeout=timeout + 40, check=False)
        except (subprocess.TimeoutExpired, KeyboardInterrupt) as error:
            try:
                subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=10, check=False)
            except (OSError, subprocess.TimeoutExpired):
                pass
            if isinstance(error, KeyboardInterrupt):
                raise
            raise ExecutionGateError("docker_runner_timeout") from None
        except OSError:
            raise ExecutionGateError("docker_unavailable") from None
        if process.returncode:
            raise ExecutionGateError("docker_unavailable" if process.returncode == 125 else "docker_runner_failed")
        try:
            response = json.loads(process.stdout)
            code, files = response["exit_code"], response["files"]
            if (code is not None and type(code) is not int) or not isinstance(files, dict) or not FILES.issuperset(files):
                raise ValueError
            data = {key: base64.b64decode(value, validate=True) for key, value in files.items()}
            if any(len(value) > 4 * 1024 * 1024 for value in data.values()):
                raise ValueError
        except (KeyError, ValueError, TypeError, RecursionError):
            raise ExecutionGateError("docker_invalid_response") from None
        directory = _create_artifacts(root, round_number)
        for key, value in data.items():
            (directory / key).write_bytes(value)
        counters, details, complete, recorded, error = _read_observations(directory / "pytest_result.json")
        if code is None:
            kind = "timeout"
        elif error or not complete or recorded != code:
            raise ExecutionGateError("docker_invalid_checkpoint")
        else:
            kind = _classify(code, counters)
        stdout, out_cut = _truncate_text(data.get("stdout.txt", b"").decode("utf8", "replace"))
        stderr, err_cut = _truncate_text(data.get("stderr.txt", b"").decode("utf8", "replace") + "\n" + details)
        result = ExecutionResult(kind=kind, exit_code=code, timed_out=code is None, **counters,
                                 stdout=stdout, stderr=stderr, duration_seconds=perf_counter() - started,
                                 stdout_truncated=out_cut, stderr_truncated=err_cut)
        coverage = (parse_coverage_json(directory / "coverage.json", target_file=target) if code is not None
                    else CoverageResult(target_file=target, status="unavailable", error="docker_pytest_timeout"))
        hints = build_coverage_source_hints(read_source(target).code, coverage)
        atomic_write(directory / "execution.json", result.canonical_json(indent=2) + "\n")
        atomic_write(directory / "coverage_result.json", coverage.canonical_json(indent=2) + "\n")
        atomic_write(directory / "coverage_source_hints.json", json.dumps(hints, ensure_ascii=False))
        atomic_write(directory / "backend.json", json.dumps({"backend": "docker", "image": IMAGE}))
        return CoverageRunResult(execution=result, coverage=coverage, artifacts=directory, source_hints=hints)
