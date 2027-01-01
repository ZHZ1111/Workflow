"""Discover persisted local jobs without importing tests or contacting a model."""

import json
from pathlib import Path
import re

from .recovery import writer_active
from .storage import task_path


def records(project: Path, *, web_only=False):
    for kind in (("web",) if web_only else ("web", "workflow")):
        parent = project.resolve() / "outputs" / kind
        if not parent.is_dir() or parent.resolve() != parent:
            continue
        for folder in parent.iterdir():
            pattern = r"[a-f0-9]{32}" if kind == "web" else r"run-[a-f0-9]{32}"
            if not re.fullmatch(pattern, folder.name) or not folder.is_dir() or folder.resolve() != folder:
                continue
            try:
                state = json.loads(task_path(folder, "state.json").read_bytes())
                if (Path(state["run_dir"]) != folder or not re.fullmatch(r"run-[a-f0-9]{32}", state["run_id"])
                        or state["workflow_status"] not in {"pending", "running", "paused", "finished", "error"}
                        or not isinstance(state["started_at"], str)):
                    continue
                config = state["config"]
                status = {"pending": "interrupted", "running": "interrupted", "error": "failed"}.get(
                    state["workflow_status"], state["workflow_status"])
                if status == "interrupted" and writer_active(folder):
                    status = "running"
                yield {"id": folder.name, "run_id": state["run_id"], "interface": kind,
                       "mode": config["mode"], "backend": config.get("backend", "local"),
                       "started_at": state["started_at"], "status": status, "task_status": state.get("task_status"),
                       "round": state["current_round"], "quality_review_enabled": config.get("quality_review_enabled", False),
                       "resumable": status in {"interrupted", "paused"} and (folder / "resume.json").is_file()}
            except (OSError, KeyError, TypeError, ValueError, AttributeError, RecursionError):
                continue


def find_task(project, target):
    path = Path(target)
    if path.is_dir():
        return path
    if re.fullmatch(r"(?:run-)?[a-f0-9]{32}", target):
        for record in records(project):
            if target in {record["id"], record["run_id"]}:
                return project / "outputs" / record["interface"] / record["id"]
    raise ValueError("task not found")
