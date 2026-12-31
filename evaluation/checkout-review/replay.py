"""Re-run the checkout experiment using only Python and pytest, with no model calls."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET


HERE = Path(__file__).resolve().parent
MARKER = '    return {"subtotal": subtotal,'
CHANGES = {
    "original": "",
    "reverse_cart": "    items.reverse()\n",
    "repeat_fee": (
        '    if getattr(checkout, "_previous", None) is items:\n'
        '        shipping += 1\n'
        '    checkout._previous = items\n'
    ),
}


def run_one(work, source, tests):
    work.mkdir()
    (work / "subject.py").write_text(source, encoding="utf-8")
    (work / "test_subject.py").write_bytes(tests)
    (work / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items()
           if k.upper() in {"SYSTEMROOT", "WINDIR", "PATH", "PATHEXT", "TEMP", "TMP", "COMSPEC"}}
    env.update(PYTHONUTF8="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONDONTWRITEBYTECODE="1")
    result = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-c", "pytest.ini", "-q",
         "-p", "no:cacheprovider", "--noconftest", "--tb=line",
         "--junitxml=result.xml", "test_subject.py"],
        cwd=work, env=env, capture_output=True, encoding="utf-8", timeout=30,
    )
    if result.returncode not in (0, 1) or not (work / "result.xml").is_file():
        raise RuntimeError(result.stdout + result.stderr)
    tests = ET.parse(work / "result.xml").findall(".//testcase")
    if not tests or any(case.find("error") is not None or case.find("skipped") is not None for case in tests):
        raise RuntimeError("Execution incomplete.\n" + result.stdout)
    failures = [case.attrib["name"] for case in tests if case.find("failure") is not None]
    if bool(result.returncode) != bool(failures):
        raise RuntimeError("Exit code and test failures disagree.")
    return {"total": len(tests), "passed": len(tests) - len(failures), "failed_tests": failures}


def main():
    records = json.loads((HERE / "records.json").read_text(encoding="utf-8"))
    for name, digest in records["files"].items():
        if hashlib.sha256((HERE / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Snapshot differs from the recorded version: {name}")
    source = (HERE / "subject.py").read_text(encoding="utf-8")
    if source.count(MARKER) != 1:
        raise ValueError("Unexpected checkout source.")
    observations = {}
    print("Case  Source         Passed   Failed tests")
    with tempfile.TemporaryDirectory(dir=HERE, prefix="replay-") as folder:
        for sample in records["runs"]:
            for row in sample["rounds"]:
                label = row["id"]
                tests = (HERE / row["file"]).read_bytes()
                observations[label] = {}
                for name, change in CHANGES.items():
                    variant = source.replace(MARKER, change + MARKER)
                    result = run_one(Path(folder) / (label + "-" + name), variant, tests)
                    observations[label][name] = result
                    counts = f"{result['passed']}/{result['total']}"
                    failures = ", ".join(result["failed_tests"]) or "-"
                    print(f"{label:6}{name:15}{counts:9}{failures}", flush=True)
                    if name == "original" and result["passed"] != row["collected"]:
                        raise RuntimeError("The original suite no longer passes.")
    expected = json.loads((HERE / "observed.json").read_text(encoding="utf-8"))
    if expected != observations:
        print("The output differs from observed.json. Check the failed test names above.")
        return 1
    print("All 12 comparisons reproduced.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
