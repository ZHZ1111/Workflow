"""End-to-end checks use real pytest and only packaged, unmodified example inputs."""

from pathlib import Path
from unittest.mock import patch

import pytest

from test_workflow.agents.test_generation.core.models import GeneratedTests
from test_workflow.quality_contracts import ReviewDecision
from test_workflow.reporting import inspect_summary, candidate_diffs
from test_workflow.requirements import assertions, requirements, resolve_checks
from test_workflow.service import DATA_ROOT
from test_workflow.state import StateStore
from test_workflow.web import validate_payload
from test_workflow_web import call, server, wait_job

SPEC = (DATA_ROOT / "quality_boundary.md").read_text("utf8")
FIRST = GeneratedTests.model_validate_json((DATA_ROOT / "quality_boundary_round_01.json").read_bytes())
SECOND = GeneratedTests.model_validate_json((DATA_ROOT / "quality_boundary_round_02.json").read_bytes())
APPROVE = ReviewDecision.model_validate_json((DATA_ROOT / "boundary_approve.json").read_bytes())
REVISE = ReviewDecision.model_validate_json((DATA_ROOT / "boundary_revision.json").read_bytes())


def test_scope_and_evidence_catalog():
    assert requirements("# Title\n- A；B\n- C", True) == {"R01": "A", "R02": "B", "R03": "C"}
    assert requirements("first\nsecond", True) == {"R01": "first", "R02": "second"}
    assert requirements("untagged historical spec", False) == {}
    assert requirements("- [R81] text\n- other", True) == {"R81": "text"}
    assert requirements(SPEC, False) == requirements(SPEC, True)
    with pytest.raises(ValueError):
        requirements("[R1] A\n- [R1] B", False)
    with pytest.raises(ValueError):
        requirements("- item\n" * 81, True)
    assert len(assertions(FIRST)) == 2
    rows = resolve_checks(APPROVE, SPEC, True, SECOND)
    assert rows[2]["assertion"] == "assert discounted_total(100) == 90"
    assert rows[2]["scenario_ids"] == ["at_threshold"]
    assert resolve_checks(REVISE, SPEC, False, FIRST)[2]["finding_id"] == "boundary-100"


def test_only_test_body_assertions_are_evidence():
    code = """def test_below_threshold():
    assert True
    def nested():
        assert discounted_total(50) == 50
    if False:
        assert discounted_total(100) == 90
    with pytest.raises(ValueError):
        discounted_total(-1)
    return
    assert False
"""
    evidence = assertions(FIRST.updated(code=code))
    assert list(evidence) == ["test_below_threshold@7.4"]
    assert "discounted_total(-1)" in evidence["test_below_threshold@7.4"]["assertion"]
    text = 'assert "中文" == (\n        get_text()\n    )'
    code = "def test_below_threshold():\n    " + text + "\n"
    assert assertions(FIRST.updated(code=code))["test_below_threshold@2.4"]["assertion"] == text


def test_unguarded_approval_and_invalid_references_are_refused():
    for rows in [(), APPROVE.matrix[:2], APPROVE.matrix + (APPROVE.matrix[0].updated(requirement_id="R97"),)]:
        with pytest.raises(ValueError):
            resolve_checks(APPROVE.updated(matrix=rows), SPEC, True, SECOND)
    with pytest.raises(ValueError):
        resolve_checks(APPROVE, SPEC, False, FIRST)
    with pytest.raises(ValueError):
        APPROVE.updated(matrix=(APPROVE.matrix[0],) * 2)
    with pytest.raises(ValueError):
        APPROVE.updated(matrix=REVISE.matrix)
    with pytest.raises(ValueError):
        REVISE.updated(findings=())
    with pytest.raises(ValueError):
        resolve_checks(REVISE.updated(findings=(REVISE.findings[0].updated(spec_quote="金额为 50 时返回 50。"),)),
                       SPEC, False, FIRST)


@pytest.mark.parametrize("payload", [
    {"demo": "unknown"}, {"demo": []}, {"demo": "../calculation"},
    {"demo": "calculation", "source": "print(1)"}, {"demo": "quality_boundary", "mode": "real"},
])
def test_demo_id_cannot_be_combined_with_other_inputs(payload):
    with pytest.raises(ValueError):
        validate_payload(payload)


@pytest.mark.parametrize("name,status,count", [
    ("calculation", "completed", 1), ("validation", "completed", 2),
    ("quality_boundary", "completed", 2), ("discount", "needs_review", 1),
])
def test_bundled_demo_requires_no_config_or_api(server, name, status, count):
    _, base = server
    with patch("test_workflow.web.load_config", side_effect=AssertionError) as config, \
            patch("test_workflow.web.DeepSeekClient") as client, patch("test_workflow.web.DeepSeekReviewClient") as review:
        _, task = call(base, "/api/runs", {"demo": name})
        job = wait_job(base, task["id"])
    for forbidden in (config, client, review):
        forbidden.assert_not_called()
    assert job["status"] == "finished" and job["summary"]["task_status"] == status
    summary = job["summary"]
    assert summary["mode"] == "offline" and summary["external_requests"] == 0
    assert summary["pytest_processes"] == count
    assert len(summary["test_diffs"]) == count - 1
    if count == 2:
        assert summary["test_diffs"][0]["added"] > 0
    if name == "quality_boundary":
        state = StateStore(Path(job["outputDir"])).load()
        rebuilt = inspect_summary(state)
        before, after = [row["quality"]["matrix"] for row in rebuilt["round_details"]]
        assert before["covered"] == 2 and before["total"] == 3
        assert after["covered"] == 3 and after["percent"] == 100
        assert before["rows"][-1]["finding_id"] == "boundary-100"
        assert "规格覆盖矩阵" in job["reportMarkdown"]
        assert rebuilt["test_diffs"] == summary["test_diffs"]
        assert "+def test_at_threshold():" in summary["test_diffs"][0]["lines"]
        assert rebuilt["selected_round"] == 2 and rebuilt["exported_quality_approved"]
        assert any(msg["type"] == "quality_feedback" and msg["consumer_round"] == 2 for msg in rebuilt["messages"])


def test_all_adjacent_candidates_and_missing_code():
    from types import SimpleNamespace

    def snapshot(number, code):
        return SimpleNamespace(number=number, generated=SimpleNamespace(code=code))

    rows = candidate_diffs([snapshot(1, "old\n"), snapshot(2, "new\n"), snapshot(3, None)])
    assert rows[0]["added"] == rows[0]["removed"] == 1
    assert rows[0]["lines"][-2:] == ["-old", "+new"]
    assert not rows[1]["available"] and not rows[1]["lines"]
