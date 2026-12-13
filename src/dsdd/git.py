"""Git objects, checkout discovery, and conditional local publication."""

from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import json
import re
import subprocess

from .errors import Blocked, Invalid
from .storage import atomic, digest, relative_path


def run(path: Path, *args: str, data=None, check=True) -> subprocess.CompletedProcess:
    result = subprocess.run(
        ["git", "-C", str(path), *args], input=data, capture_output=True,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "GIT_LITERAL_PATHSPECS": "1"},
    )
    if check and result.returncode:
        raise Blocked(result.stderr.decode(errors="replace").strip()
                      or f"Git {args[0]} failed in {path}")
    return result


# Process-local memo of reads that name an immutable object by its full SHA.
# Only successful results are stored (never None or errors), the key carries the
# repository, and nothing resolved by branch or ref name is ever cached.
_FULL_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_cache: dict[tuple, object] = {}


# Read-only commands may open a ref snapshot: every repository's refs are read
# once (``for-each-ref``) and branch lookups inside the scope are answered from
# it. It exists only while the context is open and is never shared across
# commands or processes; outside it every ref name goes to git.
_snapshot: dict[str, list[tuple[str, str, str]]] | None = None
_SAFE_REF = re.compile(r"refs/[A-Za-z0-9._/-]+")


@contextmanager
def ref_snapshot():
    global _snapshot
    if _snapshot is not None:
        yield
        return
    _snapshot = {}
    try:
        yield
    finally:
        _snapshot = None


def _snapshot_refs(path: Path) -> dict[str, tuple[str, str]] | None:
    if _snapshot is None:
        return None
    key = str(Path(path).resolve())
    if key not in _snapshot:
        output = text(run(path, "for-each-ref", "--format=%(refname)%00%(objectname)%00%(objecttype)"))
        _snapshot[key] = sorted(tuple(line.split("\0")) for line in output.splitlines() if line)
    return _snapshot[key]


def clear_cache() -> None:
    _cache.clear()
    if _snapshot is not None:
        _snapshot.clear()


def _key(path: Path, *parts) -> tuple:
    return (str(Path(path).resolve()), *parts)


def text(result: subprocess.CompletedProcess) -> str:
    return result.stdout.decode(errors="surrogateescape").rstrip("\n")


def root(path: Path) -> Path:
    result = run(path, "rev-parse", "--show-toplevel", check=False)
    if result.returncode:
        raise Invalid(f"Not a Git checkout: {path}")
    return Path(text(result)).resolve()


def common(path: Path) -> Path:
    return Path(text(run(path, "rev-parse", "--path-format=absolute", "--git-common-dir"))).resolve()


def branch_ref(path: Path, name: str) -> str:
    ref = name if name.startswith("refs/heads/") else f"refs/heads/{name}"
    if run(path, "check-ref-format", ref, check=False).returncode:
        raise Invalid(f"Invalid local branch: {name}")
    return ref


def head_ref(path: Path) -> str | None:
    result = run(path, "symbolic-ref", "--quiet", "HEAD", check=False)
    return text(result) if result.returncode == 0 else None


def resolve(path: Path, ref: str, *, required=True) -> str | None:
    key = _key(path, "resolve", ref) if _FULL_SHA.fullmatch(ref) else None
    if key in _cache:
        return _cache[key]
    if key is None and _SAFE_REF.fullmatch(ref) and ".." not in ref and not ref.endswith((".lock", "/", ".")):
        listed = _snapshot_refs(path)
        if listed is not None:
            known = {name: (sha, kind) for name, sha, kind in listed}
            # git's lookup order for a name written as refs/...
            for candidate in (ref, f"refs/{ref}", f"refs/tags/{ref}", f"refs/heads/{ref}",
                              f"refs/remotes/{ref}", f"refs/remotes/{ref}/HEAD"):
                if candidate in known:
                    if known[candidate][1] == "commit":
                        return known[candidate][0]
                    break
            else:
                if required:
                    raise Blocked(f"Missing commit {ref} in {path}")
                return None
    result = run(path, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}", check=False)
    if result.returncode == 0:
        found = text(result)
        if key is not None:
            _cache[key] = found
        return found
    if required:
        raise Blocked(f"Missing commit {ref} in {path}")
    return None


def last_commit(path: Path, ref: str, name: str) -> str:
    """Newest commit reachable from ``ref`` that touches ``name``.

    ``git log`` only prints commits it has read, so a full SHA it returns is a
    known commit and need not be resolved again.
    """
    found = text(run(path, "log", "-1", "--format=%H", ref, "--", name))
    if _FULL_SHA.fullmatch(found):
        _cache[_key(path, "resolve", found)] = found
    return found


def _listing(path: Path, sha: str, folder: str) -> dict[str, tuple[bytes, bytes, str]]:
    """Direct children of a folder at a full SHA: name -> (mode, type, oid).

    One ``ls-tree`` per (repository, commit, folder). The commit exists (the
    caller resolved it) and its objects are immutable, so absent names are
    answered from the same listing.
    """
    key = _key(path, "listing", sha, folder)
    found = _cache.get(key)
    if found is None:
        found = dict(_record(run(path, "ls-tree", "-z", sha, "--", *([folder + "/"] if folder else [])).stdout))
        _cache[key] = found
    return found


def _full_sha(path: Path, sha: str) -> None:
    if not _FULL_SHA.fullmatch(sha):
        raise Invalid(f"Git reads require a full commit SHA: {sha}")
    resolve(path, sha)


def _entry(path: Path, sha: str, name: str) -> str | None:
    relative_path(name, "Git path")
    _full_sha(path, sha)
    entry = _listing(path, sha, name.rpartition("/")[0]).get(name)
    if entry is None:
        return None
    if entry[0] not in (b"100644", b"100755") or entry[1] != b"blob":
        raise Invalid(f"{name} at {sha} is not a regular file")
    return entry[2]


def blob(path: Path, sha: str, name: str) -> bytes | None:
    oid = _entry(path, sha, name)
    if oid is None:
        return None
    content_key = _key(path, "blob", oid)
    if content_key not in _cache:
        _cache[content_key] = run(path, "cat-file", "blob", oid).stdout
    return _cache[content_key]


def children(path: Path, sha: str, folder: str) -> list[str]:
    """Paths directly inside a folder that are not trees, from one listing."""
    relative_path(folder, "Git path")
    _full_sha(path, sha)
    return [name for name, (_, kind, _) in _listing(path, sha, folder).items() if kind != b"tree"]


def blobs(path: Path, sha: str, names: list[str]) -> dict[str, bytes | None]:
    """Like ``blob`` for several names, reading the uncached objects in one process."""
    oids = {name: _entry(path, sha, name) for name in names}
    missing = sorted({oid for oid in oids.values()
                      if oid is not None and _key(path, "blob", oid) not in _cache})
    if missing:
        output = run(path, "cat-file", "--batch", data="".join(f"{oid}\n" for oid in missing).encode()).stdout
        position = 0
        for oid in missing:
            end = output.index(b"\n", position)
            header = output[position:end].split()
            if len(header) != 3 or header[0].decode() != oid or header[1] != b"blob":
                raise Blocked(f"Cannot read object {oid} in {path}")
            size = int(header[2])
            _cache[_key(path, "blob", oid)] = output[end + 1:end + 1 + size]
            position = end + 1 + size + 1
    return {name: None if oid is None else _cache[_key(path, "blob", oid)] for name, oid in oids.items()}


def _record(output: bytes):
    for record in filter(None, output.split(b"\0")):
        metadata, _, name = record.partition(b"\t")
        mode, kind, oid = metadata.split()
        yield name.decode(errors="surrogateescape"), (mode, kind, oid.decode())


def files(path: Path, sha: str, *folders: str) -> list[str]:
    key = _key(path, "files", sha, folders) if _FULL_SHA.fullmatch(sha) else None
    if key in _cache:
        return list(_cache[key])
    entries = list(_record(run(path, "ls-tree", "-r", "-t", "-z", sha, "--", *folders).stdout))
    names = [name for name, (_, kind, _) in entries if kind != b"tree"]
    if key is not None:
        _cache[key] = tuple(names)
        if folders:
            # The recursive walk lists every directory below each folder completely,
            # so the direct-children listings of those directories come for free.
            children: dict[str, dict] = {}
            for name, entry in entries:
                parent = name.rpartition("/")[0]
                children.setdefault(parent, {})[name] = entry
                if entry[1] == b"tree":
                    children.setdefault(name, {})
            for folder in folders:
                for directory, found in children.items():
                    if (directory == folder or directory.startswith(folder + "/")) and found:
                        _cache.setdefault(_key(path, "listing", sha, directory), found)
    return names


def refs(path: Path, prefix: str) -> dict[str, str]:
    listed = _snapshot_refs(path) if _SAFE_REF.fullmatch(prefix) and prefix.endswith("/") else None
    if listed is not None:
        return {name: sha for name, sha, _ in listed if name.startswith(prefix)}
    output = text(run(path, "for-each-ref", "--format=%(refname) %(objectname)", prefix))
    return dict(line.split(" ", 1) for line in output.splitlines() if line)


def ancestor(path: Path, older: str, newer: str) -> bool:
    result = run(path, "merge-base", "--is-ancestor", older, newer, check=False)
    if result.returncode not in (0, 1):
        raise Blocked(result.stderr.decode(errors="replace").strip())
    return result.returncode == 0


def changed(path: Path, old: str, new: str) -> set[str]:
    report = text(run(path, "diff", "--name-only", "--no-renames", "-z", old, new, "--"))
    return set(filter(None, report.split("\0")))


def dependency_changed(path: Path, base: str, tested: str) -> set[str]:
    """Files a task changed, measured from where `tested` really branched off `base`.

    The recorded base can be a later commit of the integration branch than the one `tested` was built
    on (the branch moved while the task ran), so a plain diff would charge the task with files it never
    touched. When `base` is an ancestor of `tested` this is exactly `changed(base, tested)`.
    """
    result = run(path, "merge-base", base, tested, check=False)
    origin = text(result) if result.returncode == 0 and result.stdout.strip() else base
    return changed(path, origin, tested)


def clean(path: Path) -> bool:
    return not run(path, "status", "--porcelain=v1", "--untracked-files=all", "-z").stdout


@dataclass(frozen=True)
class Worktree:
    path: Path
    branch: str | None


def worktrees(path: Path) -> list[Worktree]:
    records = text(run(path, "worktree", "list", "--porcelain", "-z")).split("\0\0")
    result = []
    for record in filter(None, records):
        pairs = dict(item.split(" ", 1) for item in record.split("\0") if " " in item)
        result.append(Worktree(Path(pairs["worktree"]), pairs.get("branch")))
    return result


@contextmanager
def isolated(path: Path, sha: str, folder: Path, *, prefix="checkout-"):
    folder.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=prefix, dir=folder) as temp:
        checkout = Path(temp) / "tree"
        run(path, "worktree", "add", "--detach", str(checkout), sha)
        try:
            yield checkout
        finally:
            run(path, "worktree", "remove", "--force", str(checkout))


def commit(path: Path, names: list[str], message: str) -> str:
    if not names:
        raise Invalid("No paths to commit")
    for name in names:
        relative_path(name, "commit path")
    run(path, "add", "-A", "--", *names)
    if run(path, "diff", "--cached", "--quiet", "--", *names, check=False).returncode == 0:
        return resolve(path, "HEAD")
    run(path, "commit", "--only", "-m", message, "--", *names)
    return resolve(path, "HEAD")


def merge_candidate(path: Path, destination: str, source: str, message: str) -> str:
    if ancestor(path, source, destination):
        return destination
    result = run(path, "merge-tree", "--write-tree", destination, source, check=False)
    if result.returncode:
        raise Blocked(f"Merge cannot be prepared:\n{text(result)}\n{result.stderr.decode(errors='replace')}")
    tree = text(result).splitlines()[0]
    return text(run(path, "commit-tree", tree, "-p", destination, "-p", source, "-m", message))


@contextmanager
def hold_ref(path: Path, ref: str, expected: str):
    """Keep a verified reference locked while another repository is updated."""
    with subprocess.Popen(["git", "-C", str(path), "update-ref", "--stdin"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True) as process:
        def reply(line):
            process.stdin.write(line + "\n")
            process.stdin.flush()
            if process.stdout.readline().strip() != line + ": ok":
                raise Blocked(process.stderr.read().strip() or f"Git reference transaction failed: {line}")
        try:
            reply("start")
            process.stdin.write(f"verify {ref} {expected}\n")
            reply("prepare")
            yield
            reply("commit")
        finally:
            process.stdin.close()


def publish(path: Path, branch: str, expected: str, new: str, verify: dict[str, str] | None = None):
    """Update an integration ref and keep its active checkout in sync."""
    marker = common(path) / "dsdd-publication" / (digest(branch) + ".json")
    if marker.is_file():
        try:
            previous = json.loads(marker.read_text())
        except (ValueError, OSError) as error:
            raise Blocked(f"Unreadable pending publication at {marker}: {error}") from error
        if resolve(path, branch, required=False) == previous.get("new"):
            marker.unlink()
        else:
            raise Blocked(f"Interrupted publication requires inspection at {marker}; "
                          f"branch={previous.get('branch')} old={previous.get('old')} new={previous.get('new')}")
    active = next((tree.path for tree in worktrees(path) if tree.branch == branch), None)
    command = ["git", "-C", str(path), "update-ref", "--stdin"]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True) as process:
        def reply(line: str):
            process.stdin.write(line + "\n")
            process.stdin.flush()
            if process.stdout.readline().strip() != line + ": ok":
                raise Blocked(process.stderr.read().strip() or f"Git reference transaction failed: {line}")

        reply("start")
        for ref, sha in (verify or {}).items():
            process.stdin.write(f"verify {ref} {sha}\n")
        process.stdin.write(f"update {branch} {new} {expected}\n")
        reply("prepare")
        updated = False
        atomic(marker, json.dumps({"branch": branch, "old": expected, "new": new,
                                   "checkout": str(active) if active else None}).encode())
        try:
            current = next((tree.path for tree in worktrees(path) if tree.branch == branch), None)
            if current != active or (current and head_ref(current) != branch):
                raise Blocked(f"Integration checkout changed while preparing publication: {active}")
            if active and new != expected:
                # The two-tree update preserves local changes when they do not
                # overlap the new tree and rejects an unsafe update before publication.
                run(active, "read-tree", "-m", "-u", expected, new)
                updated = True
            reply("commit")
            marker.unlink(missing_ok=True)
        except BaseException:
            if updated:
                run(active, "read-tree", "-m", "-u", new, expected)
            marker.unlink(missing_ok=True)
            raise
        finally:
            process.stdin.close()
