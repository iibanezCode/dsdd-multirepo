"""Frozen proposals, task ownership, and shared delta effects."""

from dataclasses import dataclass
from datetime import date
from pathlib import Path, PurePosixPath
import re

from . import agents, git, specs
from .catalog import Catalog, Effect, PREFIX, effects, parse, value_of
from .errors import Blocked, Invalid
from .points import Point, check_case_points, from_mapping
from .publish import docs_commit, read_mapping
from .storage import Store, digest, identifier, relative_path, sequence, string, yaml_bytes, yaml_data
from .workspace import Product

REF = r"[a-z0-9][a-z0-9-]*"
TASK = r"T\d{2}"
PROVISIONAL = re.compile(r"(?<![A-Za-z0-9-])([A-Z][A-Z0-9]*)-([RDP]-)?NEW-([a-z0-9]+(?:-[a-z0-9]+)*)(?![A-Za-z0-9-])")


@dataclass(frozen=True)
class Proposal:
    id: str
    revision: str
    base: str
    data: dict
    deltas: dict[str, bytes]
    changes: dict[str, Effect]
    points: dict[str, Point]
    contracts: dict

    @property
    def tasks(self):
        return {task["id"]: task for task in self.data["tasks"]}


def location(ref: str) -> str:
    return f"propose/{identifier(ref, 'proposal ID', REF)}"


def _documents(deltas):
    return [parse(content.decode(), path, is_delta=True) for path, content in sorted(deltas.items())]


def _change_set(product: Product, data: dict, deltas: dict, base: str):
    catalog = Catalog.read(product.root, base)
    catalog.require_valid()
    return effects(catalog, _documents(deltas))


def frozen(product: Product, ref: str, *, at: str | None = None) -> Proposal:
    target = f"{location(ref)}/propose.yaml"
    head = at or product.docs.head()
    data = read_mapping(product.root, head, target)
    if not data or data.get("state") != "frozen":
        raise Blocked(f"Proposal {ref} has no frozen revision")
    revision = git.text(git.run(product.root, "log", "-1", "--format=%H", head, "--", target))
    directory = f"{location(ref)}/spec-deltas"
    deltas = {name: git.blob(product.root, revision, name)
              for name in git.files(product.root, revision, directory) if name.endswith(".md")}
    base = git.resolve(product.root, data["base"])
    contracts = {}
    for key, entry in data.get("contracts", {}).items():
        source = revision if entry.get("revision") == "proposal" else git.resolve(product.root, entry["revision"])
        path = f"contracts/{relative_path(entry['path'], 'contract path')}"
        content = git.blob(product.root, source, path)
        if content is None or digest(content) != entry["sha256"]:
            raise Blocked(f"{ref}/{key}: frozen contract is unavailable or has changed")
        contracts[key] = {**entry, "revision": source}
    return Proposal(ref, revision, base, data, deltas,
                    _change_set(product, data, deltas, base), from_mapping(data.get("points", [])), contracts)


def all_frozen(product: Product, head: str | None = None) -> list[Proposal]:
    head = head or product.docs.head()
    names = git.files(product.root, head, "propose")
    return [frozen(product, PurePosixPath(name).parent.name, at=head) for name in names
            if re.fullmatch(rf"propose/{REF}/propose\.yaml", name)]


def delivered(product: Product, head: str) -> set[str]:
    names = git.files(product.root, head, "release")
    selected = set()
    for name in names:
        if re.fullmatch(r"release/[^/]+/release\.yaml", name):
            record = read_mapping(product.root, head, name, {})
            if record.get("state") == "delivered":
                selected.update(record.get("proposals", {}))
    return selected


def _validate_tasks(product: Product, data: dict, changes: dict):
    tasks = {}
    owner = {}
    for task in sequence(data.get("tasks"), "proposal tasks"):
        if not isinstance(task, dict):
            raise Invalid("Tasks must be mappings")
        key = identifier(task.get("id"), "task ID", TASK)
        if key in tasks:
            raise Invalid(f"Duplicate task {key}")
        repos = sequence(task.get("repos"), f"{key} repositories")
        if not repos or len(set(repos)) != len(repos):
            raise Invalid(f"{key}: select unique task repositories")
        for repo in repos:
            product.resolve_repo(repo)
        task["title"] = string(task.get("title"), f"{key} title")
        priority = task.get("priority", 0)
        if type(priority) is not int:
            raise Invalid(f"{key}: priority must be an integer")
        if task.get("state", "active") not in {"active", "cancelled"}:
            raise Invalid(f"{key}: invalid agreement state")
        for case in sequence(task.get("cases", []), f"{key} cases"):
            identifier(case, "case ID", r"[A-Z][A-Z0-9]*-\d{3}")
            if task.get("state") == "cancelled":
                continue
            if case in owner:
                raise Invalid(f"{case}: responsible tasks {owner[case]} and {key}")
            owner[case] = key
        tasks[key] = task
    for case, effect in changes.items():
        if (effect.after or effect.before).kind == "case" and case not in owner:
            raise Blocked(f"{case}: changed case has no responsible task")
    active = {key for key, task in tasks.items() if task.get("state") != "cancelled"}
    dependencies = {}
    for key in active:
        needs = set(sequence(tasks[key].get("depends_on", []), f"{key} dependencies"))
        if needs - active or key in needs:
            raise Invalid(f"{key}: invalid or cancelled dependency")
        dependencies[key] = needs
    remaining = set(active)
    while remaining:
        ready = {key for key in remaining if not dependencies[key].intersection(remaining)}
        if not ready:
            raise Invalid("Task dependencies contain a cycle")
        remaining -= ready
    return tasks


def overlapping(left: dict[str, Effect], right: dict[str, Effect]) -> set[str]:
    common = set(left).intersection(right)
    for move in [e for e in left.values() if e.operation == "moved"]:
        locations = {move.before.module, move.after.module}
        for change in right.values():
            if locations.intersection(item.module for item in (change.before, change.after) if item):
                common |= {move.id, change.id}
    for move in [e for e in right.values() if e.operation == "moved"]:
        locations = {move.before.module, move.after.module}
        for change in left.values():
            if locations.intersection(item.module for item in (change.before, change.after) if item):
                common |= {move.id, change.id}
    return common


def rebase(product: Product, proposal: Proposal, current: Catalog):
    base = Catalog.read(product.root, proposal.base)
    drift = {key: Effect(base.items.get(key), current.items.get(key))
             for key in base.items.keys() | current.items.keys()
             if base.items.get(key) != current.items.get(key)}
    conflicts = overlapping(proposal.changes, drift)
    if conflicts:
        raise Blocked(f"{proposal.id}: catalog changed for {', '.join(sorted(conflicts))}. Run propose review.")
    return effects(current, _documents(proposal.deltas))


def task_prefix(proposal: str, task: str):
    return f"docs/plans/{identifier(proposal, 'proposal ID', REF)}/{identifier(task, 'task ID', TASK)}"


def task_ref(proposal: str, task: str):
    return f"refs/heads/dsdd/{identifier(proposal, 'proposal ID', REF)}/{identifier(task, 'task ID', TASK)}"


def findings(product: Product, proposal: Proposal) -> dict[str, dict]:
    result = {}
    for task, definition in proposal.tasks.items():
        filename = f"{task_prefix(proposal.id, task)}/findings.yaml"
        for name in definition["repos"]:
            repo = product.resolve_repo(name)
            sources = [repo.head(), git.resolve(repo.path, task_ref(proposal.id, task), required=False)]
            sources.extend(git.refs(repo.path, f"refs/dsdd/archived/{proposal.id}/{task}/").values())
            for sha in dict.fromkeys(filter(None, sources)):
                data = read_mapping(repo.path, sha, filename, {"findings": []})
                for entry in data["findings"]:
                    result[entry["id"]] = entry
    return result


def _read_deltas(product: Product, parent: str, folder: str, paths: list[Path]):
    if not paths:
        return {name: git.blob(product.root, parent, name)
                for name in git.files(product.root, parent, f"{folder}/spec-deltas") if name.endswith(".md")}
    output = {}
    for path in paths:
        if not re.fullmatch(rf"delta_{PREFIX}\.md", path.name):
            raise Invalid(f"Invalid delta filename {path.name}")
        target = f"{folder}/spec-deltas/{path.name}"
        if target in output:
            raise Invalid(f"Repeated delta file {path.name}")
        output[target] = path.read_bytes()
    return output


def _allocate(product: Product, base: str, data: dict, deltas: dict[str, bytes]):
    catalog = Catalog.read(product.root, base)
    reserved = set(catalog.items) | catalog.retired
    for proposal in all_frozen(product, base):
        reserved.update(proposal.changes)
    replacements = {}
    for raw in deltas.values():
        for match in PROVISIONAL.finditer(raw.decode()):
            token, module, kind = match[0], match[1], (match[2] or "").rstrip("-")
            if token in replacements:
                continue
            width = 2 if kind else 3
            candidate = next((f"{module}-{kind}{number:0{width}d}" for number in range(1, 10 ** width)
                              if f"{module}-{kind}{number:0{width}d}" not in reserved), None)
            if candidate is None:
                raise Blocked(f"No IDs available for provisional item {token}")
            replacements[token] = candidate
            reserved.add(candidate)

    def convert(value):
        if isinstance(value, str):
            return PROVISIONAL.sub(lambda match: replacements.get(match[0], match[0]), value)
        if isinstance(value, list):
            return [convert(item) for item in value]
        if isinstance(value, dict):
            return {key: convert(item) for key, item in value.items()}
        return value

    return convert(data), {name: convert(raw.decode()).encode() for name, raw in deltas.items()}


def compose(product: Product, store: Store, operation: dict, ref: str, *, file: Path | None, paths: list[Path],
            objective: str | None, freeze: bool, review: bool, reason: str | None, provider: str | None):
    folder = location(ref)
    parent = product.docs.head()
    old_state = read_mapping(product.root, parent, f"{folder}/propose.yaml")
    original = frozen(product, ref) if old_state else None
    if original and not review:
        raise Blocked(f"{ref} is frozen. Use propose review.")
    if review and not original:
        raise Blocked(f"{ref} has no frozen agreement to review")
    if review:
        string(reason, "review reason")
    deltas = _read_deltas(product, parent, folder, paths)
    working_draft = store.read(f"drafts/{product.key}/{ref}.json")
    if file:
        data = yaml_data(file.read_bytes(), str(file))
    elif objective:
        role = "propose-review" if review else "propose"
        with git.isolated(product.root, parent, store.path / "worktrees") as pinned:
            response = agents.completed(agents.invoke(
                store, operation, agents.settings(product.providers, provider, role), role,
                {"proposal": ref, "objective": objective, "docs_commit": parent,
                 "template": {"title": "", "objective": objective, "tasks": [], "points": [], "contracts": {}},
                 "findings": findings(product, original) if original else {},
                 "catalog_modules": sorted(Catalog.read(product.root, parent).documents)}, pinned
            ), operation, role)
        data = None
        for result in response["files"]:
            path = result["path"]
            if path == f"{folder}/propose.yaml":
                data = yaml_data(result["content"], path)
            elif re.fullmatch(rf"{folder}/spec-deltas/delta_{PREFIX}\.md", path):
                deltas[path] = result["content"].encode()
            else:
                raise Invalid(f"Agent draft is outside proposal scope: {path}")
        if data is None:
            raise Blocked("Drafter did not produce the proposal agreement")
    elif working_draft:
        data = working_draft["agreement"]
        if not paths:
            deltas = {name: content.encode() for name, content in working_draft["deltas"].items()}
    elif original:
        data = original.data.copy()
    else:
        raise Invalid("Supply --file or --objective to draft a proposal")

    data["title"] = string(data.get("title"), "proposal title")
    data["objective"] = string(data.get("objective"), "proposal objective")
    data["opened"] = original.data["opened"] if original else data.get("opened", date.today().isoformat())
    if not (freeze or review):
        store.write(f"drafts/{product.key}/{ref}.json", {"agreement": data,
                    "deltas": {name: raw.decode() for name, raw in deltas.items()}})
        return {"proposal": ref, "state": "draft", "next": f"dsdd propose {ref} --freeze"}

    base = parent
    data, deltas = _allocate(product, base, data, deltas)
    changes = _change_set(product, data, deltas, base)
    tasks = _validate_tasks(product, data, changes)
    renames = data.get("renames", {})
    if not isinstance(renames, dict) or len(set(renames.values())) != len(renames):
        raise Invalid("renames must map old IDs to distinct new IDs")
    if renames and data.get("maintenance") is not True:
        raise Blocked("ID renames require a maintenance proposal")
    for previous, replacement in renames.items():
        retired = changes.get(previous)
        added = changes.get(replacement)
        if not retired or retired.operation != "removed" or not added or added.operation != "new":
            raise Blocked(f"ID rename must retire {previous} and add {replacement} together")
        if retired.before.kind != added.after.kind:
            raise Blocked("ID rename cannot change the item type")
    if not tasks:
        raise Blocked("A frozen proposal needs at least one task")
    catalog = Catalog.read(product.root, base)
    map_data = read_mapping(product.root, base, "specs/_map.yaml", {"modules": {}})
    new_modules = data.get("new_modules", {})
    if not isinstance(new_modules, dict):
        raise Invalid("new_modules must describe new module names")
    heads = product.heads()
    for module in {item.module for e in changes.values() for item in (e.before, e.after) if item}:
        if module not in catalog.documents and module not in new_modules:
            raise Blocked(f"Declare new module {module} in the proposal")
        if module in catalog.documents and map_data["modules"].get(module, {}).get("state") != "closed":
            raise Blocked(f"Close catalog module {module} before freezing")
        if module in catalog.documents:
            specs.evidence(product, catalog.documents[module], heads)
    point_data = from_mapping(data.get("points", []))
    contracts = data.get("contracts", {})
    if not isinstance(contracts, dict):
        raise Invalid("Contracts must be a mapping")
    for point in point_data.values():
        effect = changes.get(point.case)
        if not effect or (effect.after or effect.before).kind != "case":
            raise Invalid(f"{point.key}: point has no changed case")
        for repo in {*point.participants, *(link.repo for link in point.links)}:
            product.resolve_repo(repo)
        if point.contract and point.contract not in contracts:
            raise Invalid(f"{point.key}: missing contract {point.contract}")
    for change in changes.values():
        if change.after and change.after.kind == "case":
            check_case_points(change.after, [p for p in point_data.values() if p.case == change.id])

    for key, entry in contracts.items():
        identifier(key, "contract ID")
        if not isinstance(entry, dict):
            raise Invalid(f"{key}: expected a contract mapping")
        path = relative_path(entry.get("path"), "contract path")
        sha = git.resolve(product.root, entry.get("revision") or parent)
        content = git.blob(product.root, sha, f"contracts/{path}")
        if content is None:
            raise Blocked(f"Missing frozen contract {path} at {sha}")
        entry.update(revision=sha, sha256=digest(content))

    active = delivered(product, parent)
    for other in all_frozen(product, parent):
        if other.id == ref or other.id in active:
            continue
        conflicts = overlapping(changes, other.changes)
        if conflicts:
            raise Blocked(f"{ref} conflicts with {other.id}: {', '.join(sorted(conflicts))}")
    if original:
        for missing in original.tasks.keys() - tasks.keys():
            raise Invalid(f"Retain task {missing} with state cancelled")
        discovered = findings(product, original)
        decisions = data.get("decisions", [])
        for decision in sequence(decisions, "review decisions"):
            if not isinstance(decision, dict):
                raise Invalid("Review decisions must be mappings")
            finding = decision.get("finding")
            if finding and finding not in discovered:
                raise Invalid(f"Unknown finding {finding}")
            disposition = string(decision.get("decision"), "finding decision")
            string(decision.get("reason"), "decision explanation")
            if case := decision.get("case"):
                effect = changes.get(case)
                if not finding or not effect or effect.operation != "new" or effect.after.kind != "case":
                    raise Invalid("A case added in review must link to the finding and its new case ID")
            if disposition == "known-defect":
                effect = changes.get(decision.get("defect"))
                if not finding or not effect or not effect.after or effect.after.kind != "defect":
                    raise Invalid("A known defect decision needs its catalog defect and source finding")
                if value_of(effect.after, "Finding") != finding:
                    raise Invalid("The known defect must cite the source finding")
            decision.setdefault("actor", product.actor)
        data["previous"] = original.revision
        data["review"] = {"reason": reason, "actor": product.actor}

    data.update(schema=1, state="frozen", base=base, approved_by=product.actor)
    output = {f"{folder}/propose.yaml": yaml_bytes(data), **deltas}
    if original:
        output.update({name: None for name in original.deltas.keys() - deltas.keys()})
    sha = docs_commit(product, store, parent, output, f"docs: {'review' if review else 'freeze'} {ref}",
                      (f"{folder}/",))
    return {"proposal": ref, "state": "frozen", "revision": sha, "changes": sorted(changes)}
