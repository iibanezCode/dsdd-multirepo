"""Index of release records read from the docs repo.

``release.yaml`` can reach ~900 KB (matrix and selection), yet readers only
need ``state``, ``proposals``, ``candidates`` and ``published_at``. The
projection is cached per blob SHA (immutable) in the local DSDD state, never in
the product repo. The cache is an optimization only: any failure to read or
write it is silent and falls back to parsing the blob, and records that fail
``shapes.release`` or do not round-trip through JSON are never cached.
"""

import json
import os
import re

from . import git
from . import snapshot_shapes as shapes
from .errors import DSDDError, Invalid
from .storage import Store

ENABLED = True
VERSION = 1
PATH = re.compile(r"release/[^/]+/release\.yaml")
OBJECT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
KEYS = ("state", "candidates", "published_at")


def _enabled() -> bool:
    return ENABLED and os.environ.get("DSDD_RELEASE_INDEX", "1") != "0"


def _listing(product, head):
    """Return ``[(path, blob_sha_or_None)]`` from one ls-tree, or None to fall back."""
    try:
        result = git.run(product.root, "ls-tree", "-r", "-z", head, "--", "release", check=False)
        if getattr(result, "returncode", 0):
            return None
        entries = []
        for item in result.stdout.decode(errors="surrogateescape").split("\0"):
            if not item:
                continue
            meta, separator, path = item.partition("\t")
            fields = meta.split()
            if not separator or len(fields) != 3:
                return None
            if PATH.fullmatch(path):
                regular = fields[0] in ("100644", "100755") and fields[1] == "blob"
                entries.append((path, fields[2] if regular and OBJECT.fullmatch(fields[2]) else None))
        return entries
    except Exception:
        return None


def _project(path, data, *, strict):
    if not isinstance(data, dict):
        raise Invalid(f"{path} must be a mapping")
    valid = True
    try:
        shapes.release(data)
    except Invalid:
        if strict:
            raise
        valid = False
    record = {"path": path}
    for key in KEYS:
        if key in data:
            record[key] = data[key]
    if "proposals" in data:
        selected = data["proposals"]
        if not isinstance(selected, (dict, list)):
            raise Invalid(f"{path}.proposals: expected mapping or list")
        record["proposals"] = list(selected)
    return record, valid


def _cacheable(record) -> bool:
    try:
        return json.loads(json.dumps(record)) == record
    except (TypeError, ValueError):
        return False


def _name(blob):
    return f"release-index/{blob[:2]}/{blob}.json"


def _cached(store, blob, path):
    try:
        entry = store.read(_name(blob))
        record = entry["record"]
        if entry["v"] != VERSION or entry["blob"] != blob or not isinstance(record, dict):
            return None
        if "path" in record or any(key not in {*KEYS, "proposals"} for key in record):
            return None
        if not (isinstance(record.get("proposals", []), list) and isinstance(record.get("candidates", {}), dict)):
            return None
        return {"path": path, **record}
    except Exception:
        return None


def _store_record(store, blob, record):
    try:
        body = {key: value for key, value in record.items() if key != "path"}
        if _cacheable(body):
            store.write(_name(blob), {"v": VERSION, "blob": blob, "record": body})
    except Exception:
        pass


def release_records(product, head, *, read=None, store=None, strict=False) -> list[dict]:
    """One record per ``release/*/release.yaml`` at ``head``.

    Each record has ``path`` plus whichever of ``state``, ``proposals`` (the
    keys), ``candidates`` and ``published_at`` the file defines. With
    ``strict`` a ``shapes.release`` violation raises (as ``snapshot`` needs);
    otherwise such a record is returned as parsed, matching the old readers.
    Errors carry ``release_path``. ``read`` is the caller's ``read_mapping`` so
    its module-level patches keep applying.
    """
    if read is None:
        from .publish import read_mapping as read
    entries = _listing(product, head) if _enabled() else None
    if entries is None:
        entries = [(path, None) for path in git.files(product.root, head, "release") if PATH.fullmatch(path)]
    if store is None and any(blob for _, blob in entries):
        store = Store()
    records = []
    for path, blob in entries:
        try:
            record = _cached(store, blob, path) if blob else None
            if record is None:
                record, valid = _project(path, read(product.root, head, path, {}), strict=strict)
                if blob and valid:
                    _store_record(store, blob, record)
        except (DSDDError, OSError, UnicodeError) as error:
            error.release_path = path
            raise
        records.append(record)
    return records


def delivered(records) -> set[str]:
    selected = set()
    for record in records:
        if record.get("state") == "delivered":
            selected.update(record.get("proposals", ()))
    return selected


def previous_candidates(records) -> dict:
    result = {}
    for record in records:
        if record.get("state") != "delivered":
            continue
        for ref in record.get("proposals", ()):
            for name, sha in record.get("candidates", {}).items():
                result.setdefault((ref, name), []).append(sha)
    return result
