"""Pinned inventory, module drafting, and independent semantic verification."""

from contextlib import ExitStack
from pathlib import Path

from . import agents, git
from .catalog import Catalog, EVIDENCE, PREFIX, parse
from .errors import Blocked, Invalid
from .points import check_case_points, from_mapping
from .publish import docs_commit, read_mapping
from .storage import Store, digest, identifier, string, yaml_bytes, yaml_data
from .workspace import Product


def evidence(product: Product, document, candidates: dict, *, required=True):
    for item in document.items:
        lines = item.parts.get("Evidence", ())
        if item.kind == "requirement" and required and not lines:
            raise Blocked(f"{item.id}: missing code evidence")
        for line in lines:
            citation = line.removeprefix("- **Evidence** (internal):").strip()
            if not citation:
                continue
            match = EVIDENCE.fullmatch(citation.removeprefix("- ").strip())
            if not match:
                raise Invalid(f"{item.id}: invalid evidence reference: {citation}")
            repo, rev, path, line_number, symbol = match.groups()
            location = product.resolve_repo(repo).path
            resolved = git.resolve(location, rev)
            if repo not in candidates or not git.ancestor(location, resolved, candidates[repo]):
                raise Blocked(f"{item.id}: evidence revision is outside the pinned candidate history")
            original = git.blob(location, resolved, path)
            candidate = git.blob(location, candidates[repo], path)
            if original is None or candidate is None or not 1 <= int(line_number) <= len(original.splitlines()):
                raise Blocked(f"{item.id}: evidence {repo}/{path}:{line_number} cannot be resolved")
            if symbol and symbol.rsplit(".", 1)[-1].encode() not in candidate:
                raise Blocked(f"{item.id}: evidence symbol {symbol} missing from {repo}/{path}")


def inventory(product: Product, heads: dict) -> dict:
    return {"baseline": heads, "repositories": {
        name: {"stack": product.repos[name].stack,
               "files": git.files(product.repos[name].path, sha)}
        for name, sha in heads.items()
    }}


def run(product: Product, store: Store, operation: dict, prefix: str | None, *,
        source: Path | None, name: str | None, points_file: Path | None, close: bool, provider: str | None):
    heads = product.heads()
    parent = heads[product.docs.name]
    if prefix is None:
        return inventory(product, heads)
    prefix = identifier(prefix, "module ID", PREFIX)
    target = f"specs/{prefix}.md"
    current = git.blob(product.root, parent, target)
    map_data = read_mapping(product.root, parent, "specs/_map.yaml", {"modules": {}, "baseline": {}})
    all_points = read_mapping(product.root, parent, "specs/_points.yaml", {"points": []})
    snapshot = {"module": prefix, "name": name or prefix, "sources": heads, "target": target,
                "draft_hash": digest(current) if current else None}
    fingerprint = digest(snapshot)
    draft = operation["steps"].get("draft")
    if source:
        content = source.read_text()
    elif current:
        content = current.decode()
    elif draft and draft["fingerprint"] == fingerprint:
        content = draft["content"]
    else:
        snapshot["inventory"] = inventory(product, heads)["repositories"]
        with ExitStack() as stack:
            checkouts = {repo: str(stack.enter_context(git.isolated(product.repos[repo].path, sha,
                                                                     store.path / "worktrees")))
                         for repo, sha in heads.items()}
            response = agents.completed(agents.invoke(
                store, operation, agents.settings(product.providers, provider, "spec-drafter"),
                "spec-drafter", {**snapshot, "checkouts": checkouts}, Path(checkouts[product.docs.name])
            ), operation, "spec-drafter")
        files = response["files"]
        if len(files) != 1 or files[0]["path"] != target:
            raise Blocked(f"Spec drafter must return {target}")
        content = files[0]["content"]
    operation["steps"]["draft"] = {"fingerprint": fingerprint, "content": content}
    store.save_operation(operation)
    document = parse(content, target)
    previous = Catalog.read(product.root, parent)
    new_catalog = Catalog({**previous.documents, prefix: document})
    incoming_points = yaml_data(points_file.read_bytes(), str(points_file)) if points_file else None
    if incoming_points:
        new_ids = {item.id for item in document.items}
        kept = [p for p in all_points["points"] if p["case"] not in new_ids]
        replacement = from_mapping(incoming_points.get("points"))
        if any(point.case not in new_ids for point in replacement.values()):
            raise Invalid("Points file may only update cases in the current module")
        all_points["points"] = kept + incoming_points["points"]
    if close:
        if not document.items:
            raise Blocked(f"{prefix}: a closed module must define behavior")
        new_catalog.require_valid()
        evidence(product, document, heads)
        points = from_mapping(all_points["points"])
        for item in document.items:
            if item.kind == "case":
                check_case_points(item, [point for point in points.values() if point.case == item.id])
        with ExitStack() as stack:
            checkouts = {repo: str(stack.enter_context(git.isolated(product.repos[repo].path, sha,
                                                                     store.path / "worktrees")))
                         for repo, sha in heads.items()}
            reviewer = agents.settings(product.providers, provider, "spec-verifier")
            agents.completed(agents.invoke(store, operation, reviewer, "spec-verifier",
                                           {**snapshot, "spec": content, "checkouts": checkouts},
                                           Path(checkouts[product.docs.name])), operation, "spec-verifier")
    if map_data["modules"].get(prefix, {}).get("state") == "closed":
        raise Blocked(f"Update closed module {prefix} through a proposal")
    map_data["baseline"] = {**map_data["baseline"], **heads}
    map_data["modules"][prefix] = {"name": name or prefix, "state": "closed" if close else "draft",
                                  "sources": heads}
    new = docs_commit(product, store, parent, {
        target: content.encode(), "specs/_map.yaml": yaml_bytes(map_data),
        **({"specs/_points.yaml": yaml_bytes(all_points)} if incoming_points else {}),
    }, f"docs: {'close' if close else 'draft'} {prefix} catalog", ("specs/",))
    return {"module": prefix, "state": map_data["modules"][prefix]["state"], "commit": new,
            "diagnostics": [vars(d) for d in document.diagnostics]}
