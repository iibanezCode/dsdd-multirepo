"""Pinned inventory, module drafting, and independent semantic verification."""

from contextlib import ExitStack
from pathlib import Path

from . import agents, git, inventory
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


def run(product: Product, store: Store, operation: dict, prefix: str | None, *,
        source: Path | None, name: str | None, points_file: Path | None, close: bool, provider: str | None,
        map_file: Path | None = None, references: list[Path] | None = None):
    heads = product.heads()
    parent = heads[product.docs.name]
    if prefix is None:
        return inventory.inspect(product, heads)
    prefix = identifier(prefix, "module ID", PREFIX)
    target = f"specs/{prefix}.md"
    current = git.blob(product.root, parent, target)
    map_data = read_mapping(product.root, parent, "specs/_map.yaml", {"modules": {}, "baseline": {}})
    all_points = read_mapping(product.root, parent, "specs/_points.yaml", {"points": []})
    if map_data["modules"].get(prefix, {}).get("state") == "closed":
        raise Blocked(f"Update closed module {prefix} through a proposal")
    supplied = []
    for path in references or []:
        with path.open("rb") as stream:
            excerpt = stream.read(16001)
        if len(excerpt) > 16000:
            raise Invalid(f"Provide a relevant reference excerpt of at most 16000 bytes: {path.name}")
        supplied.append({"path": str(path), "sha256": digest(excerpt), "text": excerpt.decode()})
    snapshot = {"module": prefix, "name": name or prefix, "sources": heads, "target": target,
                "draft_hash": digest(current) if current else None, "references": supplied}
    fingerprint = digest(snapshot)
    gathered = operation["steps"].get("inventory")
    if gathered and gathered.get("sources") == heads:
        scanned = gathered["result"]
    else:
        scanned = inventory.inspect(product, heads)
        operation["steps"]["inventory"] = {"sources": heads, "result": scanned}
        store.save_operation(operation)
    draft = operation["steps"].get("draft")
    if source:
        content = source.read_text()
    elif current:
        content = current.decode()
    elif draft and draft["fingerprint"] == fingerprint:
        content = draft["content"]
    else:
        with ExitStack() as stack:
            checkouts = {repo: str(stack.enter_context(git.isolated(product.repos[repo].path, sha,
                                                                     store.path / "worktrees")))
                         for repo, sha in heads.items()}
            survey = {}
            for repo, report in scanned["repositories"].items():
                if report["entry_points_supported"] or repo == product.docs.name:
                    continue
                role = "repo-analyst"
                key = f"{role}/{repo}"
                analyzed = agents.invoke(store, operation, agents.settings(product.providers, provider, role),
                                        role, {"repo": repo, "sha": heads[repo], "module": prefix,
                                               "inventory": report}, Path(checkouts[repo]), step_key=key)
                survey[repo] = agents.completed(analyzed, operation, role, step_key=key)["summary"]
            snapshot["inventory"] = {"extractors": scanned["repositories"], "repo_analysis": survey}
            response = agents.completed(agents.invoke(
                store, operation, agents.settings(product.providers, provider, "spec-drafter"),
                "spec-drafter", snapshot, Path(checkouts[product.docs.name]), checkouts=checkouts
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
    map_data["baseline"] = {**map_data["baseline"], **heads}
    entry_ids = {entry["id"]: entry for entry in map_data.get("entries", [])}
    for entry in scanned["entries"]:
        identity = entry["id"].partition(" @")[0]
        if ":page " in identity:
            repository, route = identity.split(":page ", 1)
            identity = f"{repository}:{route}"
        if identity in entry_ids and entry_ids[identity].get("path") == entry.get("path"):
            continue
        entry_ids.setdefault(entry["id"], entry)
    if map_file:
        entries = yaml_data(map_file.read_bytes(), str(map_file)).get("entries", [])
        if not isinstance(entries, list):
            raise Invalid("Map entries must be a list")
        requirements = {item.id for item in document.items if item.kind == "requirement"}
        for entry in entries:
            if not isinstance(entry, dict) or not entry.get("id"):
                raise Invalid("Map entries require an ID")
            repo_name = string(entry.get("repo"), "map repository")
            repo = product.resolve_repo(repo_name)
            path = string(entry.get("path"), "map path")
            if git.blob(repo.path, heads[repo_name], path) is None:
                raise Blocked(f"Map entry does not resolve at the pinned commit: {repo_name}/{path}")
            if not entry.get("requirements") or set(entry["requirements"]) - requirements:
                raise Invalid("Map entries must identify requirements of this module")
            entry_ids[entry["id"]] = {**entry, "module": prefix, "sha": heads[repo_name],
                                      "state": "verified" if close else "inferred"}
    for entry in entry_ids.values():
        for item in document.items:
            if item.kind != "requirement":
                continue
            links = [EVIDENCE.fullmatch(line.removeprefix("- **Evidence** (internal):").strip().removeprefix("- "))
                     for line in item.parts.get("Evidence", ())]
            if any(match and (match[1], match[3], match[5]) == (entry["repo"], entry["path"], entry["symbol"])
                   for match in links):
                entry.update(module=prefix, state="verified" if close else "inferred")
                entry["requirements"] = sorted(set(entry["requirements"]) | {item.id})
    map_data["entries"] = list(entry_ids.values())
    map_data["modules"][prefix] = {"name": name or prefix, "state": "closed" if close else "draft",
                                  "sources": heads}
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
                                           {**snapshot, "spec": content, "proposed_map": map_data,
                                            "points": [p for p in all_points["points"]
                                                       if p["case"] in {item.id for item in document.items}]},
                                           Path(checkouts[product.docs.name]), checkouts=checkouts), operation, "spec-verifier")
    new = docs_commit(product, store, parent, {
        target: content.encode(), "specs/_map.yaml": yaml_bytes(map_data),
        **({"specs/_points.yaml": yaml_bytes(all_points)} if incoming_points else {}),
    }, f"docs: {'close' if close else 'draft'} {prefix} catalog", ("specs/",))
    return {"module": prefix, "state": map_data["modules"][prefix]["state"], "commit": new,
            "diagnostics": [vars(d) for d in document.diagnostics]}
