"""Product manifests and explicit or implicit workspace resolution."""

from dataclasses import dataclass
from pathlib import Path

from . import git
from .errors import Blocked, Invalid
from .storage import Store, identifier, sequence, string, yaml_data


@dataclass(frozen=True)
class Repo:
    name: str
    path: Path
    branch: str
    stack: str
    platforms: tuple[str, ...]

    def head(self) -> str:
        return git.resolve(self.path, self.branch)


@dataclass(frozen=True)
class Product:
    root: Path
    name: str
    docs: Repo
    repos: dict[str, Repo]
    actor: str
    harness: dict | None = None

    def resolve_repo(self, name: str) -> Repo:
        if name not in self.repos:
            raise Invalid(f"Unknown product repository: {name}")
        return self.repos[name]

    def heads(self) -> dict[str, str]:
        return {name: repo.head() for name, repo in self.repos.items()}

    @property
    def key(self) -> str:
        from .storage import digest
        return digest(str(self.root))[:24]


def push_reminders(product: Product, names) -> list[dict]:
    """List configured remotes without contacting them or pushing."""
    reminders = []
    for name in sorted(set(names)):
        repo = product.resolve_repo(name)
        try:
            result = git.run(repo.path, "remote", check=False)
        except (Blocked, OSError):
            continue
        if result.returncode:
            continue
        remotes = [value for value in git.text(result).splitlines() if value]
        if remotes:
            reminders.append({"repo": name, "remotes": remotes})
    return reminders


def load(root: Path, data: dict | None = None) -> Product:
    root = root.resolve()
    manifest = root / "product.yaml"
    if data is None:
        try:
            raw = yaml_data(manifest.read_bytes(), str(manifest))
        except FileNotFoundError as error:
            raise Invalid(f"Missing {manifest}") from error
    else:
        raw = data
    if raw.get("schema") != 1 or "profile" in raw or "spec_format" in raw:
        raise Invalid(f"{manifest}: expected standalone DSDD schema 1")
    name = identifier(raw.get("product"), "product ID")
    actor = string(raw.get("actor"), "decision identity")
    harness = None
    if "harness" in raw:
        value = raw["harness"]
        if not isinstance(value, dict):
            raise Invalid(f"{manifest}: harness must be a mapping")
        unknown = set(value) - {"version", "local_changes"}
        if unknown:
            raise Invalid(f"{manifest}: unsupported harness fields: {', '.join(sorted(map(str, unknown)))}")
        harness = {"version": string(value.get("version"), "harness version")}
        if "local_changes" in value:
            if type(value["local_changes"]) is not bool:
                raise Invalid(f"{manifest}: harness local_changes must be a boolean")
            harness["local_changes"] = value["local_changes"]
    repos = {}
    locations = set()
    repositories = set()
    for entry in sequence(raw.get("repos"), "repositories"):
        if not isinstance(entry, dict):
            raise Invalid("Repository entries must be mappings")
        key = identifier(entry.get("name"), "repository ID")
        from .suite_runner.suites import from_mapping
        if key == raw.get("docs") and entry.get("suites"):
            raise Invalid(f"{key}: specs repository cannot declare product suites")
        from_mapping(entry.get("suites", {}), key)
        location = Path(string(entry.get("path"), f"{key} path"))
        if location.is_absolute():
            raise Invalid(f"{key}: path must be relative to product.yaml")
        location = (root / location).resolve()
        if key in repos or location in locations:
            raise Invalid(f"Duplicate repository name or checkout: {key}")
        if not location.is_dir() or git.root(location) != location:
            raise Invalid(f"{key}: expected a Git checkout at {location}")
        common = git.common(location)
        if common in repositories:
            raise Invalid(f"{key}: multiple entries refer to the same Git repository")
        if "platforms" in entry:
            raise Invalid(f"{key}: use one platform per product repository")
        if key == raw.get("docs"):
            if entry.get("platform") is not None:
                raise Invalid(f"{key}: specs repository is not a product platform")
            platforms = ()
        else:
            platforms = (string(entry.get("platform"), f"{key} platform"),)
        branch = git.branch_ref(location, string(entry.get("integration"), f"{key} integration"))
        repos[key] = Repo(key, location, branch, string(entry.get("stack"), f"{key} stack"), platforms)
        locations.add(location)
        repositories.add(common)
    docs = repos.get(raw.get("docs"))
    if docs is None or docs.path != root:
        raise Invalid(f"{manifest}: docs must name the checkout containing the manifest")
    return Product(root, name, docs, repos, actor, harness)


def at_commit(product: Product, sha: str) -> Product:
    raw = git.blob(product.root, sha, "product.yaml")
    if raw is None:
        raise Blocked(f"Missing product.yaml at specs commit {sha}")
    pinned = load(product.root, yaml_data(raw, f"product.yaml at {sha}"))
    for name, repo in pinned.repos.items():
        if not git.resolve(repo.path, repo.branch, required=False):
            raise Blocked(f"{name}: integration branch {repo.branch} is unavailable at the configured checkout")
    return pinned


def remember(store: Store, product: Product) -> None:
    with store.lock("products"):
        registry = set(store.read("products.json", []))
        registry.add(str(product.root))
        store.write("products.json", sorted(registry))
        branches = store.read("product-branches.json", {})
        branches[str(product.root)] = product.docs.branch
        store.write("product-branches.json", branches)


def discover(cwd: Path, store: Store, *, explicit: Path | None = None) -> Product:
    if explicit is not None:
        location = (explicit.parent if explicit.name == "product.yaml" else explicit).resolve()
        branch = store.read("product-branches.json", {}).get(str(location))
        sha = git.resolve(location, branch or "HEAD", required=False)
        raw = git.blob(location, sha, "product.yaml") if sha else None
        return load(location, yaml_data(raw, f"product.yaml at {sha}")) if raw is not None else load(location)
    cwd = cwd.resolve()
    try:
        local_root = git.root(cwd)
        here = git.common(cwd)
    except Invalid:
        local_root = here = None
    direct = {local_root} if local_root and (local_root / "product.yaml").is_file() else set()
    candidates = direct | {Path(path) for path in store.read("products.json", [])}
    if local_root:
        candidates.update(path.parent for path in local_root.parent.glob("*/product.yaml"))
    products = []
    branches = store.read("product-branches.json", {})
    for location in sorted(candidates):
        try:
            branch = branches.get(str(location))
            sha = git.resolve(location, branch or "HEAD", required=False)
            raw = git.blob(location, sha, "product.yaml") if sha else None
            if raw is not None:
                product = load(location, yaml_data(raw, f"product.yaml at {sha}"))
            elif (location / "product.yaml").is_file():
                product = load(location)
            else:
                continue
        except Invalid:
            if location in direct:
                raise
            continue
        related = any(git.common(repo.path) == here for repo in product.repos.values()) if here else (
            product.root.is_relative_to(cwd) or cwd.is_relative_to(product.root)
        )
        if location in direct or related:
            products.append(product)
    if len(products) != 1:
        if products:
            raise Blocked("Multiple products match. Select --root: " + ", ".join(str(p.root) for p in products))
        raise Blocked("Cannot discover a DSDD product. Use --root or run setup.")
    return products[0]


def require_external_state(product: Product, store: Store) -> None:
    for repo in product.repos.values():
        if store.path.is_relative_to(repo.path) or repo.path.is_relative_to(store.path):
            raise Invalid(f"Operation state must be outside product checkouts: {store.path}")
