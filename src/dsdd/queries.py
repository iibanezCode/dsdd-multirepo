"""Read-only status, validation, and selective catalog queries."""

from dataclasses import asdict
import shlex

from . import git, proposals, tasks
from .catalog import Catalog
from .errors import Blocked, Invalid
from .points import from_mapping
from .publish import read_mapping
from .storage import Store, digest, inside
from .testing import suites
from .workspace import Product


def action(command: str, *args: str, reason: str) -> dict:
    tokens = ["dsdd", *command.split(), *args]
    return {"id": "/".join([command.replace(" ", "-"), *args]), "command": shlex.join(tokens), "reason": reason}


def status(product: Product, store: Store, selected: str | None, task_id: str | None,
           repo_id: str | None, *, next_only=False):
    if repo_id:
        product.resolve_repo(repo_id)
    head = product.docs.head()
    delivered = proposals.delivered(product, head)
    agreements = [proposals.frozen(product, selected)] if selected else [
        proposal for proposal in proposals.all_frozen(product, head) if proposal.id not in delivered
    ]
    loaded = read_mapping(product.root, head, "specs/_map.yaml", {"modules": {}})
    rows = []
    eligible = []
    upcoming = []
    for p in agreements:
        ordered = sorted(p.tasks.values(), key=lambda task: -task.get("priority", 0))
        for definition in ordered:
            key = definition["id"]
            if task_id and key != task_id:
                continue
            for repo in definition["repos"]:
                if repo_id and repo_id != repo:
                    continue
                repository = product.resolve_repo(repo)
                state, sha = tasks.task_status(product, p, key, repository)
                reasons = tasks.blockers(product, p, definition, repository) if state not in {"cancelled", "integrated"} else []
                mapping = {"pending": "plan", "planning": "plan", "draft": "plan",
                           "planned": "implement", "implementing": "implement", "implemented": "integrate"}
                row = {"proposal": p.id, "task": key, "repo": repo, "state": state,
                       "commit": sha, "blockers": [{"message": reason, "actor": product.actor} for reason in reasons]}
                if not reasons and state in mapping:
                    item = action(mapping[state], p.id, key, repo,
                                  reason=f"{key} is {state} in {repo}")
                    row["action"] = item
                    (eligible if state == "pending" else upcoming).append(item)
                rows.append(row)
    operations = [{"id": op["id"], "command": op["command"], "state": op["state"],
                   "blocker": op.get("blocker"), "pending": op.get("pending"),
                   "action": action("resume", op["id"], reason="Continue a saved operation")}
                  for op in store.operations(product.root)]
    relevant_findings = {}
    for p in agreements:
        closed = {entry.get("finding") for entry in p.data.get("decisions", [])
                  if entry.get("decision") not in {"deferred", "postponed"}}
        relevant_findings.update({key: value for key, value in proposals.findings(product, p).items()
                                  if key not in closed})
    return {"product": product.name, "proposal": selected, "task": task_id, "repo": repo_id,
            "modules": loaded["modules"], "tasks": rows, "operations": operations,
            "actions": eligible if next_only else [*eligible, *upcoming],
            "recommended": eligible[0] if eligible else None, "findings": list(relevant_findings.values())}


def validate(product: Product, store: Store, selected: str | None, task_id: str | None, repo_id: str | None):
    head = product.docs.head()
    working = Catalog.read(product.root)
    diagnostics = [asdict(item) for item in working.diagnostics]
    try:
        suites.configured(product, product.heads())
        raw = read_mapping(product.root, head, "specs/_points.yaml", {"points": []})
        from_mapping(raw["points"])
    except (Invalid, Blocked) as error:
        diagnostics.append({"code": "configuration", "message": str(error),
                            "scope": product.name, "severity": "error"})
    result = status(product, store, selected, task_id, repo_id)
    plans_checked = set()
    for row in result["tasks"]:
        if row["state"] in {"implemented", "integrated"}:
            scope = f"{row['proposal']}/{row['task']}/{row['repo']}"
            repository = product.resolve_repo(row["repo"])
            plan_path = tasks.record_path(row["proposal"], row["task"])
            plan = read_mapping(repository.path, row["commit"], plan_path, {})
            for evidence in plan.get("local_attempts", []):
                attempt = evidence.get("attempt")
                if attempt in plans_checked or not evidence.get("artifact_dir"):
                    continue
                plans_checked.add(attempt)
                for name, checksum in evidence["reports"].items():
                    report = inside(store.path, evidence["artifact_dir"] + "/" + name)
                    if not report.is_file() or digest(report.read_bytes()) != checksum:
                        diagnostics.append({"code": "changed-local-evidence", "scope": scope, "severity": "error",
                                            "message": f"Local attempt {attempt} has missing or changed JUnit"})
        for blocker in row["blockers"]:
            diagnostics.append({"code": "task-blocked", "message": blocker["message"],
                                "scope": f"{row['proposal']}/{row['task']}/{row['repo']}", "severity": "error"})
    return {"product": product.name, "valid": not diagnostics, "diagnostics": diagnostics, "actions": result["actions"]}


def show(product: Product, identifier: str | None, proposal: str | None,
         task: str | None, repo: str | None, *, literal=False, base=False):
    if repo and task and proposal:
        frozen, repository, definition = tasks.task_context(product, proposal, task, repo)
        branch = proposals.task_ref(proposal, task)
        sha = git.resolve(repository.path, branch, required=False) or repository.head()
        return {"proposal": proposal, "task": definition, "repo": repo, "commit": sha,
                "plan": tasks.state_at(frozen, repository, task, sha)}
    if proposal:
        frozen = proposals.frozen(product, proposal)
        if literal:
            return {"proposal": proposal, "revision": frozen.revision,
                    "delta": {path: text.decode() for path, text in frozen.deltas.items()}}
        catalog = Catalog.read(product.root, frozen.base)
        if not base:
            changes = frozen.changes
            if identifier:
                if identifier not in changes and identifier not in catalog.items:
                    raise Invalid(f"Unknown ID {identifier}")
                change = changes.get(identifier)
                item = catalog.items.get(identifier)
                return {"id": identifier, "revision": frozen.revision,
                        "operation": change.operation if change else "unchanged",
                        "before": change.before.render() if change and change.before else item.render() if item and not change else None,
                        "after": change.after.render() if change and change.after else item.render() if item and not change else None}
            return {"proposal": proposal, "revision": frozen.revision, "base": frozen.base,
                    "changes": {key: effect.operation for key, effect in changes.items()}}
    else:
        catalog = Catalog.read(product.root)
    if not identifier:
        return {"product": product.name, "modules": list(catalog.documents), "ids": sorted(catalog.items),
                "diagnostics": [asdict(item) for item in catalog.diagnostics]}
    item = catalog.items.get(identifier)
    if item is None:
        if identifier in catalog.documents:
            return {"module": identifier, "items": [key for key, entry in catalog.items.items() if entry.module == identifier],
                    "text": catalog.documents[identifier].text,
                    "diagnostics": [asdict(d) for d in catalog.documents[identifier].diagnostics]}
        if identifier in catalog.retired:
            return {"id": identifier, "state": "retired"}
        raise Invalid(f"Unknown ID {identifier}")
    return {"id": identifier, "module": item.module, "line": item.line, "text": item.render(),
            "diagnostics": [asdict(d) for d in catalog.diagnostics if identifier in d.message]}
