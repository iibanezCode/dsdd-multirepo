"""Task worktrees, independently verified plans, and SHA-bound integration."""

from pathlib import Path
import re

from . import agents, contracts, git, proposals, scope
from .errors import Blocked, Invalid
from .points import evaluate
from .publish import read_mapping
from .storage import Store, digest, identifier, inside, relative_path, sequence, string, yaml_bytes, yaml_data
from .testing import suites
from .workspace import Product, Repo


def record_path(ref: str, task: str):
    return f"{proposals.task_prefix(ref, task)}/plan.yaml"


def task_context(product: Product, ref: str, task: str, repo: str):
    proposal = proposals.frozen(product, ref)
    repository = product.resolve_repo(repo)
    definition = proposal.tasks.get(task)
    if not definition or repo not in definition["repos"]:
        raise Invalid(f"{ref}/{task} has no task in {repo}")
    if definition.get("state") == "cancelled":
        raise Blocked(f"{ref}/{task} is cancelled")
    return proposal, repository, definition


def state_at(proposal: proposals.Proposal, repo: Repo, task: str, sha: str | None):
    return read_mapping(repo.path, sha, record_path(proposal.id, task)) if sha else None


def task_status(product: Product, proposal: proposals.Proposal, task: str, repo: Repo) -> tuple[str, str | None]:
    definition = proposal.tasks[task]
    if definition.get("state") == "cancelled":
        return "cancelled", None
    branch = proposals.task_ref(proposal.id, task)
    head = git.resolve(repo.path, branch, required=False)
    state = state_at(proposal, repo, task, head)
    integrated = state_at(proposal, repo, task, repo.head())
    if integrated and integrated.get("state") == "implemented" and (head is None or git.ancestor(repo.path, head, repo.head())):
        return "integrated", repo.head()
    return (state["state"] if state else "planning" if head else "pending"), head


def blockers(product: Product, proposal: proposals.Proposal, definition: dict, repo: Repo) -> list[str]:
    resolved = {decision.get("finding") for decision in proposal.data.get("decisions", [])}
    out = [
        f"{need} must be integrated into {repo.name}"
        for need in definition.get("depends_on", [])
        if repo.name in proposal.tasks[need]["repos"]
        and task_status(product, proposal, need, repo)[0] != "integrated"
    ]
    for finding in proposals.findings(product, proposal).values():
        if finding["id"] in resolved or not finding.get("blocks"):
            continue
        if [definition["id"], repo.name] in finding.get("affected", []) and not finding.get("phase"):
            out.append(f"{finding['id']}: {finding['summary']}")
    return out


def _worktree(product: Product, store: Store, proposal: proposals.Proposal, repo: Repo, task: str,
              *, create=False) -> Path:
    branch = proposals.task_ref(proposal.id, task)
    existing = [tree.path for tree in git.worktrees(repo.path) if tree.branch == branch]
    if existing:
        target = existing[0]
        if git.common(target) != git.common(repo.path) or git.head_ref(target) != branch:
            raise Blocked(f"Unexpected task checkout: {target}")
        return target
    target = inside(store.path, f"tasks/{product.key}/{proposal.id}/{task}/{repo.name}")
    target.parent.mkdir(parents=True, exist_ok=True)
    head = git.resolve(repo.path, branch, required=False)
    if not head and not create:
        raise Blocked(f"{proposal.id}/{task}/{repo.name} has no local plan")
    short = branch.removeprefix("refs/heads/")
    if head:
        git.run(repo.path, "worktree", "add", str(target), short)
    else:
        git.run(repo.path, "worktree", "add", "-b", short, str(target), repo.head())
    return target


def _agreement(proposal: proposals.Proposal, definition: dict) -> str:
    cases = set(definition.get("cases", []))
    contracts = {p.contract for p in proposal.points.values() if p.case in cases and p.contract}
    return digest([definition,
                   {key: repr(change) for key, change in proposal.changes.items() if key in cases},
                   {key: repr(point) for key, point in proposal.points.items() if point.case in cases},
                   {key: proposal.contracts[key] for key in contracts}])


def _paths(data: dict) -> list[str]:
    allowed = []
    distinct = set()
    for phase in sequence(data.get("phases"), "plan phases"):
        if not isinstance(phase, dict):
            raise Invalid("Plan phases must be mappings")
        key = identifier(phase.get("id"), "phase ID")
        if key in distinct:
            raise Invalid(f"Duplicate phase {key}")
        distinct.add(key)
        string(phase.get("goal"), f"{key} goal")
        allowed.extend(relative_path(path, f"{key} path") for path in sequence(phase.get("paths"), "phase paths"))
        sequence(phase.get("tests", []), "phase tests")
        dependencies = sequence(phase.get("artifacts", []), "phase artifacts")
        for needs in dependencies:
            if not isinstance(needs, dict):
                raise Invalid("Artifact dependencies must be mappings")
            identifier(needs.get("repo"), "artifact repo")
            relative_path(needs.get("path"), "artifact path")
            string(needs.get("commit"), "artifact revision")
        if phase.get("changes_data") and not all(phase.get(key) for key in ("previous_states", "transformation", "tests")):
            raise Invalid(f"{key}: define previous states, transformation, and tests for persisted data")
    for entry in sequence(data.get("evidence", []), "plan evidence references"):
        if not isinstance(entry, dict):
            raise Invalid("Evidence references must be mappings")
        identifier(entry.get("requirement"), "evidence requirement", r"[A-Z][A-Z0-9]*-R[0-9]{2}")
        relative_path(entry.get("path"), "evidence path")
        if type(entry.get("line")) is not int or entry["line"] < 1:
            raise Invalid("Evidence line must be a positive integer")
        if entry.get("symbol"):
            string(entry["symbol"], "evidence symbol")
    if not distinct:
        raise Invalid("A plan needs at least one phase")
    return list(dict.fromkeys(allowed))


def _write_record(cwd: Path, target: str, data: dict, message: str):
    path = inside(cwd, target)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(yaml_bytes(data))
    return git.commit(cwd, [target], message)


def plan(product: Product, store: Store, operation: dict, ref: str, task: str, repo: str, *,
         file: Path | None, close: bool):
    proposal, repository, definition = task_context(product, ref, task, repo)
    pending = blockers(product, proposal, definition, repository)
    if pending:
        raise Blocked("\n".join(pending))
    cwd = _worktree(product, store, proposal, repository, task, create=True)
    current = git.resolve(cwd, "HEAD")
    filename = record_path(ref, task)
    old = state_at(proposal, repository, task, current)
    if old and old.get("state") == "implemented":
        raise Blocked(f"{ref}/{task}/{repo} has been implemented")
    if not git.clean(cwd):
        raise Blocked(f"Commit or preserve changes in the task checkout first: {cwd}")
    base = repository.head()
    if old and old["base"] != base and not git.ancestor(repository.path, base, current):
        # The previous plan only contains docs. A separate merge preserves the plan history.
        merge = git.merge_candidate(repository.path, current, base, f"merge: refresh {task} plan base")
        git.publish(repository.path, proposals.task_ref(ref, task), current, merge)
    snapshot = {"proposal": ref, "revision": proposal.revision, "base": base, "repo": repo,
                "task": definition, "cases": sorted(
                    key for key in proposal.changes if key in definition.get("cases", [])
                ), "contracts": proposal.contracts, "path": filename}
    if file:
        data = yaml_data(file.read_bytes(), str(file))
    elif old:
        data = old.copy()
    else:
        role = "plan-drafter"
        result = agents.completed(agents.invoke(store, operation, role,
                                                snapshot, repository.path), operation, role)
        files = result["files"]
        if len(files) != 1 or files[0]["path"] != filename:
            raise Blocked(f"Planner must return {filename}")
        data = yaml_data(files[0]["content"], filename)
    paths = _paths(data)
    if not paths:
        raise Invalid("Plan needs at least one authorized implementation path")
    data.update(schema=1, repo=repo, task=task, proposal=ref, revision=proposal.revision,
                base=base, agreement=_agreement(proposal, definition), state="draft")
    if close:
        role = "plan-verifier"
        previous_phases = {phase["id"]: phase for phase in old["phases"]} if old else {}
        changed = git.changed(repository.path, old["base"], base) if old and old["base"] != base else set()
        same_agreement = old and old.get("agreement") == data["agreement"]
        complete = []
        verified = []
        for phase in data["phases"]:
            phase_id = phase["id"]
            unaffected = (same_agreement and old["state"] in {"planned", "implementing"}
                          and previous_phases.get(phase_id) == phase
                          and not any(scope.includes(name, phase["paths"]) for name in changed))
            if unaffected and phase_id in old.get("completed_phases", []):
                complete.append(phase_id)
            if not unaffected:
                verified.append(phase_id)
        if verified:
            result = agents.invoke(store, operation, role,
                                   {**snapshot, "verify_phases": verified}, repository.path,
                                   artifacts={"plan.yaml": yaml_bytes(data).decode()})
            agents.completed(result, operation, role)
        data["completed_phases"] = complete
        data["state"] = "implementing" if complete else "planned"
    commit = _write_record(cwd, filename, data, f"docs: {'close' if close else 'draft'} {task} plan")
    return {"proposal": ref, "task": task, "repo": repo, "state": data["state"],
            "worktree": str(cwd), "commit": commit}


def implement(product: Product, store: Store, operation: dict, ref: str, task: str, repo: str,
              *, retry: bool, selected_phase: str | None = None):
    proposal, repository, definition = task_context(product, ref, task, repo)
    pending = blockers(product, proposal, definition, repository)
    if pending:
        raise Blocked("\n".join(pending))
    cwd = _worktree(product, store, proposal, repository, task)
    current = git.resolve(cwd, "HEAD")
    data = state_at(proposal, repository, task, current)
    if not data or data["state"] not in {"planned", "implementing", "implemented"}:
        raise Blocked(f"{ref}/{task}/{repo} needs a closed plan")
    if data["state"] == "implemented" and git.clean(cwd) and data["agreement"] == _agreement(proposal, definition):
        return {"proposal": ref, "task": task, "repo": repo, "state": "implemented", "commit": current}
    if data["agreement"] != _agreement(proposal, definition):
        raise Blocked(f"The agreement for {task} changed. Reverify its plan.")
    allowed = _paths(data)
    base = repository.head()
    if data["base"] != base and any(
        name == p or name.startswith(p + "/") for name in git.changed(repository.path, data["base"], base) for p in allowed
    ):
        raise Blocked("Integration changes affect this plan. Reverify the affected phases.")
    remaining = {phase["id"]: phase for phase in data["phases"]
                 if phase["id"] not in data.get("completed_phases", [])}
    if selected_phase and selected_phase not in {phase["id"] for phase in data["phases"]}:
        raise Invalid(f"Unknown phase {selected_phase}")
    impediments = {}
    ready_phases = []
    resolved = {decision.get("finding") for decision in proposal.data.get("decisions", [])}
    local_findings = proposals.findings(product, proposal)
    for phase_id, phase in remaining.items():
        reasons = []
        for entry in phase.get("artifacts", []):
            dependency = product.resolve_repo(entry["repo"])
            sha = git.resolve(dependency.path, entry["commit"], required=False)
            if not sha or git.blob(dependency.path, sha, entry["path"]) is None:
                reasons.append(f"missing artifact {entry['repo']}/{entry['path']}")
        for finding in local_findings.values():
            if finding.get("phase") == phase_id and finding["id"] not in resolved and finding.get("blocks"):
                if [task, repo] in finding.get("affected", []):
                    reasons.append(f"{finding['id']}: {finding['summary']}")
        if reasons:
            impediments[phase_id] = reasons
        elif not selected_phase or selected_phase == phase_id:
            ready_phases.append(phase_id)
    if remaining and not ready_phases:
        ids = [selected_phase] if selected_phase else list(impediments)
        reasons = [f"{phase_id}: {reason}" for phase_id in ids for reason in impediments.get(phase_id, [])]
        raise Blocked("\n".join(reasons) or "No pending phase matches this request")
    allowed = list(dict.fromkeys(path for phase_id in ready_phases for path in remaining[phase_id]["paths"]))
    scoped_contracts = {
        point.contract: proposal.contracts[point.contract] for point in proposal.points.values()
        if point.case in definition.get("cases", []) and point.contract and repo in point.participants
    }
    input_keys = {"proposal": ref, "repo": repo, "task": task, "revision": proposal.revision,
                  "plan": data, "phases": ready_phases, "paths": allowed,
                  "worktree_base": current, "contracts": scoped_contracts}
    ready = operation["steps"].get("code")
    if not remaining:
        candidate = current
    elif ready and ready["commit"] == current and ready.get("phases") == ready_phases:
        candidate = current
    else:
        previous_sync = operation["steps"].get("contracts", {})
        owned = set(previous_sync.get("paths", [])) if previous_sync.get("base") == current else set()
        dirty = scope.changed(cwd) - owned
        previous_request = operation["steps"].get("code-request")
        if dirty and previous_request != {"base": current, "paths": allowed}:
            raise Blocked(f"Review local changes in the task checkout before starting: {cwd}")
        unauthorized = set(dirty) - {name for name in dirty if scope.includes(name, allowed)}
        if unauthorized:
            raise Blocked(f"Task checkout has changes outside the requested scope: {', '.join(sorted(unauthorized))}")
        contract_paths = contracts.synchronize(product, cwd, scoped_contracts)
        operation["steps"]["contracts"] = {"base": current, "paths": contract_paths}
        store.save_operation(operation)
        with_contracts = sorted(set(allowed) | set(contract_paths))
        input_keys["paths"] = with_contracts
        role = "implement"
        operation["steps"]["code-request"] = {"base": current, "paths": allowed}
        result = agents.invoke(store, operation, role, input_keys, cwd)
        agents.completed(result, operation, role)
        if git.resolve(cwd, "HEAD") != current or git.head_ref(cwd) != proposals.task_ref(ref, task):
            raise Blocked("Implementation agent moved the task checkout or its branch")
        for change in result["files"]:
            name = relative_path(change["path"], "implementation file")
            if diagnostic := scope.check(cwd, name, allowed):
                raise Blocked(diagnostic.message)
            target = inside(cwd, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(change["content"])
        changed = scope.changed(cwd)
        outside = scope.diagnostics(cwd, with_contracts)
        if outside:
            raise Blocked("\n".join(message.message for message in outside))
        if result["findings"]:
            raise Blocked("Resolve implementation findings before marking the task implemented:\n" + "\n".join(result["findings"]))
        candidate = git.commit(cwd, sorted(changed), f"feat: implement {task}") if changed else current
        operation["steps"]["code"] = {"commit": candidate, "phases": ready_phases}
        store.save_operation(operation)
    data["completed_phases"] = list(dict.fromkeys([*data.get("completed_phases", []), *ready_phases]))
    if set(remaining) - set(ready_phases):
        data["state"] = "implementing"
        checkpoint = _write_record(cwd, record_path(ref, task), data, f"docs: record {task} phase progress")
        return {"proposal": ref, "task": task, "repo": repo, "state": "implementing", "commit": checkpoint,
                "completed_phases": data["completed_phases"], "phase_blockers": impediments}
    requested = [p for p in proposal.points.values()
                 if p.case in definition.get("cases", []) and p.mode == "automated"
                 and any(link.repo == repo for link in p.links)]
    candidates = {**product.heads(), repo: candidate}
    for contract in scoped_contracts.values():
        contracts.verify(product, contract, candidates, (repo,))
    configured = suites.configured(product, {repo: candidate})
    evidence = {}
    for point in requested:
        for link in (test for test in point.links if test.repo == repo):
            key = (repo, link.suite)
            if key not in configured:
                raise Blocked(f"Missing suite {repo}/{link.suite} for {point.key}")
            # A local suite attempt can support every point whose inputs it contains.
            scope_contracts = {p.contract: proposal.contracts[p.contract] for p in requested if p.contract and
                               any(test.repo == repo and test.suite == link.suite for test in p.links)}
            if key not in evidence:
                evidence[key] = suites.execute(store, product, f"{product.key}-{ref}-{task}-{repo}",
                                               configured[key], candidates, scope_contracts, retry=retry)
    unresolved = [p.key for p in requested if evaluate(p, evidence, {}, local_repo=repo) != "passed"]
    if unresolved:
        raise Blocked(f"Local verification is incomplete: {', '.join(unresolved)}")
    data.update(state="implemented", tested=candidate,
                local_attempts=[{"attempt": x["id"], "inputs": x["inputs"], "reports": x["reports"],
                                 "artifact_dir": x["artifact_dir"]}
                                for x in evidence.values()])
    sha = _write_record(cwd, record_path(ref, task), data, f"docs: record {task} implementation")
    return {"proposal": ref, "task": task, "repo": repo, "state": "implemented", "commit": sha}


def finding(product: Product, store: Store, ref: str, task: str, repo: str, *,
            summary: str, evidence: str, blocking: bool, affected: list[tuple[str, str]],
            phase: str | None = None):
    proposal, repo_obj, definition = task_context(product, ref, task, repo)
    cwd = _worktree(product, store, proposal, repo_obj, task)
    target = f"{proposals.task_prefix(ref, task)}/findings.yaml"
    head = git.resolve(cwd, "HEAD")
    data = read_mapping(cwd, head, target, {"findings": []})
    if phase is not None:
        plan = state_at(proposal, repo_obj, task, head)
        if not plan or phase not in {entry["id"] for entry in plan["phases"]}:
            raise Invalid(f"Unknown finding phase {phase}")
    for key, name in affected:
        if key not in proposal.tasks or name not in proposal.tasks[key]["repos"]:
            raise Invalid(f"Unknown affected task {key}/{name}")
    entry = {"id": f"{repo}-{task}-F{len(data['findings']) + 1:02d}", "summary": string(summary, "finding summary"),
             "evidence": string(evidence, "finding evidence"), "repo": repo, "task": task,
             "source": head, "affected": [list(scope) for scope in (affected or [(task, repo)])],
             "blocks": blocking, "actor": product.actor, **({"phase": phase} if phase else {})}
    data["findings"].append(entry)
    sha = _write_record(cwd, target, data, f"docs: record finding {entry['id']}")
    archive = f"refs/dsdd/archived/{ref}/{task}/{repo}"
    git.run(repo_obj.path, "update-ref", archive, sha)
    return {"finding": entry, "commit": sha, "archive": archive}


def _migrations(path: Path, candidate: str):
    migrations = {}
    for name in git.files(path, candidate):
        parts = name.split("/")
        if not {"migrations", "versions"} & set(parts[:-1]):
            continue
        match = re.match(r"^(\d+)[_-].*\.(sql|py)$", parts[-1])
        if match:
            key = ("/".join(parts[:-1]), int(match[1]))
            if key in migrations:
                raise Blocked(f"Duplicate migration number: {migrations[key]} and {name}")
            migrations[key] = name


def integrate(product: Product, store: Store, ref: str, task: str, repo: str, approval: str | None):
    proposal, repository, definition = task_context(product, ref, task, repo)
    pending = blockers(product, proposal, definition, repository)
    if pending:
        raise Blocked("\n".join(pending))
    branch = proposals.task_ref(ref, task)
    source = git.resolve(repository.path, branch)
    destination = repository.head()
    plan = state_at(proposal, repository, task, source)
    if not plan or plan["state"] != "implemented" or plan["agreement"] != _agreement(proposal, definition):
        raise Blocked(f"{ref}/{task}/{repo} needs current implementation evidence")
    tested = plan["tested"]
    if not git.ancestor(repository.path, tested, source) or any(
        not path.startswith(proposals.task_prefix(ref, task) + "/")
        for path in git.changed(repository.path, tested, source)
    ):
        raise Blocked("Task source has changed since local verification")
    token = digest([ref, task, repo, repository.branch, source, destination, product.actor])
    result = {"proposal": ref, "task": task, "repo": repo, "destination": repository.branch,
              "source_sha": source, "destination_sha": destination, "approval": token,
              "files": sorted(git.changed(repository.path, destination, source))}
    if approval is None:
        return {**result, "state": "approval-required"}
    if approval != token:
        raise Blocked("The approval does not match the current source and destination commits")
    with store.lock(f"{product.key}/integration/{repo}"):
        candidate = git.merge_candidate(repository.path, destination, source,
                                        f"merge: integrate {ref} {task}\n\nApproved by: {product.actor}")
        _migrations(repository.path, candidate)
        git.publish(repository.path, repository.branch, destination, candidate, {branch: source})
    return {**result, "state": "integrated", "commit": candidate, "approved_by": product.actor}
