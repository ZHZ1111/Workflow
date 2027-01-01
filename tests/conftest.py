from pathlib import Path
import sys
import tempfile

import pytest

from contract_examples import load_example
from test_workflow.workflow import create_run

ROOT = Path(__file__).resolve().parents[1]


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    """Avoid long Windows temp paths for nested run/round/coverage directories."""
    if sys.platform != "win32" or config.option.basetemp is not None:
        return
    output = ROOT / "outputs"
    output.mkdir(exist_ok=True)
    directory = tempfile.TemporaryDirectory(dir=output, prefix="t-", ignore_cleanup_errors=True)
    config.add_cleanup(directory.cleanup)
    # pytest resets --basetemp. Use a fresh child of our own private directory.
    config.option.basetemp = str(Path(directory.name) / "work")


@pytest.fixture
def contract_example(tmp_path):
    """Shared loader for checked-in contracts recorded on another machine."""
    def load(path, model):
        return load_example(path, model, tmp_path)
    return load


@pytest.fixture
def initial(tmp_path):
    return create_run(source=ROOT / "examples/calculation.py",
                      specification=ROOT / "examples/calculation.md", output=tmp_path)
