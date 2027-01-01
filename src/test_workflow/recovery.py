"""Restart from validated node records without rerunning committed side effects."""

from contextlib import contextmanager
import json
import os
from uuid import uuid4

from .contracts import AgentContext, AgentResult, Message
from .events import Event, EventWriter, MessageWriter
from .state import StateStore, WorkflowState
from .storage import atomic_write, file_digest, task_path, verify_artifact


@contextmanager
def exclusive_run(root, *, probe=False):
    """OS-owned lock released even if the process exits without a finally block."""
    path = root / ".writer.lock"
    if path.is_symlink() or path.is_junction():
        raise ValueError("invalid lock path")
    with path.open("rb" if probe else "a+b") as stream:
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def writer_active(root):
    """Distinguish a running process from an abandoned snapshot without writing."""
    try:
        with exclusive_run(root, probe=True):
            return False
    except FileNotFoundError:
        return False
    except OSError:
        return True


def save_recipe(state, with_summary, client, reviewer):
    """Package only validated, static fixture data. Never serialize a live client."""
    root = state.run_dir
    folder = root / "resume"
    folder.mkdir()
    recipe = {"run": file_digest(root / "run.json"), "summary": with_summary, "generation": [], "review": []}
    if state.config.mode == "offline":
        for role, provider in (("generation", client), ("review", reviewer)):
            for i, source in enumerate(getattr(provider, "paths", ())):
                target = folder / f"{role}-{i}.json"
                atomic_write(target, source.read_text(encoding="utf-8"))
                recipe[role].append(file_digest(target))
    atomic_write(root / "resume.json", json.dumps(recipe))


def load_recipe(root):
    recipe = json.loads(task_path(root, "resume.json").read_text(encoding="utf-8"))
    run = task_path(root, "run.json")
    if recipe["run"] != file_digest(run) or type(recipe["summary"]) is not bool:
        raise ValueError("invalid restart recipe")
    initial = WorkflowState.model_validate_json(run.read_bytes())
    if initial.run_dir != root or initial.workflow_status != "pending" or initial.config.mode == "demo":
        raise ValueError("invalid initial state")
    business = initial.agent_state
    if (business.request.source_path.read_bytes() != business.source_info.source_code.encode(business.source_info.encoding)
            or business.request.spec_path.read_text(encoding="utf-8") != business.behavior_specification):
        raise ValueError("inputs have changed since the original run")
    for role in ("generation", "review"):
        paths = []
        for i, digest in enumerate(recipe[role]):
            path = task_path(root, f"resume/{role}-{i}.json")
            if file_digest(path) != digest:
                raise ValueError("fixture changed")
            paths.append(path)
        recipe[role] = tuple(paths)
    return initial, recipe


def _archive(root, paths):
    """Keep interrupted attempts for diagnosis. Never follow directory links."""
    folder = root / "interrupted" / uuid4().hex
    for path in paths:
        if not path.exists():
            continue
        if path.resolve() != path or folder.resolve() != folder or not path.is_relative_to(root):
            raise ValueError("invalid attempt path")
        destination = folder / path.relative_to(root)
        destination.parent.mkdir(parents=True, exist_ok=True)
        path.rename(destination)


def restart_incomplete(context, directory):
    """Only the uncommitted candidate's own reserved paths may be re-created."""
    root = context.run_dir
    number = f"{context.round:02d}"
    workspace = root / "agent_workspace"
    paths = [directory]
    if context.agent_id == "test_generation":
        paths.extend([root / "handoffs" / number, workspace if context.round == 1 else workspace / "rounds" / number])
    elif context.agent_id == "test_execution":
        paths.extend([root / "evaluations" / number, workspace / "rounds" / number / "executions"])
    elif context.agent_id == "test_quality_review":
        paths.append(root / "quality_reviews" / number)
    else:
        paths.append(root / "extensions" / number / f"{context.agent_id}.json")
    _archive(root, paths)


class Journal:
    """Consume the committed event prefix in memory, then switch to live writes."""

    def __init__(self, initial, saved=None):
        self.root = initial.run_dir
        self.store = StateStore(self.root)
        self.saved = saved
        self.seq = 0
        self.prefix = []
        self.written = None
        self.resuming = saved is not None
        if saved is None:
            self._open(initial)
            return
        if (saved.run_id != initial.run_id or saved.config != initial.config or
                saved.workflow_status not in {"running", "paused", "pending"} or saved.run_dir != self.root):
            raise ValueError("not an interrupted task")
        for ref in saved.artifacts:
            verify_artifact(self.root, ref)
        if saved.last_event_seq:
            raw = task_path(self.root, "events.jsonl").read_bytes().splitlines()
            self.prefix = [Event.model_validate_json(line) for line in raw[:saved.last_event_seq]]
            if len(self.prefix) != saved.last_event_seq or any(
                e.run_id != saved.run_id or e.seq != i for i, e in enumerate(self.prefix, 1)
            ):
                raise ValueError("invalid checkpoint event sequence")
            log = task_path(self.root, "messages.jsonl").read_bytes().splitlines()
            if tuple(Message.model_validate_json(line) for line in log[:len(saved.messages)]) != saved.messages:
                raise ValueError("checkpoint messages differ")
        elif saved == initial:
            self._open(initial)
        else:
            raise ValueError("invalid empty checkpoint")

    @property
    def replaying(self):
        return self.written is None

    def _open(self, state):
        if self.resuming:
            # A crash may leave journal entries ahead of the last atomic state.
            for name, records in (("events", self.prefix), ("messages", state.messages)):
                path = self.root / f"{name}.jsonl"
                content = "".join(record.canonical_json() + "\n" for record in records)
                if not path.exists() or path.read_bytes() != content.encode("utf-8"):
                    if path.exists():
                        _archive(self.root, [path])
                    atomic_write(path, content)
            _archive(self.root, [self.root / name for name in ("final", "report.md", "summary.json")])
        self.written = EventWriter(self.root, state.run_id)
        self.messages = MessageWriter(self.root)

    def append(self, event_type, **fields):
        if self.replaying:
            event = self.prefix[self.seq]
            if event.type != event_type or any(getattr(event, key) != value for key, value in fields.items()
                                               if key != "duration_seconds"):
                raise ValueError("checkpoint differs from deterministic route")
        else:
            self.written.append(event_type, **fields)
        self.seq += 1

    def save(self, state):
        if self.replaying:
            if self.seq == len(self.prefix):
                if state != self.saved.updated(workflow_status="running"):
                    raise ValueError("reconstructed state differs from checkpoint")
                self._open(state)
            return
        self.store.save(state)

    def node(self, directory, context, agent, was_started):
        """Recheck saved results even if the process stopped just before commit."""
        if was_started:
            result = directory / "result.json"
            if result.exists() or self.replaying:
                source = task_path(self.root, (directory / "context.json").relative_to(self.root).as_posix())
                if AgentContext.model_validate_json(source.read_bytes()) != context:
                    raise ValueError("recorded node input differs from checkpoint")
                return AgentResult.model_validate_json(task_path(self.root, result.relative_to(self.root).as_posix()).read_bytes())
            restart_incomplete(context, directory)
        directory.mkdir(parents=True, exist_ok=False)
        atomic_write(directory / "context.json", context.canonical_json(indent=2) + "\n")
        result = agent.run(context)
        if not isinstance(result, AgentResult):
            raise ValueError("node must return an AgentResult")
        result = AgentResult.model_validate_json(result.canonical_json())
        atomic_write(directory / "result.json", result.canonical_json(indent=2) + "\n")
        return result
