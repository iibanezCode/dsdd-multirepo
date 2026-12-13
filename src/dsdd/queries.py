"""Read-only status, validation, and selective catalog queries."""

from dataclasses import asdict
import shlex

from . import git, proposals, tasks, version, workspace
from .catalog import Catalog
from .errors import Blocked, Invalid
from .points import from_mapping
from .publish import read_mapping
from .storage import Store, digest, inside
from .suite_runner import suites
from .workspace import Product


def action(command: str, *args: str, reason: str) -> dict:
    tokens = ["workflow.py", *command.split(), *args]
    return {"id": "/".join([command.replace(" ", "-"), *args]), "command": shlex.join(tokens), "reason": reason}


def sprint_progress(product: Product, proposal: proposals.Proposal) -> list[dict]:
    groups = proposals.sprint_groups(proposal.data, proposal.tasks)
    states = {}
    for group in groups:
        for task, repo in group["tasks"]:
            repository = product.resolve_repo(repo)
            states[task, repo] = tasks.task_status(product, proposal, task, repository)
    result = []
    for index, group in enumerate(groups):
        members = [{"task": task, "repo": repo, "state": states[task, repo][0],
                    "commit": states[task, repo][1]} for task, repo in group["tasks"]]
        commits = {}
        for member in members:
            if member["state"] == "integrated":
                repo = member["repo"]
                commits[repo] = {"sha": member["commit"], "includes_later_sprint": any(
                    later_repo == repo and states[later_task, later_repo][0] == "integrated"
                    for later in groups[index + 1:] for later_task, later_repo in later["tasks"])}
        result.append({"id": group["id"], "implicit": proposal.data.get("sprints") is None,
                       "tasks": members, "ready_to_test": bool(members) and all(
                           member["state"] == "integrated" for member in members),
                       "commits": commits})
    return result


def status(product: Product, store: Store, selected: str | None, task_id: str | None,
           repo_id: str | None, *, next_only=False):
    if repo_id:
        product.resolve_repo(repo_id)
    head = product.docs.head()
    delivered = proposals.delivered(product, head)
    agreements = [proposals.frozen(product, selected)] if selected else [
        proposal for proposal in proposals.all_frozen(product, head) if proposal.id not in delivered
    ]
    loaded = read_mapping(product.root, head, "specs/_map.yaml", {"spec_modules": {}})
    sprint_rows = [{"proposal": p.id, "sprints": sprint_progress(product, p)} for p in agreements]
    for group in sprint_rows:
        for sprint in group["sprints"]:
            if sprint["ready_to_test"]:
                sprint["push_reminders"] = workspace.push_reminders(product, sprint["commits"].keys())
    sprint_states = {(entry["proposal"], member["task"], member["repo"]):
                     (member["state"], member["commit"])
                     for entry in sprint_rows for sprint in entry["sprints"]
                     for member in sprint["tasks"]}
    rows = []
    eligible = []
    upcoming = []
    recorded_findings = {}

    def findings_of(proposal):
        # One read per proposal: every task and repository shares the same record set.
        if proposal.id not in recorded_findings:
            recorded_findings[proposal.id] = proposals.findings(product, proposal)
        return recorded_findings[proposal.id]

    for p in agreements:
        ordered = sorted(p.tasks.values(), key=lambda task: -task.get("priority", 0))
        for definition in ordered:
            key = definition["id"]
            if task_id and key != task_id:
                continue
            for repo in [definition["repo"]]:
                if repo_id and repo_id != repo:
                    continue
                repository = product.resolve_repo(repo)
                state, sha = sprint_states[p.id, key, repo]
                reasons = tasks.blockers(product, p, definition, repository, findings_of(p)) if state not in {"cancelled", "integrated"} else []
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
        relevant_findings.update({key: value for key, value in findings_of(p).items()
                                  if key not in closed})
    recorded = product.harness
    executed = version.current()
    harness = {"recorded": recorded, "executed": executed}
    if recorded:
        harness["version_changed"] = recorded.get("version") != executed["version"]
    return {"product": product.name, "proposal": selected, "task": task_id, "repo": repo_id,
            "harness": harness,
            "spec_modules": loaded["spec_modules"], "tasks": rows, "sprints": sprint_rows, "operations": operations,
            "actions": eligible if next_only else [*eligible, *upcoming],
            "recommended": eligible[0] if eligible else None, "findings": list(relevant_findings.values())}


def validate(product: Product, store: Store, selected: str | None, task_id: str | None, repo_id: str | None):
    head = product.docs.head()
    working = Catalog.read(product.root, head)
    diagnostics = [asdict(item) for item in working.diagnostics]
    try:
        product = workspace.at_commit(product, head)
        available = suites.configured(product, head)
        raw = read_mapping(product.root, head, "specs/_points.yaml", {"points": []})
        catalog_points = from_mapping(raw["points"])
        delivered = proposals.delivered(product, head)
        pending = [p for p in proposals.all_frozen(product, head)
                   if p.id not in delivered and (not selected or p.id == selected)]
        sources = [("catalog", catalog_points)] + [(f"proposal/{p.id}", p.points) for p in pending]
        for origin, points in sources:
            for point in points.values():
                for link in point.links:
                    if (link.repo, link.suite) not in available:
                        diagnostics.append({"code": "missing-suite", "scope": f"{origin}/{point.key}",
                                            "severity": "error",
                                            "message": f"{point.key}: missing suite {link.repo}/{link.suite}"})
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
                log = inside(store.path, evidence["artifact_dir"] + "/suite.log")
                if not evidence.get("log") or not log.is_file() or digest(log.read_bytes()) != evidence["log"]:
                    diagnostics.append({"code": "changed-local-evidence", "scope": scope, "severity": "error",
                                        "message": f"Local attempt {attempt} has a missing or changed log"})
        for blocker in row["blockers"]:
            diagnostics.append({"code": "task-blocked", "message": blocker["message"],
                                "scope": f"{row['proposal']}/{row['task']}/{row['repo']}", "severity": "error"})
    return {"product": product.name, "valid": not diagnostics, "diagnostics": diagnostics, "actions": result["actions"]}
