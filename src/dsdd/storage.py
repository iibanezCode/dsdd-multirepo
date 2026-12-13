"""Versioned configuration and local operation storage."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
import fcntl
import json
import os
import re
import stat
import uuid

import yaml

from .errors import Blocked, Invalid


class _Strict:
    """Mapping rules shared by the pure-Python and libyaml loaders."""

    def construct_mapping(self, node, deep=False):
        self.flatten_mapping(node)
        mapping = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node)
            if not isinstance(key, (str, int)) or key in mapping:
                raise yaml.constructor.ConstructorError(
                    None, None, f"invalid or duplicate key {key!r}", key_node.start_mark
                )
            mapping[key] = self.construct_object(value_node, deep=deep)
        return mapping


def _without_timestamps(loader):
    return {key: [item for item in values if item[0] != "tag:yaml.org,2002:timestamp"]
            for key, values in loader.yaml_implicit_resolvers.items()}


class _PythonLoader(_Strict, yaml.SafeLoader):
    pass


_PythonLoader.yaml_implicit_resolvers = _without_timestamps(yaml.SafeLoader)

if getattr(yaml, "__with_libyaml__", False) and hasattr(yaml, "CSafeLoader"):
    class _NativeLoader(_Strict, yaml.CSafeLoader):
        pass

    _NativeLoader.yaml_implicit_resolvers = _without_timestamps(yaml.CSafeLoader)
    _Loader = _NativeLoader
else:
    _Loader = _PythonLoader


def yaml_data(source: str | bytes, name: str) -> dict:
    try:
        data = yaml.load(source, Loader=_Loader)
    except yaml.YAMLError as error:
        raise Invalid(f"{name}: {error}") from error
    if not isinstance(data, dict):
        raise Invalid(f"{name}: expected a mapping")
    return data


def yaml_bytes(data: dict) -> bytes:
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True).encode()


def digest(data) -> str:
    payload = data if isinstance(data, bytes) else json.dumps(
        data, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()
    return sha256(payload).hexdigest()


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def identifier(value, label: str, pattern=r"[a-zA-Z0-9][a-zA-Z0-9._-]*") -> str:
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise Invalid(f"Invalid {label}: {value!r}")
    return value


def sequence(value, label: str) -> list:
    if not isinstance(value, list):
        raise Invalid(f"{label}: expected a list")
    return value


def string(value, label: str) -> str:
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise Invalid(f"{label}: expected non-empty text")
    return value


def relative_path(value, label: str) -> str:
    value = string(value, label)
    path = PurePosixPath(value)
    if path.is_absolute() or path.as_posix() != value or any(
        part.casefold() == ".git" or part == ".." for part in path.parts
    ) or not path.parts or "\\" in value:
        raise Invalid(f"{label}: expected a checkout-relative file path, got {value!r}")
    return value


def inside(root: Path, name: str) -> Path:
    path = root / relative_path(name, "path")
    if not path.resolve().is_relative_to(root.resolve()):
        raise Invalid(f"{name}: resolves outside {root}")
    return path


def atomic(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(content)
            handle.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


# A `running` record with no lock file at all (the process died before taking
# the lock, or never reached it) is treated as orphaned once it is this old.
ORPHAN_AGE_MINUTES = 60


def lock_path(state: Path, name: str) -> Path:
    return state / "locks" / f"{digest(name)}.lock"


def lock_state(state: Path, name: str) -> str:
    """Probe a lock without creating it: "absent", "free" or "held".

    Unlike :meth:`Store.lock` this never creates the file or its directory, and
    the shared lock is dropped as soon as the descriptor is closed.
    """
    try:
        fd = os.open(lock_path(state, name), os.O_RDONLY)
    except FileNotFoundError:
        return "absent"
    except OSError:
        return "held"
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except OSError:
        return "held"
    else:
        return "free"
    finally:
        os.close(fd)


def orphaned(state: Path, record: dict, *, age_fallback=True, at: datetime | None = None) -> bool:
    """True when a `running` record has no live process behind it.

    A free lock file means its holder died. A missing lock file means "alive",
    except (with `age_fallback`) once the record is older than ORPHAN_AGE_MINUTES.
    """
    if not isinstance(record, dict) or record.get("state") != "running" or not isinstance(record.get("id"), str):
        return False
    found = lock_state(state, f"operation/{record['id']}")
    if found != "absent":
        return found == "free"
    if not age_fallback:
        return False
    try:
        updated = datetime.fromisoformat(str(record["updated"]).replace("Z", "+00:00"))
        if updated.utcoffset() is None:
            return False
    except (KeyError, ValueError):
        return False
    return (at or datetime.now(timezone.utc)) - updated > timedelta(minutes=ORPHAN_AGE_MINUTES)


class Store:
    def __init__(self, path: Path | None = None):
        default = Path.home() / ".local" / "state" / "dsdd"
        self.path = (path or Path(os.environ.get("DSDD_STATE_DIR") or default)).expanduser().resolve()

    def read(self, name: str, default=None):
        path = inside(self.path, name)
        try:
            return json.loads(path.read_bytes())
        except FileNotFoundError:
            return default
        except (ValueError, UnicodeError) as error:
            raise Invalid(f"Invalid local state at {path}: {error}") from error

    def write(self, name: str, data) -> None:
        self.path.mkdir(mode=0o700, parents=True, exist_ok=True)
        atomic(inside(self.path, name), (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode())

    @contextmanager
    def lock(self, name: str, *, wait=True):
        self.path.mkdir(mode=0o700, parents=True, exist_ok=True)
        leases = self.path / "locks"
        leases.mkdir(exist_ok=True)
        with (leases / f"{digest(name)}.lock").open("a") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
            except BlockingIOError as error:
                raise Blocked(f"Already running: {name}") from error
            yield

    def lock_path(self, name: str) -> Path:
        return lock_path(self.path, name)

    def lock_state(self, name: str) -> str:
        return lock_state(self.path, name)

    def orphaned(self, record: dict, *, age_fallback=True, at: datetime | None = None) -> bool:
        return orphaned(self.path, record, age_fallback=age_fallback, at=at)

    def start(self, command: str, args: list[str], cwd: Path, product: Path | None,
              *, task: str | None = None, supersede_key: str | None = None) -> str:
        operation = uuid.uuid4().hex[:16]
        self.write(f"operations/{operation}.json", {
            "id": operation, "command": command, "args": args, "cwd": str(cwd.resolve()),
            "product": str(product.resolve()) if product else None, "task": task,
            "supersede_key": supersede_key, "updated": now(),
            "state": "running", "steps": {}, "answers": {},
        })
        return operation

    def operation(self, operation: str) -> dict:
        operation = identifier(operation, "operation ID", r"[0-9a-f]{16}")
        record = self.read(f"operations/{operation}.json")
        if record is None:
            raise Invalid(f"Unknown operation: {operation}")
        return record

    def save_operation(self, record: dict) -> None:
        record["updated"] = now()
        self.write(f"operations/{record['id']}.json", record)

    def operations(self, product: Path) -> list[dict]:
        out = []
        for path in (self.path / "operations").glob("*.json"):
            record = self.operation(path.stem)
            if record["product"] == str(product) and record["state"] not in {"complete", "superseded"}:
                if self.orphaned(record):
                    record = {**record, "state": "interrupted",
                              "blocker": record.get("blocker") or "Operation process is gone"}
                out.append(record)
        return sorted(out, key=lambda operation: operation["updated"], reverse=True)


@contextmanager
def suite_resource_lock(name: str):
    """Serialize cooperative suite runners for this user on this host.

    This authority is independent of DSDD_STATE_DIR. The directory must not
    be removed while runners are active; flock cannot protect an unlinked file.
    """
    root = Path("/tmp") / f"dsdd-suite-resources-{os.getuid()}"
    try:
        root.mkdir(mode=0o700, exist_ok=True)
        info = root.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise Blocked(f"Unsafe suite resource lock directory: {root}")
        flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(root / f"{digest(name)}.lock", flags, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
                raise Blocked(f"Unsafe suite resource lock file for {name}")
            fcntl.flock(fd, fcntl.LOCK_EX)
            if os.stat(root / f"{digest(name)}.lock", follow_symlinks=False).st_ino != info.st_ino:
                raise Blocked(f"Suite resource lock replaced while waiting: {name}")
            yield fd
        finally:
            os.close(fd)
    except OSError as error:
        raise Blocked(f"Cannot establish suite resource exclusion for {name}: {error}") from error
