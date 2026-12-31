"""Build a deterministic requirement list and resolve review claims against this round."""

import ast
import json
import re
from pathlib import Path

from .storage import verify_artifact

_TAG = re.compile(r"^\[(R[0-9]{1,6})\]\s+(.+)$")
_ITEM = re.compile(r"^(?:[-*+]|\d+[.)])\s+")


def requirements(spec: str, auto: bool) -> dict[str, str]:
    """Explicit IDs define the scope. Otherwise use list clauses or plain lines."""
    tagged, items, prose = {}, [], []
    fence = False
    for raw in spec.splitlines():
        line = raw.strip()
        if line.startswith(("```", "~~~")):
            fence = not fence
            continue
        if fence or not line or line.startswith("#"):
            continue
        body = _ITEM.sub("", line)
        match = _TAG.fullmatch(body)
        if match:
            key, text = match.groups()
            if key in tagged:
                raise ValueError("duplicate requirement ID")
            tagged[key] = text
        elif auto:
            if body.startswith("|"):
                continue
            target = items if body != line else prose
            target.extend(part.strip() for part in body.split("；") if part.strip())
    result = tagged or {f"R{i:02d}": text for i, text in enumerate(items or prose or ([spec.strip()] if auto else []), 1)}
    if len(result) > 80:
        raise ValueError("mark at most 80 key requirements with [R01], [R02], ...")
    return result


def assertions(generated) -> dict[str, dict]:
    """Only direct, unconditional assertions and pytest.raises blocks in mapped tests."""
    mappings = {item.test_function: list(item.scenario_ids) for item in generated.mappings}
    code = generated.code
    # AST columns are UTF-8 byte offsets. Index once for suites with many assertions.
    lines = code.encode("utf-8").splitlines(keepends=True)
    catalog = {}
    for fn in ast.parse(code).body:
        if not isinstance(fn, ast.FunctionDef) or fn.name not in mappings:
            continue
        for node in fn.body:
            if isinstance(node, (ast.Return, ast.Raise)):
                break
            if isinstance(node, ast.With) and len(node.items) == 1:
                expr = node.items[0].context_expr
                if not isinstance(expr, ast.Call) or ast.unparse(expr.func) != "pytest.raises":
                    continue
            elif not isinstance(node, ast.Assert) or isinstance(node.test, ast.Constant):
                continue
            key = f"{fn.name}@{node.lineno}.{node.col_offset}"
            snippet = lines[node.lineno - 1:node.end_lineno]
            snippet[-1] = snippet[-1][:node.end_col_offset]
            snippet[0] = snippet[0][node.col_offset:]
            catalog[key] = {"test": fn.name, "line": node.lineno, "assertion": b"".join(snippet).decode("utf-8"),
                            "scenario_ids": mappings[fn.name]}
    return catalog


def resolve_checks(decision, spec, auto, generated):
    expected = requirements(spec, auto)
    checks = {row.requirement_id: row for row in decision.matrix}
    if checks.keys() != expected.keys():
        raise ValueError("matrix must cover exactly the declared requirement IDs")
    evidence = assertions(generated) if expected else {}
    findings = {item.finding_id: item for item in decision.findings}
    rows = []
    for key, text in expected.items():
        check = checks[key]
        row = {"requirement": text, **check.model_dump(mode="json")}
        if check.status == "covered":
            if check.evidence_id not in evidence:
                raise ValueError("unknown assertion in this candidate")
            row.update(evidence[check.evidence_id])
        else:
            finding = findings[check.finding_id]
            quote = finding.spec_quote
            if not quote or (quote not in text and text not in quote) or quote not in spec:
                raise ValueError("finding must quote the corresponding requirement")
            row["description"] = finding.description
        rows.append(row)
    return rows


def verified_matrix(state, decision, number, evidence):
    business = state.agent_state
    rows = resolve_checks(decision, business.behavior_specification, state.config.auto_requirements,
                          business.history[number - 1].generated)
    if not rows:
        return None
    refs = [ref for ref in evidence if ref.kind == "execution_evidence" and ref.round == number
            and Path(ref.path).name == "pytest_result.json"]
    if len(refs) != 1:
        raise ValueError("missing pytest result for matrix")
    report = json.loads(verify_artifact(state.run_dir, refs[0]).read_text(encoding="utf-8"))
    if not report.get("completed") or report.get("exit_code") != 0:
        raise ValueError("matrix requires a completed pytest run")
    passed = {item["nodeid"].split("[", 1)[0].split("::")[-1] for item in report["reports"]
              if item["when"] == "call" and item["outcome"] == "passed" and not item.get("xfail")}
    covered = [row for row in rows if row["status"] == "covered"]
    if any(row["test"] not in passed for row in covered):
        raise ValueError("assertion is not in a test that passed in this round")
    return {"total": len(rows), "covered": len(covered), "percent": round(100 * len(covered) / len(rows), 1),
            "rows": rows}
