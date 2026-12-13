"""Pinned inventory, module drafting, and independent semantic verification."""

from pathlib import Path
import re

from . import agents, git, inventory
from .catalog import Catalog, EVIDENCE, ID, PREFIX, parse
from .errors import Blocked, Invalid
from .points import check_case_points, from_mapping
from .publish import docs_commit, read_mapping
from .storage import Store, digest, identifier, string, yaml_bytes, yaml_data
from .workspace import Product


def evidence(product: Product, document, candidates: dict, *, required=True, diagnostics=None, replaced=frozenset()):
    def issue(message):
        if diagnostics is None:
            raise Blocked(message)
        diagnostics.append(message)

    for item in document.items:
        if item.id in replaced:
            continue
        lines = item.parts.get("Evidence", ())
        if item.kind == "requirement" and required and not lines:
            issue(f"{item.id}: missing code evidence")
        for line in lines:
            citation = line.removeprefix("- **Evidence** (internal):").strip()
            if not citation:
                continue
            match = EVIDENCE.fullmatch(citation.removeprefix("- ").strip())
            if not match:
                raise Invalid(f"{item.id}: invalid evidence reference: {citation}")
            repo, rev, path, line_number, symbol = match.groups()
            try:
                location = product.resolve_repo(repo).path
            except Invalid:
                issue(f"{item.id}: evidence repository {repo} is unavailable")
                continue
            resolved = git.resolve(location, rev, required=False)
            if not resolved or repo not in candidates or not git.ancestor(location, resolved, candidates[repo]):
                issue(f"{item.id}: evidence revision is unavailable or outside the pinned candidate history")
                continue
            original = git.blob(location, resolved, path)
            candidate = git.blob(location, candidates[repo], path)
            if original is None or candidate is None or not 1 <= int(line_number) <= len(original.splitlines()):
                issue(f"{item.id}: evidence {repo}/{path}:{line_number} cannot be resolved")
                continue
            if symbol and symbol.rsplit(".", 1)[-1].encode() not in candidate:
                issue(f"{item.id}: evidence symbol {symbol} missing from {repo}/{path}")


def _review_scope(document, context, previous, signatures=None):
    items = {item.id: item for item in document.items}
    old = previous.get("items", {}) if previous else {}
    if not previous or previous["context"] != context or (old.keys() - items.keys()):
        return set(items), set()
    signatures = signatures or {key: digest(item.render()) for key, item in items.items()}
    changed = {key for key, fingerprint in signatures.items() if old.get(key) != fingerprint}
    affected = set(changed)
    for item in document.items:
        references = set(re.findall(ID, item.render().split("\n", 1)[-1]))
        if references & changed or item.parent in changed:
            affected.add(item.id)
        if item.id in changed and item.parent:
            affected.add(item.parent)
    retained = set(previous["verified"]) - affected
    return set(items) - retained, retained


def _verify_module(product, store, operation, snapshot, document, points, entries, references):
    location = f"reviews/{product.key}/{document.spec_module}.json"
    context = {
        "sources": snapshot["sources"],
        "references": snapshot["references"],
        "preamble": document.text.split("### ", 1)[0].strip(),
    }
    signatures = {item.id: digest([
        item.render(), [point for point in points if point["case"] == item.id],
        [entry for entry in entries if item.id in entry.get("requirements", ())],
    ]) for item in document.items}
    selected, retained = _review_scope(document, context, store.read(location), signatures)
    if not selected:
        return
    selected_items = [item for item in document.items if item.id in selected]
    # Give a verifier the selected text and an index for expanding the review.
    # The complete immutable draft is available as a file for selective show.
    artifacts = {
        **references, "draft.md": document.text,
        "selection.md": "\n".join(item.render() for item in selected_items),
        "points.yaml": yaml_bytes({"points": [p for p in points if p["case"] in selected]}).decode(),
        "map.yaml": yaml_bytes({"entries": [e for e in entries if set(e.get("requirements", ())) & selected]}).decode(),
    }
    review = agents.invoke(
        store, operation, "spec-verifier", {**snapshot, "verify_ids": sorted(selected),
                                             "catalog_ids": sorted(item.id for item in document.items)},
        product.root, artifacts=artifacts,
    )
    if review["status"] == "complete":
        flagged = set()
        for finding in review["findings"]:
            mentions = set(re.findall(ID, finding))
            if not mentions or not mentions <= selected:
                flagged = selected
                break
            flagged.update(mentions)
        store.write(location, {"context": context, "verified": sorted(retained | (selected - flagged)),
                               "items": signatures})
    agents.completed(review, operation, "spec-verifier")


def run(product: Product, store: Store, operation: dict, prefix: str | None, *,
        source: Path | None, name: str | None, points_file: Path | None, close: bool,
        map_file: Path | None = None, references: list[Path] | None = None):
    heads = product.heads()
    parent = heads[product.docs.name]
    if prefix is None:
        return inventory.inspect(product, heads)
    prefix = identifier(prefix, "module ID", PREFIX)
    target = f"specs/{prefix}.md"
    current = git.blob(product.root, parent, target)
    map_data = read_mapping(product.root, parent, "specs/_map.yaml", {"spec_modules": {}, "baseline": {}})
    all_points = read_mapping(product.root, parent, "specs/_points.yaml", {"points": []})
    if map_data["spec_modules"].get(prefix, {}).get("state") == "closed":
        raise Blocked(f"Update closed module {prefix} through a proposal")
    supplied = []
    reference_artifacts = {}
    for number, path in enumerate(references or [], 1):
        with path.open("rb") as stream:
            excerpt = stream.read(16001)
        if len(excerpt) > 16000:
            raise Invalid(f"Provide a relevant reference excerpt of at most 16000 bytes: {path.name}")
        artifact = f"reference-{number}.md"
        reference_artifacts[artifact] = excerpt.decode()
        supplied.append({"path": str(path), "artifact": artifact, "sha256": digest(excerpt)})
    snapshot = {"spec_module": prefix, "name": name or prefix, "sources": heads, "target": target,
                "repo_paths": {repo: str(product.repos[repo].path) for repo in heads},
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
        survey = {}
        for repo, report in scanned["repositories"].items():
            if report["entry_points_supported"] or repo == product.docs.name:
                continue
            role = "repo-analyst"
            key = f"{role}/{repo}"
            analyzed = agents.invoke(store, operation, role, {"repo": repo, "sha": heads[repo], "spec_module": prefix},
                                     product.repos[repo].path, step_key=key,
                                     artifacts={"inventory.yaml": yaml_bytes(report).decode()})
            survey[repo] = agents.completed(analyzed, operation, role, step_key=key)["summary"]
        response = agents.completed(agents.invoke(
            store, operation, "spec-drafter", snapshot, product.root,
            artifacts={**reference_artifacts, "inventory.yaml": yaml_bytes(
                {"extractors": scanned["repositories"], "repo_analysis": survey}
            ).decode()}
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
            entry_ids[entry["id"]] = {**entry, "spec_module": prefix, "sha": heads[repo_name],
                                      "state": "verified" if close else "inferred"}
    for entry in entry_ids.values():
        for item in document.items:
            if item.kind != "requirement":
                continue
            links = [EVIDENCE.fullmatch(line.removeprefix("- **Evidence** (internal):").strip().removeprefix("- "))
                     for line in item.parts.get("Evidence", ())]
            if any(match and (match[1], match[3], match[5]) == (entry["repo"], entry["path"], entry["symbol"])
                   for match in links):
                entry.update(spec_module=prefix, state="verified" if close else "inferred")
                entry["requirements"] = sorted(set(entry["requirements"]) | {item.id})
    map_data["entries"] = list(entry_ids.values())
    map_data["spec_modules"][prefix] = {"name": name or prefix, "state": "closed" if close else "draft",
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
        _verify_module(product, store, operation, snapshot, document,
                       [p for p in all_points["points"] if p["case"] in {item.id for item in document.items}],
                       [entry for entry in map_data["entries"] if entry.get("spec_module") == prefix],
                       reference_artifacts)
    new = docs_commit(product, store, parent, {
        target: content.encode(), "specs/_map.yaml": yaml_bytes(map_data),
        **({"specs/_points.yaml": yaml_bytes(all_points)} if incoming_points else {}),
    }, f"docs: {'close' if close else 'draft'} {prefix} catalog", ("specs/",))
    return {"spec_module": prefix, "state": map_data["spec_modules"][prefix]["state"], "commit": new,
            "diagnostics": [vars(d) for d in document.diagnostics]}
