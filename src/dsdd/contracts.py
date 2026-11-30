"""Frozen source hashes and validated versioned copies."""

from pathlib import Path

from . import git
from .errors import Blocked, Invalid
from .storage import digest, inside, relative_path, string, yaml_bytes, yaml_data

LOCK = "contracts.lock"


def source(product, contract: dict):
    name = relative_path(contract.get("path"), "contract path")
    path = f"contracts/{name}"
    revision = string(contract.get("revision"), "contract revision")
    content = git.blob(product.root, revision, path)
    if content is None or digest(content) != contract.get("sha256"):
        raise Blocked(f"Contract source differs from its frozen hash: {name}")
    return name, content


def expected_lock(contract):
    return {"revision": contract["revision"], "sha256": contract["sha256"]}


def verify(product, contract: dict, candidates: dict, participants: tuple[str, ...]) -> None:
    name, frozen = source(product, contract)
    for repo in participants:
        if repo == product.docs.name:
            continue
        location = product.resolve_repo(repo).path
        candidate = candidates[repo]
        raw_lock = git.blob(location, candidate, LOCK)
        lock = yaml_data(raw_lock, f"{repo}/{LOCK}") if raw_lock else {}
        entry = lock.get("entries", {}).get(name)
        copy = git.blob(location, candidate, f"contracts/{name}")
        if entry != expected_lock(contract) or copy != frozen:
            raise Blocked(f"{repo}: contract copy or lock differs from the frozen source: {name}")


def synchronize(product, checkout: Path, members: dict):
    if not members:
        return []
    lock_path = inside(checkout, LOCK)
    lock = yaml_data(lock_path.read_bytes(), str(lock_path)) if lock_path.is_file() else {"schema": 1, "entries": {}}
    if lock.get("schema") != 1 or not isinstance(lock.get("entries"), dict):
        raise Invalid(f"{lock_path}: expected a contract lock with schema 1")
    updates = {}
    for contract in members.values():
        name, frozen = source(product, contract)
        path = inside(checkout, f"contracts/{name}")
        previous = lock["entries"].get(name)
        if path in updates and updates[path] != frozen:
            raise Blocked(f"Task requires incompatible contract copies at {name}")
        if path.exists():
            current = path.read_bytes()
            if current != frozen and (not previous or digest(current) != previous.get("sha256")):
                raise Blocked(f"Contract copy has local edits or no matching lock: {path}")
        updates[path] = frozen
        lock["entries"][name] = expected_lock(contract)
    for path, content in updates.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.is_file() or path.read_bytes() != content:
            path.write_bytes(content)
    lock_path.write_bytes(yaml_bytes(lock))
    return [LOCK, *(path.relative_to(checkout).as_posix() for path in updates)]
