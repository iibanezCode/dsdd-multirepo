"""Local setup with explicit configuration and identity confirmation."""

from pathlib import Path
import os

from . import git, workspace
from .errors import Blocked, Invalid
from .storage import Store, inside, string, yaml_data, yaml_bytes
from .testing import suites


def audit(location: Path) -> dict:
    root = git.root(location)
    candidates = [root]
    candidates.extend(path for path in sorted(root.parent.iterdir()) if path != root and (path / ".git").exists())
    repos = []
    for path in candidates:
        branch = git.head_ref(path)
        repo = {"name": path.name, "path": os.path.relpath(path, root),
                "integration": branch.removeprefix("refs/heads/") if branch else None,
                "stack": _stack(path), "platforms": [], "instructions": (path / "AGENTS.md").is_file(),
                "suites": (path / "dsdd.yaml").is_file()}
        repos.append(repo)
    identity = git.text(git.run(root, "config", "--get", "user.name", check=False))
    return {"product_location": str(root), "suggested_identity": identity or None, "repositories": repos}


def _stack(path: Path) -> str:
    if (path / "package.json").is_file():
        return "nextjs" if '"next"' in (path / "package.json").read_text() else "node"
    if (path / "requirements.txt").is_file() and "fastapi" in (path / "requirements.txt").read_text().lower():
        return "fastapi"
    if (path / "compose.yaml").is_file():
        return "compose"
    return "unspecified"


def setup(location: Path, manifest_file: Path, store: Store, confirmed: bool,
          *, suite_files: dict[str, Path], replace_instructions: bool = False, run_suites=False,
          migrate_manifest: bool = False) -> dict:
    if not confirmed:
        raise Blocked("Confirm the manifest, local integration branches, and decision identity with --confirm")
    root = git.root(location)
    data = yaml_data(manifest_file.read_bytes(), str(manifest_file))
    if data.get("schema") != 1 or not isinstance(data.get("repos"), list) or "profile" in data or "spec_format" in data:
        raise Invalid("Setup needs a standalone schema-1 manifest with repositories")
    product = workspace.load(root, data)
    workspace.require_external_state(product, store)
    proposed_suites = {repo: path.read_bytes() for repo, path in suite_files.items()}
    for repo, content in proposed_suites.items():
        product.resolve_repo(repo)
        suites.from_bytes(content, repo)
    manifest = root / "product.yaml"
    staged = yaml_bytes(data)
    existing = manifest.read_bytes() if manifest.exists() else None
    replace_manifest = False
    if existing is not None and existing != staged:
        current = yaml_data(existing, str(manifest))
        if current != data:
            legacy = current.get("product") == product.name and ("profile" in current or "spec_format" in current)
            if not (legacy and migrate_manifest):
                raise Blocked("A different product manifest already exists here")
            if git.blob(root, git.resolve(root, "HEAD"), "product.yaml") != existing:
                raise Blocked("Commit the current product manifest before migrating it")
            replace_manifest = True
    paths = []
    for entry in data["repos"]:
        path = Path(string(entry.get("path"), "repo path"))
        if path.is_absolute():
            raise Invalid("Repo paths are relative to the product manifest")
        repo_path = (root / path).resolve()
        if git.root(repo_path) != repo_path:
            raise Invalid(f"Not a Git root: {repo_path}")
        paths.append(repo_path)
    if len(paths) != len(set(paths)) or not any(
        item["name"] == data.get("docs") and path == root for item, path in zip(data["repos"], paths)
    ):
        raise Invalid("Expected unique repo roots and a docs repository at the product root")

    # Check every checkout before writing to any repo.
    configured = []
    for entry, path in zip(data["repos"], paths):
        branch = git.branch_ref(path, string(entry.get("integration"), "integration branch"))
        sha = git.resolve(path, branch, required=False)
        head = git.resolve(path, "HEAD", required=False)
        current_branch = git.head_ref(path)
        create_from = entry.get("create_from")
        inside(path, "AGENTS.md")
        if path == root:
            inside(path, "product.yaml")
        if entry["name"] in proposed_suites:
            inside(path, "dsdd.yaml")
        instructions = path / "CLAUDE.md"
        if instructions.exists() and not (instructions.is_symlink() and os.readlink(instructions) == "AGENTS.md") \
                and not replace_instructions:
            raise Blocked(f"{instructions} has its own instructions. Review them before approving replacement.")
        if head is None and current_branch != branch:
            raise Blocked(f"{path}: select its initial branch {branch} before setup")
        if head and not sha and not create_from:
            raise Blocked(f"{path}: explicitly choose create_from for missing {branch}")
        if sha and current_branch != branch:
            raise Blocked(f"{path}: check out {branch} before setup")
        if head and not sha and not git.clean(path):
            raise Blocked(f"{path}: local changes prevent creating the selected integration branch")
        if create_from:
            git.resolve(path, string(create_from, "integration branch base"))
        configured.append((entry, path, branch, sha, head))

    with store.lock(f"{root}/setup"):
        if (manifest.read_bytes() if manifest.exists() else None) != existing:
            raise Blocked("The product manifest changed during setup")
        if existing is None or replace_manifest:
            manifest.write_bytes(staged)
        warnings = []
        for entry, path, branch, sha, head in configured:
            if head and not sha:
                git.run(path, "switch", "-c", branch.removeprefix("refs/heads/"), entry["create_from"])
            names = []
            if path == root:
                names.append("product.yaml")
            instructions = path / "AGENTS.md"
            if not instructions.exists():
                instructions.write_text("# Repository instructions\n\nUse the DSDD product and its local integration branch.\n")
            if len(instructions.read_text().splitlines()) > 200:
                warnings.append(f"{entry['name']}: review instructions longer than 200 lines")
            names.append("AGENTS.md")
            claude = path / "CLAUDE.md"
            if not (claude.is_symlink() and os.readlink(claude) == "AGENTS.md"):
                if claude.is_file() and replace_instructions:
                    old = claude.read_text()
                    original = instructions.read_text()
                    if old.strip() and old.strip() not in original:
                        instructions.write_text(original.rstrip() + "\n\n" + old.strip() + "\n")
                claude.unlink(missing_ok=True)
                claude.symlink_to("AGENTS.md")
            names.append("CLAUDE.md")
            if entry["name"] in proposed_suites:
                inside(path, "dsdd.yaml").write_bytes(proposed_suites[entry["name"]])
                names.append("dsdd.yaml")
            if head is None:
                git.run(path, "add", "--", *names)
                git.run(path, "commit", "--only", "-m", "chore: establish DSDD integration base", "--", *names)
            else:
                git.commit(path, names, "chore: configure DSDD")
        workspace.remember(store, product)
    results = []
    if run_suites:
        candidates = product.heads()
        for suite in suites.configured(product, candidates).values():
            attempt = suites.execute(store, product, f"{product.key}-setup", suite, candidates, {})
            results.append({"repo": suite.repo, "suite": suite.name, "ready": attempt["complete"],
                            "tests": attempt["tests"], "attempt": attempt["id"]})
    return {"product": product.name, "registered": str(root), "warnings": warnings, "suites": results}
