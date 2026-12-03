"""Informational harness version and local-change state."""

from pathlib import Path
import os

from . import git

VERSION = "0.1.0"


def checkout() -> Path:
    """Return the harness checkout that contains this package."""
    configured = os.environ.get("DSDD_ROOT")
    if configured:
        return Path(configured).expanduser().resolve()
    return Path(__file__).resolve().parents[2]


def local_changes(root: Path | None = None) -> bool:
    """Report unpublished changes in the harness checkout when it is a Git tree."""
    root = (root or checkout()).resolve()
    try:
        if git.root(root) != root:
            return False
        return not git.clean(root)
    except Exception:
        return False


def current(root: Path | None = None) -> dict:
    """Return the executed harness version without claiming an exact identity."""
    return {"version": VERSION, "local_changes": local_changes(root)}
