"""One container, one candidate. Only a bounded JSON response leaves the container."""

import base64
import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    request = json.load(sys.stdin)
    root = Path("/tmp/task")
    root.mkdir()
    os.chdir(root)
    tests = Path("rounds") / f"{request['round']:02d}" / "test_subject.py"
    tests.parent.mkdir(parents=True)
    for key, path in (("source", Path("subject.py")), ("tests", tests), ("plugin", Path("record_calls.py"))):
        path.write_bytes(base64.b64decode(request[key], validate=True))
    env = dict(PATH=os.environ["PATH"], PYTHONPATH=str(root), PYTHONDONTWRITEBYTECODE="1",
               PYTHONUTF8="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", TESTGEN_EXECUTION_REPORT=str(root / "pytest_result.json"))
    cmd = [sys.executable, "-P", "-m", "coverage"]
    code = None
    with open("stdout.txt", "wb") as out, open("stderr.txt", "wb") as err:
        try:
            code = subprocess.run([*cmd, "run", "--branch", "-m", "pytest", "-q", "--tb=short", "--noconftest",
                                   "--import-mode=importlib", "-p", "no:cacheprovider", "-p", "record_calls",
                                   "--junitxml=pytest.xml", str(tests)], stdin=subprocess.DEVNULL,
                                  stdout=out, stderr=err, env=env, timeout=request["timeout"]).returncode
        except subprocess.TimeoutExpired:
            pass
        if code is not None:
            subprocess.run([*cmd, "json", "-o", "coverage.json", "subject.py"], env=env, timeout=20,
                           stdin=subprocess.DEVNULL, stdout=out, stderr=err)
    files = {}
    for name in ("pytest_result.json", "coverage.json", "stdout.txt", "stderr.txt", "pytest.xml"):
        path = Path(name)
        if path.is_file() and not path.is_symlink():
            with path.open("rb") as stream:
                data = stream.read(65536 if name.endswith(".txt") else 4 * 1024 * 1024 + 1)
            if len(data) <= 4 * 1024 * 1024:
                files[name] = base64.b64encode(data).decode("ascii")
    print(json.dumps({"exit_code": code, "files": files}))


if __name__ == "__main__":
    main()
