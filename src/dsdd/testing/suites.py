"""Declared suite execution against isolated, pinned worktrees."""

from contextlib import ExitStack
from dataclasses import dataclass, asdict
from hashlib import sha256
from pathlib import Path
import json
import os
import shutil
import signal
import subprocess
import time
import uuid

from .. import git
from ..errors import Blocked, Invalid
from ..storage import Store, digest, identifier, inside, now, relative_path, sequence, string, yaml_data
from ..workspace import Product
from .junit import read_junit


@dataclass(frozen=True)
class Suite:
    repo: str
    name: str
    command: tuple[str, ...]
    participants: tuple[str, ...]
    complete: tuple[int, ...]
    junit: tuple[str, ...]
    requires: tuple[str, ...]
    resources: tuple[str, ...]
    environment: tuple[str, ...]
    regression: bool
    instance: dict | None


def _strings(raw, label):
    values = tuple(string(value, label) for value in sequence(raw, label))
    if len(set(values)) != len(values):
        raise Invalid(f"{label}: duplicate values")
    return values


def _command(raw, label):
    values = tuple(string(value, label) for value in sequence(raw, label))
    if not values:
        raise Invalid(f"{label}: expected a command")
    return values


def from_bytes(raw: bytes | None, product: Product, repo: str) -> dict[str, Suite]:
    if raw is None:
        return {}
    data = yaml_data(raw, f"{repo}/dsdd.yaml")
    mapping = data.get("suites")
    if data.get("schema") != 1 or not isinstance(mapping, dict) or not mapping:
        raise Invalid(f"{repo}/dsdd.yaml: expected schema 1 with named suites")
    out = {}
    for name, value in mapping.items():
        name = identifier(name, "suite ID")
        label = f"{repo}/{name}"
        if not isinstance(value, dict):
            raise Invalid(f"{label}: expected a mapping")
        participants = _strings(value.get("participants", []), f"{label} participants")
        for participant in participants:
            product.resolve_repo(participant)
        codes = sequence(value.get("complete", [0]), f"{label} complete codes")
        reports = _strings(value.get("junit"), f"{label} JUnit paths")
        if not reports or not codes or any(type(code) is not int or code not in range(256) for code in codes):
            raise Invalid(f"{label}: declare JUnit files and complete exit codes")
        instance = value.get("instance")
        if instance is not None:
            if not isinstance(instance, dict):
                raise Invalid(f"{label}: instance must be a mapping")
            options = {key: _command(instance.get(key), f"{label} {key}") for key in ("start", "ready", "stop")}
            timeout = instance.get("timeout", 30)
            if type(timeout) is not int or timeout < 1:
                raise Invalid(f"{label}: expected a positive readiness timeout")
            instance = {**options, "timeout": timeout}
        out[name] = Suite(repo, name, _command(value.get("command"), label),
                          tuple(dict.fromkeys((repo, *participants))), tuple(codes),
                          tuple(relative_path(p, label) for p in reports),
                          _strings(value.get("requires", []), f"{label} requirements"),
                          _strings(value.get("exclusive", []), f"{label} resources"),
                          _strings(value.get("environment", []), f"{label} environment"),
                          value.get("regression", True) is True, instance)
    return out


def configured(product: Product, candidates: dict[str, str]) -> dict[tuple[str, str], Suite]:
    out = {}
    for repo, sha in candidates.items():
        location = product.resolve_repo(repo).path
        for name, suite in from_bytes(git.blob(location, sha, "dsdd.yaml"), product, repo).items():
            out[repo, name] = suite
    return out


def signature(suite: Suite, candidates: dict[str, str], contract_revisions: dict) -> tuple[str, dict]:
    absent = set(suite.participants) - candidates.keys()
    if absent:
        raise Blocked(f"{suite.repo}/{suite.name}: missing candidate for {', '.join(sorted(absent))}")
    inputs = {
        "definition": asdict(suite),
        "candidates": {name: candidates[name] for name in suite.participants},
        "contracts": contract_revisions,
        "environment": {key: digest(os.environ.get(key)) for key in suite.environment},
    }
    return digest(inputs), inputs


def _run(command, cwd: Path, env: dict, log, *, timeout=None):
    process = subprocess.Popen(command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT,
                               stdin=subprocess.DEVNULL, start_new_session=True)
    try:
        return process.wait(timeout=timeout)
    except BaseException:
        try:
            os.killpg(process.pid, signal.SIGTERM)
            process.wait(timeout=3)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        raise


def _verify_reports(attempt: dict, folder: Path) -> bool:
    for name, checksum in attempt.get("reports", {}).items():
        target = inside(folder, name)
        if not target.is_file() or sha256(target.read_bytes()).hexdigest() != checksum:
            return False
    return bool(attempt.get("reports"))


def history(store: Store, namespace: str, key: str) -> list[dict]:
    name = f"attempts/{namespace}/{key}/index.json"
    records = store.read(name, [])
    for record in records:
        if record["complete"] and not _verify_reports(record, store.path / record["artifact_dir"]):
            record["complete"] = False
            record["diagnostic"] = "JUnit artifacts are missing or have changed"
    return records


def execute(store: Store, product: Product, namespace: str, suite: Suite,
            candidates: dict[str, str], contracts: dict, *, retry=False) -> dict:
    key, inputs = signature(suite, candidates, contracts)
    base = f"attempts/{namespace}/{key}"
    lease = f"{product.key}/{namespace}/{suite.repo}/{suite.name}"
    with ExitStack() as lease_scope:
        try:
            lease_scope.enter_context(store.lock(lease, wait=False))
        except Blocked as error:
            root = store.path / "attempts" / namespace
            active = next((record for path in root.glob("*/index.json")
                           for record in store.read(path.relative_to(store.path).as_posix(), [])
                           if record["state"] == "running"
                           and record["inputs"]["definition"]["repo"] == suite.repo
                           and record["inputs"]["definition"]["name"] == suite.name), None)
            if active:
                raise Blocked(f"{suite.repo}/{suite.name}: attempt {active['id']} is running") from error
            raise
        attempts = history(store, namespace, key)
        if attempts and attempts[-1]["state"] == "running":
            attempts[-1].update(state="interrupted", finished=now(), diagnostic="Previous runner stopped before recording")
            store.write(f"{base}/index.json", attempts)
        if attempts and not retry:
            return attempts[-1]
        attempt_id = uuid.uuid4().hex[:16]
        artifact_dir = f"{base}/{attempt_id}"
        folder = inside(store.path, artifact_dir)
        folder.mkdir(parents=True)
        record = {"id": attempt_id, "started": now(), "state": "running", "complete": False,
                  "artifact_dir": artifact_dir, "inputs": inputs, "reports": {}, "tests": []}
        attempts.append(record)
        store.write(f"{base}/index.json", attempts)
        try:
            with ExitStack() as stack:
                for resource in sorted(suite.resources):
                    stack.enter_context(store.lock(f"suite resource/{resource}"))
                checkouts = {
                    name: stack.enter_context(git.isolated(product.resolve_repo(name).path, sha,
                                                           store.path / "worktrees"))
                    for name, sha in inputs["candidates"].items()
                }
                env = {**os.environ, "DSDD_CHECKOUTS": json.dumps({k: str(v) for k, v in checkouts.items()}),
                       "DSDD_CANDIDATES": json.dumps(inputs["candidates"]), "DSDD_ATTEMPT_ID": attempt_id}
                cwd = checkouts[suite.repo]
                unavailable = [command for command in suite.requires if shutil.which(command) is None]
                if unavailable:
                    raise Blocked(f"Missing requirements: {', '.join(unavailable)}")
                for name in suite.junit:
                    path = inside(cwd, name)
                    if path.is_file():
                        path.unlink()
                log = stack.enter_context((folder / "suite.log").open("wb"))
                spec = suite.instance
                if spec:
                    def stop():
                        status = _run(spec["stop"], cwd, env, log, timeout=spec["timeout"])
                        if status:
                            raise Blocked(f"Instance cleanup failed ({status})")
                    stack.callback(stop)
                    if _run(spec["start"], cwd, env, log, timeout=spec["timeout"]):
                        raise Blocked("Instance startup failed")
                    deadline = time.monotonic() + spec["timeout"]
                    while _run(spec["ready"], cwd, env, log, timeout=spec["timeout"]):
                        if time.monotonic() >= deadline:
                            raise Blocked("Instance readiness timed out")
                        time.sleep(0.25)
                record["exit_code"] = _run(suite.command, cwd, env, log)
                record["complete"] = record["exit_code"] in suite.complete
                if not record["complete"]:
                    record["diagnostic"] = f"Incomplete suite exit {record['exit_code']}"
                for index, name in enumerate(suite.junit):
                    report_path = inside(cwd, name)
                    report = read_junit(report_path)
                    if report.state != "missing" and report_path.is_file():
                        content = report_path.read_bytes()
                        dest = f"junit-{index}.xml"
                        (folder / dest).write_bytes(content)
                        record["reports"][dest] = sha256(content).hexdigest()
                    if report.state in {"missing", "invalid"}:
                        record["complete"] = False
                        record.setdefault("report_errors", []).append({"path": name, "state": report.state,
                                                                       "message": report.diagnostic})
                    record["tests"].extend(asdict(result) for result in report.tests)
            record["state"] = "finished"
        except KeyboardInterrupt:
            record.update(complete=False, state="interrupted", diagnostic="Suite interrupted")
            raise
        except (OSError, Blocked, Invalid, subprocess.TimeoutExpired) as error:
            record.update(complete=False, state="finished", diagnostic=str(error))
        finally:
            record["finished"] = now()
            store.write(f"{base}/index.json", attempts)
        return record
