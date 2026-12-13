"""List, cancel, archive and restore saved operations of one product.

Listing only reads local state. `cancel` and `prune` write: both run under the
product's `ops-registry` lock and under each operation's own lock, so they never
race a live operation. Nothing is deleted: pruned records are moved to
`<state-dir>/operations-archive/<date>-<state>/<id>.json` unchanged, and
`restore` moves them back.
"""

from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
import json
import os

from .errors import Blocked, Invalid
from .storage import Store, digest, identifier, now

ARCHIVE = "operations-archive"
UNFINISHED = {"blocked", "waiting-role", "interrupted"}
_ID = r"[0-9a-f]{16}"


def _records(store: Store, product: Path):
    """Yield (path, record) for this product's operations that are not complete."""
    for path in sorted((store.path / "operations").glob("*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            continue
        if (isinstance(record, dict) and isinstance(record.get("id"), str)
                and record.get("product") == str(product)):
            yield path, record


def _eligibility(store: Store, record: dict, *, force: bool) -> str | None:
    """Return why a record cannot be retired, or None when it can."""
    state = record.get("state")
    if state == "running":
        if store.lock_state(f"operation/{record['id']}") != "free":
            return "running with a live or unverifiable process"
    elif state not in UNFINISHED:
        return f"state {state} is not retired"
    if record.get("pending_role") and not force:
        return "has an outstanding skill request (use --force)"
    return None


def _view(store: Store, record: dict, at: datetime) -> dict:
    orphan = store.orphaned(record, at=at)
    try:
        age = int((at - datetime.fromisoformat(record["updated"].replace("Z", "+00:00"))).total_seconds())
    except (KeyError, ValueError, AttributeError):
        age = None
    reason = record.get("blocker") or (record.get("pending") or {}).get("question")
    return {"id": record["id"], "command": record.get("command"), "state": record.get("state"),
            "kind": "interrupted" if orphan else record.get("state"), "orphaned": orphan,
            "updated": record.get("updated"), "age_s": age, "key": record.get("supersede_key") or record.get("task"),
            "pending_role": bool(record.get("pending_role")),
            "reason": reason.splitlines()[0][:140] if isinstance(reason, str) and reason else None}


def list_operations(store: Store, product: Path) -> dict:
    at = datetime.now(timezone.utc)
    rows = [_view(store, record, at) for _, record in _records(store, product)
            if record.get("state") not in {"complete", "superseded"}]
    rows.sort(key=lambda row: row["updated"] or "", reverse=True)
    return {"operations": rows}


def _registry(store: Store, product: Path):
    return store.lock(f"{digest(str(product))[:24]}/ops-registry")


def cancel(store: Store, product: Path, operation: str, *, force=False) -> dict:
    identifier(operation, "operation ID", _ID)
    with _registry(store, product):
        record = next((record for _, record in _records(store, product) if record["id"] == operation), None)
        if record is None:
            raise Invalid(f"Unknown operation for this product: {operation}")
        why = _eligibility(store, record, force=force)
        if why:
            raise Blocked(f"Operation {operation} was not cancelled: {why}")
        try:
            with store.lock(f"operation/{operation}", wait=False):
                if store.read(f"operations/{operation}.json") != record:
                    raise Blocked(f"Operation {operation} changed while cancelling")
                record.update(state="superseded", superseded_by="manual", superseded_at=now())
                store.write(f"operations/{operation}.json", record)
        except Blocked as error:
            if "Already running" in str(error):
                raise Blocked(f"Operation {operation} is running") from error
            raise
    return {"cancelled": operation}


def _destination(store: Store, record: dict) -> Path:
    folder = store.path / ARCHIVE / f"{datetime.now().date().isoformat()}-{record['state']}"
    target = folder / f"{record['id']}.json"
    return target


def prune(store: Store, product: Path, *, apply=False, force=False) -> dict:
    """Plan (default) or perform the move of dead operations to the archive."""
    candidates, skipped = [], []
    with _registry(store, product) if apply else nullcontext():
        for path, record in list(_records(store, product)):
            if record.get("state") in {"complete", "superseded"}:
                continue
            why = _eligibility(store, record, force=force)
            if why:
                skipped.append({"id": record["id"], "state": record.get("state"), "reason": why})
                continue
            target = _destination(store, record)
            item = {"id": record["id"], "command": record.get("command"), "state": record["state"],
                    "to": str(target)}
            if apply:
                try:
                    with store.lock(f"operation/{record['id']}", wait=False):
                        if json.loads(path.read_text(encoding="utf-8")) != record:
                            raise Blocked("changed while pruning")
                        target.parent.mkdir(parents=True, exist_ok=True)
                        if target.exists():
                            raise Blocked(f"Archive entry already exists: {target}")
                        os.replace(path, target)
                except Blocked as error:
                    skipped.append({"id": record["id"], "state": record.get("state"), "reason": str(error)})
                    continue
            candidates.append(item)
    return {"dry_run": not apply, "archived" if apply else "candidates": candidates, "skipped": skipped,
            **({"hint": "Re-run with --prune --yes to move them to the archive"} if candidates and not apply else {})}


def restore(store: Store, product: Path, operation: str) -> dict:
    identifier(operation, "operation ID", _ID)
    sources = sorted((store.path / ARCHIVE).glob(f"*/{operation}.json"))
    if not sources:
        raise Invalid(f"No archived operation {operation}")
    source = sources[-1]
    try:
        record = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError) as error:
        raise Invalid(f"Unreadable archived operation {source}: {error}") from error
    if not isinstance(record, dict) or record.get("product") != str(product) or record.get("id") != operation:
        raise Invalid(f"Archived operation {operation} belongs to another product")
    target = store.path / "operations" / f"{operation}.json"
    with _registry(store, product):
        if target.exists():
            raise Blocked(f"Operation {operation} already exists in operations/")
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(source, target)
    return {"restored": operation, "from": str(source), "state": record.get("state")}


def run(product, store: Store, *, cancel_id=None, prune_flag=False, restore_id=None, yes=False, force=False) -> dict:
    root = product.root.resolve()
    chosen = [bool(cancel_id), prune_flag, bool(restore_id)]
    if sum(chosen) > 1:
        raise Invalid("Use only one of --cancel, --prune and --restore")
    if (yes and not prune_flag) or (force and not (prune_flag or cancel_id)):
        raise Invalid("--yes applies to --prune; --force applies to --prune and --cancel")
    if cancel_id:
        return cancel(store, root, cancel_id, force=force)
    if prune_flag:
        return prune(store, root, apply=yes, force=force)
    if restore_id:
        return restore(store, root, restore_id)
    return list_operations(store, root)
