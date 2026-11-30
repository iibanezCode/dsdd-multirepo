"""Stage authorized docs updates against a pinned parent."""

from pathlib import Path

from . import git
from .errors import Invalid
from .storage import Store, inside
from .workspace import Product


def docs_commit(product: Product, store: Store, parent: str, changes: dict[str, bytes | None],
                message: str, allowed: tuple[str, ...]) -> str:
    if not changes:
        return parent
    with store.lock(f"{product.key}/docs-publication"):
        with git.isolated(product.root, parent, store.path / "worktrees") as checkout:
            for name, content in changes.items():
                if not any(name == prefix[:-1] or name.startswith(prefix)
                           if prefix.endswith("/") else name == prefix for prefix in allowed):
                    raise Invalid(f"Path outside the operation write scope: {name}")
                path = inside(checkout, name)
                if content is None:
                    path.unlink(missing_ok=True)
                else:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(content)
            sha = git.commit(checkout, list(changes), message)
            git.publish(product.root, product.docs.branch, parent, sha)
            return sha


def read_mapping(root: Path, sha: str, name: str, default=None):
    from .storage import yaml_data
    content = git.blob(root, sha, name)
    return default if content is None else yaml_data(content, name)
