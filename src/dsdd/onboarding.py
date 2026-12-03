"""Local setup with explicit configuration and identity confirmation."""

from pathlib import Path
import os

from . import git, version, workspace
from .errors import Blocked, Invalid
from .storage import Store, digest, inside, string, yaml_data, yaml_bytes
from .suite_runner import suites


def _stamp(data: dict) -> dict:
    """Record the harness used for setup or an explicit manifest update."""
    return {**data, "harness": version.current()}


def audit(location: Path) -> dict:
    root = git.root(location)
    candidates = [root]
    candidates.extend(path for path in sorted(root.parent.iterdir()) if path != root and (path / ".git").exists())
    repos = []
    for path in candidates:
        branch = git.head_ref(path)
        repo = {"name": path.name, "path": os.path.relpath(path, root),
                "integration": branch.removeprefix("refs/heads/") if branch else None,
                "stack": _stack(path), "platform": None, "instructions": (path / "AGENTS.md").is_file(),
                "relevant_files": [str(file.relative_to(path)) for pattern in
                                   ("AGENTS.md", "CLAUDE.md", "dsdd.yaml", "package.json", "pyproject.toml",
                                    "requirements*.txt", "go.mod", "Cargo.toml", "pom.xml", "Makefile",
                                    ".github/workflows/*")
                                   for file in sorted(path.glob(pattern)) if file.is_file()]}
        if (path / "dsdd.yaml").is_file():
            repo["warning"] = f"{path / 'dsdd.yaml'} requires review before adopting centralized configuration"
        repos.append(repo)
    identity = git.text(git.run(root, "config", "--get", "user.name", check=False))
    return {"product_location": str(root), "suggested_identity": identity or None, "repositories": repos}


def _stack(path: Path) -> str:
    if (path / "package.json").is_file():
        return "nextjs" if '"next"' in (path / "package.json").read_text() else "node"
    if (path / "requirements.txt").is_file() and "fastapi" in (path / "requirements.txt").read_text().lower():
        return "fastapi"
    if (path / "pyproject.toml").is_file() or any(path.glob("requirements*.txt")):
        return "python"
    if (path / "go.mod").is_file():
        return "go"
    if (path / "Cargo.toml").is_file():
        return "rust"
    if (path / "pom.xml").is_file():
        return "java"
    if (path / "compose.yaml").is_file():
        return "compose"
    return "unspecified"


def setup(location: Path, manifest_file: Path, store: Store, confirmed: bool, *, run_suites=False,
          update=False, expected=None, update_token=None, operation_id=None) -> dict:
    if not confirmed:
        raise Blocked("Confirm the manifest, local integration branches, and decision identity")
    root = git.root(location)
    data = _stamp(yaml_data(manifest_file.read_bytes(), str(manifest_file)))
    product = workspace.load(root, data)
    workspace.require_external_state(product, store)
    if update:
        return _update_manifest(product, data, store, expected, update_token, operation_id)
    for repo in product.repos.values():
        head = git.resolve(repo.path, "HEAD", required=False)
        branch = git.resolve(repo.path, repo.branch, required=False)
        if head and not branch:
            raise Blocked(f"{repo.name}: integration branch does not exist: {repo.branch}")
        if not head and git.head_ref(repo.path) != repo.branch:
            raise Blocked(f"{repo.name}: select its initial branch {repo.branch} before setup")
        if not head and not git.clean(repo.path):
            raise Blocked(f"{repo.name}: preserve local changes before creating its initial base")
    manifest = root / "product.yaml"
    content = yaml_bytes(data)
    existing = manifest.read_bytes() if manifest.exists() else None
    if existing is not None and yaml_data(existing, str(manifest)) != data:
        raise Blocked("A different product manifest already exists here")
    if existing is not None:
        head = git.resolve(root, "HEAD", required=False)
        if head and git.blob(root, head, "product.yaml") != existing:
            raise Blocked("Preserve or commit the existing product manifest before setup")
    with store.lock(f"{root}/setup"):
        if (manifest.read_bytes() if manifest.exists() else None) != existing:
            raise Blocked("The product manifest changed during setup")
        for repo in product.repos.values():
            head = git.resolve(repo.path, "HEAD", required=False)
            if head and git.resolve(repo.path, repo.branch, required=False) is None:
                raise Blocked(f"{repo.name}: integration branch changed during setup")
            if not head and (git.head_ref(repo.path) != repo.branch or not git.clean(repo.path)):
                raise Blocked(f"{repo.name}: initial checkout changed during setup")
        for repo in product.repos.values():
            if repo.name == product.docs.name or git.resolve(repo.path, "HEAD", required=False):
                continue
            tree = git.text(git.run(repo.path, "mktree", data=b""))
            sha = git.text(git.run(repo.path, "commit-tree", tree, "-m", "chore: establish integration base"))
            git.run(repo.path, "update-ref", repo.branch, sha, "0" * len(sha))
        parent = git.resolve(root, product.docs.branch, required=False)
        if parent is None:
            if not git.clean(root):
                raise Blocked("Initial specs checkout contains local changes; preserve them before setup")
            try:
                with manifest.open("xb") as handle:
                    handle.write(content)
            except FileExistsError as error:
                raise Blocked("The product manifest appeared during setup; inspect it before continuing") from error
            git.run(root, "add", "--", "product.yaml")
            git.run(root, "commit", "--only", "-m", "chore: configure DSDD", "--", "product.yaml")
        elif git.blob(root, parent, "product.yaml") != content:
            from .publish import docs_commit
            docs_commit(product, store, parent, {"product.yaml": content},
                        "chore: configure DSDD", ("product.yaml",))
        workspace.remember(store, product)
    specs_sha = product.docs.head()
    results = []
    if run_suites:
        candidates = product.heads()
        for suite in suites.configured(product, specs_sha).values():
            attempt = suites.execute(store, product, f"{product.key}-setup", suite, candidates, {}, specs_sha=specs_sha)
            results.append({"repo": suite.repo, "suite": suite.name, "ready": attempt["complete"],
                            "tests": attempt["tests"], "attempt": attempt["id"]})
    return {"product": product.name, "registered": str(root), "warnings": [], "suites": results}


def preview_update(location, manifest_file, store=None):
    root = git.root(location)
    data = yaml_data(manifest_file.read_bytes(), str(manifest_file))
    product = workspace.load(root, data)
    registered = store.read("product-branches.json", {}).get(str(root)) if store else None
    parent = git.resolve(root, registered) if registered else product.docs.head()
    raw = git.blob(root, parent, "product.yaml")
    if raw is None:
        raise Blocked("Register the product before updating its manifest")
    before = yaml_data(raw, "product.yaml")
    after = _stamp(data)
    return {"state": "preview", "specs_sha": parent, "before": before, "after": after,
            "update_token": digest([parent, after])}


def _update_manifest(product, data, store, expected, update_token, operation_id):
    from . import proposals
    from .publish import _stage
    data = _stamp(data)
    registered_branch = store.read("product-branches.json", {}).get(str(product.root))
    parent = git.resolve(product.root, registered_branch) if registered_branch else product.docs.head()
    if product.docs.head() != parent:
        raise Blocked("The selected specs branch must match the confirmed manifest commit")
    if expected != parent:
        raise Blocked(f"Confirm the manifest update against current specs SHA {parent}")
    if update_token != digest([parent, data]):
        raise Blocked("Confirm the exact manifest update shown in the preview")
    raw = git.blob(product.root, parent, "product.yaml")
    if raw is None:
        raise Blocked("Register the product before updating its manifest")
    current = yaml_data(raw, "product.yaml")
    if {k: v for k, v in current.items() if k not in {"actor", "repos", "harness"}} != {
        k: v for k, v in data.items() if k not in {"actor", "repos", "harness"}
    }:
        raise Invalid("Manifest update cannot change product identity or specs repository")
    old = {entry["name"]: entry for entry in current["repos"]}
    new = {entry["name"]: entry for entry in data["repos"]}
    if old.keys() - new.keys():
        raise Invalid("Manifest update cannot remove or rename repositories")
    structural = bool(new.keys() - old.keys())
    added = bool(new.keys() - old.keys())
    affected_repos = set(new.keys() - old.keys())
    relocated = False
    for name in old:
        before, after = old[name], new[name]
        if {k: v for k, v in before.items() if k not in {"path", "integration"}} != {
            k: v for k, v in after.items() if k not in {"path", "integration"}
        }:
            raise Invalid(f"{name}: change suite and platform fields through an ordinary manifest commit")
        if before["integration"] != after["integration"]:
            structural = True
            affected_repos.add(name)
        if before["path"] != after["path"]:
            relocated = True
            affected_repos.add(name)
            if name == product.docs.name:
                raise Invalid("Manifest update cannot relocate the specs repository")
            previous = (product.root / before["path"]).resolve()
            if not previous.is_dir() or git.common(previous) != git.common(product.repos[name].path):
                raise Blocked(f"{name}: cannot verify that the relocated checkout is the same repository")
    for repo in product.repos.values():
        if git.resolve(repo.path, repo.branch, required=False) is None:
            raise Blocked(f"{repo.name}: integration branch does not exist: {repo.branch}")
    if current == data:
        return {"product": product.name, "state": "unchanged", "commit": parent}
    with store.lock(f"{product.key}/ops-registry"), store.lock(f"{product.key}/docs-publication"):
        if (git.resolve(product.root, registered_branch) if registered_branch else product.docs.head()) != parent:
            raise Blocked("Manifest changed; review and confirm the new diff")
        for repo in product.repos.values():
            if git.resolve(repo.path, repo.branch, required=False) is None:
                raise Blocked(f"{repo.name}: integration branch changed during manifest update")
        if structural or relocated:
            pending = [p.id for p in proposals.all_frozen(product, parent) if p.id not in proposals.delivered(product, parent)]
            operations = [op["id"] for op in store.operations(product.root)
                          if op["id"] != operation_id and
                          (added or op["command"] not in {"plan", "implement", "finding", "integrate"}
                           or bool(affected_repos.intersection(op.get("args", []))))]
            if (structural and pending) or operations:
                raise Blocked(f"Manifest update blocked by pending proposals {pending} or operations {operations}")
        sha = _stage(product, store, parent, {"product.yaml": yaml_bytes(data)},
                     "chore: update DSDD manifest", ("product.yaml",))
        git.publish(product.root, product.docs.branch, parent, sha)
        workspace.remember(store, product)
    return {"product": product.name, "state": "updated", "commit": sha}
