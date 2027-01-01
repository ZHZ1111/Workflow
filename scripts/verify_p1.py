"""Run the packaged demos via HTTP and exercise CLI recovery, with no model calls."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import threading
import time
from urllib.request import Request, urlopen
from uuid import uuid4

from test_workflow.reporting import inspect_summary
from test_workflow.executors import DockerExecutor
from test_workflow.service import DATA_ROOT
from test_workflow.state import StateStore
from test_workflow.web import WebServer

ROOT = Path(__file__).resolve().parents[1]


def check(output, backend, name):
    state = StateStore(output).load()
    summary = inspect_summary(state)
    rounds = 2 if name in {"validation", "quality_boundary"} else 1
    assert summary["backend"] == backend and summary["total_external_requests"] == 0
    assert summary["pytest_processes"] == rounds and summary["rounds"] == rounds
    assert summary["task_status"] == ("needs_review" if name == "discount" else "completed")
    assert state.workflow_status == "finished"
    if name == "quality_boundary":
        assert summary["exported_quality_approved"]
        assert [row["quality"]["matrix"]["covered"] for row in summary["round_details"]] == [2, 3]
        assert summary["budgets"]["used"]["quality"] == 1
    if backend == "docker":
        assert len([ref for ref in state.artifacts if ref.path.endswith("/backend.json")]) == rounds
    return {key: summary[key] for key in ("backend", "task_status", "pytest_processes", "total_external_requests",
                                         "generation_calls", "review_calls", "selected_round", "budgets")}


def check_container(root):
    """Exercise the real timeout path, and verify the effective runtime limits."""
    workspace = root / "container"
    candidate = workspace / "rounds/01"
    candidate.mkdir(parents=True)
    (workspace / "subject.py").write_text("def total(): return 1\n", encoding="utf-8")
    test = candidate / "test_subject.py"
    test.write_text("""import os
from subject import total

def test_container():
    assert total() == 1
    assert os.getuid() == 65534
    assert os.statvfs('/').f_flag & os.ST_RDONLY
    assert os.listdir('/sys/class/net') == ['lo']
    assert 'DEEPSEEK_API_KEY' not in os.environ
""", encoding="utf-8")
    runner = DockerExecutor()
    assert runner(workspace, timeout=30, round_number=1).candidate_all_passed
    test.write_text("import time\ndef test_slow(): time.sleep(15)\n", encoding="utf-8")
    observed = runner(workspace, timeout=2, round_number=1)
    assert observed.execution.timed_out and observed.coverage.status == "unavailable"
    print("Verified container identity, read-only root, network isolation and timeout.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("local", "docker"), default="local")
    backend = parser.parse_args().backend
    root = ROOT / "outputs" / ("p1-" + uuid4().hex[:10])
    root.mkdir(parents=True)
    cases = {}
    print(root, flush=True)
    if backend == "docker":
        check_container(root)
    with WebServer(("127.0.0.1", 0), root) as server:
        base = f"http://127.0.0.1:{server.server_port}/api/runs"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for sample in ("calculation", "validation", "discount", "quality_boundary"):
                body = json.dumps({"demo": sample, "backend": backend}).encode()
                with urlopen(Request(base, data=body, headers={"Content-Type": "application/json"}), timeout=15) as r:
                    identity = json.load(r)["id"]
                deadline = time.monotonic() + 240
                while time.monotonic() < deadline:
                    with urlopen(f"{base}/{identity}", timeout=15) as r:
                        job = json.load(r)
                    if job["status"] not in {"queued", "running"}:
                        break
                    time.sleep(0.3)
                assert job["status"] == "finished", (sample, job.get("error"), job.get("status"))
                cases[sample] = check(Path(job["outputDir"]), backend, sample)
                print(sample, cases[sample]["task_status"], flush=True)
        finally:
            server.shutdown()
            thread.join(5)
    command = [sys.executable, "-m", "test_workflow"]
    output = root / "cli"
    subprocess.run([*command, "run", "--demo", "--backend", backend, "--workflow", ROOT / "examples/workflow.json",
                    "--source", DATA_ROOT / "quality_boundary.py", "--spec", DATA_ROOT / "quality_boundary.md",
                    "--fixture", DATA_ROOT / "quality_boundary_round_01.json", "--fixture", DATA_ROOT / "quality_boundary_round_02.json",
                    "--review-fixture", DATA_ROOT / "boundary_revision.json", "--review-fixture", DATA_ROOT / "boundary_approve.json",
                    "--pause-after", "test_quality_review", "--output", output], check=True, timeout=180)
    assert StateStore(output).load().workflow_status == "paused"
    subprocess.run([*command, "resume", output], check=True, timeout=180)
    cases["cli_resume"] = check(output, backend, "quality_boundary")
    assert len(list(output.glob("extensions/*/*.json"))) == 7
    (root / "results.json").write_text(json.dumps(cases, indent=2) + "\n", encoding="utf-8")
    print("Verified four HTTP demos and one resumed CLI workflow.", flush=True)


if __name__ == "__main__":
    main()
