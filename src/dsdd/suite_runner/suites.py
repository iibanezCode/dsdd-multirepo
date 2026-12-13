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
import uuid

from .. import git
from ..errors import Blocked, Invalid
from ..points import JUnit_name
from ..storage import Store, digest, identifier, inside, now, relative_path, sequence, string, suite_resource_lock, yaml_data
from ..workspace import Product
from .junit import read_junit


@dataclass(frozen=True)
class Suite:
    repo: str
    name: str
    command: tuple[str, ...]
    complete: tuple[int, ...]
    junit: tuple[str, ...]
    requires: tuple[str, ...]
    resources: tuple[str, ...]
    environment: tuple[str, ...]
    regression: bool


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


def from_mapping(mapping, repo: str) -> dict[str, Suite]:
    if not isinstance(mapping, dict):
        raise Invalid(f"{repo}/suites: expected a mapping")
    out = {}
    for name, value in mapping.items():
        name = identifier(name, "suite ID")
        label = f"{repo}/{name}"
        if not isinstance(value, dict):
            raise Invalid(f"{label}: expected a mapping")
        unknown = set(value) - {"command", "complete", "junit", "requires", "exclusive", "environment", "regression"}
        if unknown:
            raise Invalid(f"{label}: unsupported suite fields: {', '.join(sorted(map(str, unknown)))}")
        codes = sequence(value.get("complete", [0]), f"{label} complete codes")
        reports = _strings(value.get("junit"), f"{label} JUnit paths")
        if "regression" in value and type(value["regression"]) is not bool:
            raise Invalid(f"{label} regression: expected a boolean")
        if not reports or not codes or any(type(code) is not int or code not in range(256) for code in codes):
            raise Invalid(f"{label}: declare JUnit files and complete exit codes")
        out[name] = Suite(repo, name, _command(value.get("command"), label), tuple(codes),
                          tuple(relative_path(p, label) for p in reports),
                          _strings(value.get("requires", []), f"{label} requirements"),
                          _strings(value.get("exclusive", []), f"{label} resources"),
                          _strings(value.get("environment", []), f"{label} environment"),
                          value.get("regression", True) is True)
    return out


def configured(product: Product, specs_sha: str) -> dict[tuple[str, str], Suite]:
    out = {}
    raw = git.blob(product.root, specs_sha, "product.yaml")
    if raw is None:
        raise Blocked(f"Missing product.yaml at specs commit {specs_sha}")
    data = yaml_data(raw, "product.yaml")
    for entry in sequence(data.get("repos"), "repositories"):
        repo = identifier(entry.get("name"), "repository ID")
        if repo == data.get("docs") and entry.get("suites"):
            raise Invalid(f"{repo}: specs repository cannot declare product suites")
        for name, suite in from_mapping(entry.get("suites", {}), repo).items():
            out[repo, name] = suite
    return out


def signature(suite: Suite, candidates: dict[str, str], contract_revisions: dict) -> tuple[str, dict]:
    if suite.repo not in candidates:
        raise Blocked(f"{suite.repo}/{suite.name}: missing candidate for {suite.repo}")
    inputs = {
        "definition": asdict(suite),
        "candidates": {suite.repo: candidates[suite.repo]},
        "contracts": contract_revisions,
        "environment": {key: digest(os.environ.get(key)) for key in suite.environment},
    }
    return digest(inputs), inputs


DEFAULT_SUITE_TIMEOUT = 1800.0
TIMEOUT_ENV = "DSDD_SUITE_TIMEOUT"


def suite_timeout(environ=None) -> float | None:
    """Wall-clock limit of one suite attempt, in seconds; `None` disables it.

    It is an execution policy of the host, not part of the suite definition: it
    never enters `asdict(suite)` or the attempt signature.
    """
    raw = (os.environ if environ is None else environ).get(TIMEOUT_ENV)
    if raw is None or not raw.strip():
        return DEFAULT_SUITE_TIMEOUT
    try:
        value = float(raw)
    except ValueError:
        value = float("nan")
    if not value >= 0 or value == float("inf"):
        raise Invalid(f"{TIMEOUT_ENV}: expected a number of seconds (0 disables the limit), got {raw!r}")
    return value or None


def _terminate(process) -> None:
    """Stop the whole process group: SIGTERM, a grace period, then SIGKILL."""
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=3)
    except (ProcessLookupError, subprocess.TimeoutExpired):
        pass
    try:  # descendants may outlive (or ignore SIGTERM after) the group leader
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()


def _run(command, cwd: Path, env: dict, log, resource_fds=(), timeout=None) -> tuple[int, bool]:
    """Run a command in its own session; return (exit code, timed out)."""
    process = subprocess.Popen(command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT,
                               stdin=subprocess.DEVNULL, start_new_session=True, pass_fds=tuple(resource_fds))
    try:
        return process.wait(timeout=timeout), False
    except subprocess.TimeoutExpired:
        _terminate(process)
        log.write(f"\n[dsdd] Suite timed out after {timeout:g} s; its process group was terminated\n".encode())
        log.flush()
        return process.returncode, True
    except BaseException:
        _terminate(process)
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
        _diagnose_duplicates(record)
        if record["complete"]:
            folder = store.path / record["artifact_dir"]
            if not _verify_reports(record, folder):
                record["complete"] = False
                record["diagnostic"] = "JUnit artifacts are missing or have changed"
                continue
            log = folder / "suite.log"
            if not record.get("log") or not log.is_file() or sha256(log.read_bytes()).hexdigest() != record["log"]:
                record["complete"] = False
                record["diagnostic"] = "Suite log is missing or has changed"
                continue
            expected = []
            names = list(record["reports"])
            required_reports = record.get("inputs", {}).get("definition", {}).get("junit", [])
            required = [f"junit-{index}.xml" for index in range(len(required_reports))]
            if set(names) != set(required):
                record["complete"] = False
                record["diagnostic"] = "JUnit artifact set is incomplete"
                continue
            for name in required:
                report = read_junit(folder / name)
                if report.state in {"missing", "invalid"}:
                    record["complete"] = False
                    record["diagnostic"] = "JUnit artifact is invalid"
                    break
                expected.extend(asdict(test) for test in report.tests)
            if record["complete"] and expected != record.get("tests"):
                record["complete"] = False
                record["diagnostic"] = "JUnit results differ from the preserved reports"
    return records


def _diagnose_duplicates(record: dict) -> None:
    seen = set()
    duplicates = set()
    for test in record.get("tests", []):
        identity = (test["classname"], JUnit_name(test["name"]))
        if identity in seen:
            duplicates.add(identity)
        seen.add(identity)
    record["duplicate_tests"] = [list(identity) for identity in sorted(duplicates)]


def execute(store: Store, product: Product, namespace: str, suite: Suite,
            candidates: dict[str, str], contracts: dict, *, retry=False, specs_sha=None) -> dict:
    key, inputs = signature(suite, candidates, contracts)
    timeout = suite_timeout()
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
        previous = attempts[-1] if attempts else None
        attempt_id = uuid.uuid4().hex[:16]
        artifact_dir = f"{base}/{attempt_id}"
        folder = inside(store.path, artifact_dir)
        folder.mkdir(parents=True)
        record = {"id": attempt_id, "started": now(), "state": "running", "complete": False,
                  "artifact_dir": artifact_dir, "inputs": inputs, "reports": {}, "tests": [],
                  "specs_sha": specs_sha}
        warning = None
        if previous:
            record["retry_of"] = previous["id"]
            if previous["complete"]:
                warning = (f"Retry of attempt {previous['id']} that was already complete; "
                           "the same signature is being run again")
                record["warnings"] = [warning]
        attempts.append(record)
        store.write(f"{base}/index.json", attempts)
        try:
            with ExitStack() as stack:
                resource_fds = [stack.enter_context(suite_resource_lock(resource))
                                for resource in sorted(suite.resources)]
                repo = product.resolve_repo(suite.repo)
                cwd = stack.enter_context(git.isolated(repo.path, candidates[repo.name], store.path / "worktrees"))
                env = {**os.environ, "DSDD_CHECKOUTS": json.dumps({repo.name: str(cwd)}),
                       "DSDD_CANDIDATES": json.dumps(inputs["candidates"]), "DSDD_ATTEMPT_ID": attempt_id}
                unavailable = [command for command in suite.requires if shutil.which(command) is None]
                if unavailable:
                    raise Blocked(f"Missing requirements: {', '.join(unavailable)}")
                for name in suite.junit:
                    path = inside(cwd, name)
                    if path.is_file():
                        path.unlink()
                log = stack.enter_context((folder / "suite.log").open("wb"))
                if warning:
                    log.write(f"[dsdd] warning: {warning}\n".encode())
                    log.flush()
                record["exit_code"], timed_out = _run(suite.command, cwd, env, log, resource_fds, timeout)
                record["complete"] = record["exit_code"] in suite.complete and not timed_out
                if timed_out:
                    record.update(timed_out=True, timeout_s=timeout,
                                  diagnostic=f"Suite timed out after {timeout:g} s and was terminated "
                                             f"(exit {record['exit_code']})")
                elif not record["complete"]:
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
        except (OSError, Blocked, Invalid) as error:
            record.update(complete=False, state="finished", diagnostic=str(error))
        finally:
            _diagnose_duplicates(record)
            log_path = folder / "suite.log"
            if log_path.is_file():
                record["log"] = sha256(log_path.read_bytes()).hexdigest()
            record["finished"] = now()
            store.write(f"{base}/index.json", attempts)
        return record
