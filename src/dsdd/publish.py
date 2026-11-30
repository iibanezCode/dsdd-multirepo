"""Stage authorized docs updates against a pinned parent."""

from pathlib import Path

from . import git
from .errors import Invalid
from .storage import Store, inside
from .workspace import Product


def _stage(product: Product, store: Store, parent: str, changes: dict[str, bytes | None],
           message: str, allowed: tuple[str, ...]) -> str:
    with git.isolated(product.root, parent, store.path / "worktrees") as checkout:
        for name, content in changes.items():
            if not any(name.startswith(prefix) if prefix.endswith("/") else name == prefix for prefix in allowed):
                raise Invalid(f"Path outside the operation write scope: {name}")
            path = inside(checkout, name)
            if content is None:
                path.unlink(missing_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
        return git.commit(checkout, list(changes), message)


def docs_commit(product: Product, store: Store, parent: str, changes: dict[str, bytes | None],
                message: str, allowed: tuple[str, ...]) -> str:
    if not changes:
        return parent
    with store.lock(f"{product.key}/docs-publication"):
        sha = _stage(product, store, parent, changes, message, allowed)
        git.publish(product.root, product.docs.branch, parent, sha)
        return sha


def evidence_commit(product: Product, store: Store, release: str, parent: str,
                    changes: dict[str, bytes | None]) -> str:
    folder = f"release/{release}/"
    ref = f"refs/dsdd/evidence/{release}"
    with store.lock(f"{product.key}/evidence/{release}"):
        expected = git.resolve(product.root, ref, required=False)
        sha = _stage(product, store, expected or parent, changes, f"docs: update {release} evidence", (folder,))
        if sha != expected:
            git.run(product.root, "update-ref", ref, sha, expected or "0" * len(parent))
        return sha


def read_mapping(root: Path, sha: str, name: str, default=None):
    from .storage import yaml_data
    content = git.blob(root, sha, name)
    return default if content is None else yaml_data(content, name)
