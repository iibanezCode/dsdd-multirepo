"""Task worktrees, independently verified plans, and SHA-bound integration."""

from pathlib import Path
from dataclasses import asdict, replace
import json
import re
import uuid

from . import agents, contracts, git, plan_document, proposals, scope
from .errors import Blocked, Invalid
from .catalog import Effect
from .points import JUnit_name, Link, Point, evaluate, point_signature
from .publish import read_mapping
from .storage import Store, digest, identifier, inside, relative_path, sequence, string, yaml_bytes, yaml_data
from .suite_runner import suites
from .suite_runner.junit import read_junit
from .workspace import Product, Repo
from . import workspace


def record_path(ref: str, task: str):
    return f"{proposals.task_prefix(ref, task)}/plan.yaml"


def markdown_path(ref: str, task: str):
    return f"{proposals.task_prefix(ref, task)}/plan.md"


def task_context(product: Product, ref: str, task: str, repo: str):
    proposal = proposals.frozen(product, ref)
    repository = product.resolve_repo(repo)
    definition = proposal.tasks.get((task, repo))
    if not definition:
        raise Invalid(f"{ref}/{task} has no task in {repo}")
    if definition.get("state") == "cancelled":
        raise Blocked(f"{ref}/{task} is cancelled")
    return proposal, repository, definition


def state_at(proposal: proposals.Proposal, repo: Repo, task: str, sha: str | None):
    return read_mapping(repo.path, sha, record_path(proposal.id, task)) if sha else None


def task_status(product: Product, proposal: proposals.Proposal, task: str, repo: Repo) -> tuple[str, str | None]:
    definition = proposal.tasks[task, repo.name]
    if definition.get("state") == "cancelled":
        return "cancelled", None
    branch = proposals.task_ref(proposal.id, task)
    head = git.resolve(repo.path, branch, required=False)
    state = state_at(proposal, repo, task, head)
    integrated = state_at(proposal, repo, task, repo.head())
    if (integrated and integrated.get("state") == "implemented"
            and (head is None or git.ancestor(repo.path, head, repo.head()))
            and integration_approved(proposal, repo, task, repo.head(), integrated)):
        return "integrated", repo.head()
    return (state["state"] if state else "planning" if head else "pending"), head


def blockers(product: Product, proposal: proposals.Proposal, definition: dict, repo: Repo,
             findings: dict[str, dict] | None = None) -> list[str]:
    resolved = {decision.get("finding") for decision in proposal.data.get("decisions", [])
                if decision.get("decision") not in {"deferred", "postponed"}}
    out = [
        f"{need} must be implemented in {repo.name}"
        for need in definition.get("depends_on", [])
        if task_status(product, proposal, need, repo)[0] not in {"implemented", "integrated"}
    ]
    for finding in (findings if findings is not None else proposals.findings(product, proposal)).values():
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


def _agreement(proposal: proposals.Proposal, definition: dict, *, positions: bool = False) -> str:
    """Fingerprint of what a task agreed to: its definition, cases, points and contracts.

    Where an item sits in its delta is not part of the agreement: a review that adds evidence
    lines above a case moves it without changing it. ``positions`` reproduces the fingerprint
    that plans sealed before this rule carry.
    """
    cases = set(definition.get("cases", []))
    relevant = {key: point for key, point in proposal.points.items()
                if point.case in cases and definition["repo"] in point.participants}
    contracts = {p.contract for p in relevant.values() if p.contract}

    def shown(change):
        if positions:
            return repr(change)
        return repr(Effect(*(replace(item, line=0) if item else None for item in (change.before, change.after))))

    return digest([definition,
                   {key: shown(change) for key, change in proposal.changes.items() if key in cases},
                   {key: repr(point) for key, point in relevant.items()},
                   {key: proposal.contracts[key] for key in contracts}])


def agreement_matches(product, proposal: proposals.Proposal, definition: dict, plan: dict) -> bool:
    """Whether a sealed plan still holds the agreement of the current proposal."""
    sealed = plan.get("agreement")
    if sealed in (_agreement(proposal, definition), _agreement(proposal, definition, positions=True)):
        return True
    revision = plan.get("revision")
    if product is None or not isinstance(revision, str) or revision == proposal.revision:
        return False
    try:
        earlier = proposals.frozen(product, proposal.id, at=revision)
    except (Blocked, Invalid):
        return False
    before = plan.get("task_definition") or definition
    return (sealed == _agreement(earlier, before, positions=True)
            and _agreement(earlier, before) == _agreement(proposal, definition))


def _approved_integrations(repo: Repo, destination: str) -> list[tuple[str, str]]:
    """Sources and candidates of integrations approved for this history."""
    result = []
    for marker in git.refs(repo.path, "refs/dsdd/integrations/").values():
        try:
            record = json.loads(git.text(git.run(repo.path, "show", "-s", "--format=%B", marker)))
            source, candidate = record["source"], record["candidate"]
        except (KeyError, TypeError, ValueError, Blocked, Invalid):
            continue
        if (git.resolve(repo.path, source, required=False) and git.resolve(repo.path, candidate, required=False)
                and git.ancestor(repo.path, source, candidate) and git.ancestor(repo.path, candidate, destination)):
            result.append((source, candidate))
    return result


def _request_anchor(repository: Repo, request, allowed: list[str], current: str, findings_file: str) -> str:
    """Base that identifies the open code request of an implementation.

    Findings are recorded as commits on the task branch while the agent works: they move HEAD but
    change no code. The request keeps its original base while only that file changed since, so the
    agent's result still matches it. Any other change since the request needs review as before.
    """
    base = request.get("base") if isinstance(request, dict) else None
    if not isinstance(base, str) or base == current or request.get("paths") != allowed:
        return current
    try:
        if not git.ancestor(repository.path, base, current):
            return current
        return base if git.changed(repository.path, base, current) <= {findings_file} else current
    except Blocked:
        return current


def _dependency_changes_approved(repo: Repo, tested: str, destination: str, paths: set[str]) -> bool:
    """Check that files a dependency tested differ only through approved integrations."""
    approved = _approved_integrations(repo, destination)
    sources = [source for source, _ in approved]
    candidates = [candidate for _, candidate in approved]

    def covered(commit: str, allowed: list[str]) -> bool:
        return any(commit == other or git.ancestor(repo.path, commit, other) for other in allowed)

    for path in paths:
        if git.blob(repo.path, destination, path) == git.blob(repo.path, tested, path):
            continue
        commits = git.text(git.run(repo.path, "rev-list", "--full-history",
                                   f"{tested}..{destination}", "--", path)).split()
        if not commits:
            return False
        for commit in commits:
            parents = git.text(git.run(repo.path, "rev-list", "--parents", "-n", "1", commit)).split()[1:]
            if not covered(commit, candidates if len(parents) > 1 else sources):
                return False
    return True


def integration_approved(proposal, repo, task, candidate, plan):
    prefix = f"refs/dsdd/integrations/{proposal.id}/{task}/{repo.name}/"
    for ref, marker in git.refs(repo.path, prefix).items():
        try:
            record = json.loads(git.text(git.run(repo.path, "show", "-s", "--format=%B", marker)))
            token = digest([proposal.id, task, repo.name, record["branch"], record["source"],
                            record["destination"], record["actor"]])
            marker_parent = git.resolve(repo.path, f"{marker}^1", required=False)
            if (ref != prefix + token or record.get("approval") != token
                    or marker_parent != record["candidate"]
                    or not git.ancestor(repo.path, record["candidate"], candidate)
                    or not git.ancestor(repo.path, record["source"], record["candidate"])
                    or not git.ancestor(repo.path, record["destination"], record["candidate"])):
                continue
            approved = state_at(proposal, repo, task, record["source"])
            if approved == plan:
                return True
        except (KeyError, TypeError, ValueError, Blocked, Invalid):
            continue
    return False


def agreement_usable(proposal, definition, plan, repo, replacement_ready=None, product=None):
    if agreement_matches(product, proposal, definition, plan):
        return True
    if plan.get("task_definition") != definition:
        return False
    cases = set(definition.get("cases", []))
    if not cases:
        return False
    replacement_ready = replacement_ready or (lambda task_id, other: True)
    covered = set()
    for (task_id, name), other in proposal.tasks.items():
        if (name == repo and task_id != definition["id"] and other.get("state") != "cancelled"
                and definition["id"] in other.get("addresses", [])
                and replacement_ready(task_id, other)):
            covered.update(other.get("cases", []))
    return cases <= covered


def _suite_links(points, repo: str, suite_name: str) -> list[Link]:
    return list(dict.fromkeys(link for point in points for link in point.links
                              if link.repo == repo and link.suite == suite_name))


def _check_recorded_selection(label: str, attempt: str, suite, recorded: dict, links: list[Link]) -> None:
    """A recorded selective attempt must agree with the deterministic part of the selection."""
    if suite.select is None or not isinstance(recorded, dict) or recorded.get("mode") != "linked":
        raise Blocked(f"{label}: local attempt {attempt} records a selection its suite does not allow")
    files, reason = suites.map_links(suite.select, links)
    listed = recorded.get("files")
    if (files is None or not isinstance(listed, list) or not set(files) <= set(listed)
            or recorded.get("guard") != list(suite.select.guard)):
        raise Blocked(f"{label}: local attempt {attempt} has an incoherent selection"
                      + (f" ({reason})" if reason else ""))


def _last_repo_task(product: Product, proposal: proposals.Proposal, repository: Repo, task: str) -> bool:
    """True when no other non-cancelled task of the repository is still unimplemented."""
    for (other, name), definition in proposal.tasks.items():
        if name != repository.name or other == task or definition.get("state") == "cancelled":
            continue
        if task_status(product, proposal, other, repository)[0] not in {"implemented", "integrated"}:
            return False
    return True


def _check_selected_tests(selection: dict | None, attempt: dict, links: list[Link]) -> None:
    """Name the linked tests a selective run failed to report, instead of a generic pending."""
    if not selection or selection.get("mode") != "linked":
        return
    reported = {(test["classname"], JUnit_name(test["name"])) for test in attempt.get("tests", [])}
    missing = [f"{link.classname}::{link.name}" for link in links
               if (link.classname, JUnit_name(link.name)) not in reported]
    if missing:
        extra = f" (attempt: {attempt['diagnostic']})" if attempt.get("diagnostic") else ""
        raise Blocked(f"Local verification is incomplete: selected test missing in JUnit: {', '.join(missing)}{extra}")


def _decide_selection(store, operation, namespace, suite, links, *, retry, full_suite, compute):
    """The selection of an attempt, kept across `resume` (operation) and `--retry` (store).

    The saved decision is reused only while the deterministic part still holds: every file
    mapped from the current links must be among the saved ones and the guard must match
    the definition. Otherwise it is recomputed and the reason is recorded.
    """
    if suite.select is None:
        return None
    name = f"selections/{namespace}/{suite.name}.json"
    steps = operation["steps"].setdefault("selection", {})
    saved = steps.get(suite.name) or (store.read(name) if retry else None)
    discarded = None
    if saved and not full_suite:
        if saved.get("mode") == "full":
            return saved
        files, _ = suites.map_links(suite.select, links)
        if (files is not None and isinstance(saved.get("files"), list) and set(files) <= set(saved["files"])
                and saved.get("guard") == list(suite.select.guard)):
            return saved
        discarded = "saved selection is not coherent with the current links or guard"
    decision = compute()
    if discarded:
        decision = {**decision, "recomputed": discarded}
    steps[suite.name] = decision
    store.save_operation(operation)
    store.write(name, decision)
    return decision


def verify_local_evidence(product, store, proposal, repository, task, plan):
    """Revalidate the implementation evidence against its original inputs."""
    label = f"{proposal.id}/{task}/{repository.name}"
    try:
        historical = proposals.frozen(product, proposal.id, at=plan["revision"])
        definition = historical.tasks[task, repository.name]
        if plan.get("task_definition") != definition:
            raise Blocked(f"{label}: task definition differs from its pinned revision")
        candidate = plan["tested"]
        plan_document.verify(plan, git.blob(repository.path, candidate, markdown_path(proposal.id, task)))
        check = plan.get("plan_check", {})
        if (check.get("tested") != candidate or check.get("markdown_sha256") != plan.get("markdown_sha256")
                or not check.get("review")):
            raise Blocked(f"{label}: implementation has no applicable plan conformity review")
        configuration_sha = plan["configuration_specs_sha"]
        configuration = read_mapping(product.root, configuration_sha, "product.yaml")
        entries = [entry for entry in configuration["repos"] if entry.get("name") == repository.name]
        if len(entries) != 1:
            raise Blocked(f"{label}: repository is missing from its pinned configuration")
        platform = string(entries[0].get("platform"), "pinned platform")
        partial = _partial_points(plan, definition, repository.name, platform)
        verification_suites = suites.configured(product, configuration_sha)
        relevant_contracts = {point.contract: historical.contracts[point.contract]
                              for point in historical.points.values()
                              if point.case in definition.get("cases", []) and point.contract
                              and repository.name in point.participants}
        candidates = {repository.name: candidate}
        for contract in relevant_contracts.values():
            contracts.verify(product, contract, candidates, (repository.name,))
        evidence = {}
        namespace = f"{product.key}-{proposal.id}-{task}-{repository.name}"
        for saved in plan.get("local_attempts", []):
            inputs = saved["inputs"]
            suite_name = inputs["definition"]["name"]
            specs_sha = saved["specs_sha"]
            configured = suites.configured(product, specs_sha)
            suite = configured.get((repository.name, suite_name))
            verified_suite = verification_suites.get((repository.name, suite_name))
            if (suite is None or verified_suite is None or digest(asdict(suite)) != digest(inputs["definition"])
                    or digest(asdict(verified_suite)) != digest(inputs["definition"])):
                raise Blocked(f"{label}: suite {repository.name}/{suite_name} differs from its recorded configuration")
            assigned = [point for point in partial if any(link.suite == suite_name for link in point.links)]
            cases = {point.case for point in assigned}
            applicable = {point.contract: relevant_contracts[point.contract] for point in historical.points.values()
                          if point.case in cases and point.contract in relevant_contracts
                          and repository.name in point.participants}
            scope_inputs = {"contracts": applicable,
                            "points": {point.key: point_signature(point, candidates, applicable) for point in assigned}}
            recorded = inputs.get("selection")
            if recorded is not None:
                _check_recorded_selection(label, saved["attempt"], suite, recorded,
                                          _suite_links(assigned, repository.name, suite_name))
            # The full/linked decision depends on the state of the repository at that time
            # ("last task of the repo"), so it is taken from the recorded attempt, never recomputed.
            signature, expected = suites.signature(suite, candidates, scope_inputs, recorded)
            if digest(expected) != digest(inputs):
                raise Blocked(f"{label}: local attempt {saved['attempt']} has stale inputs")
            attempt = next((item for item in suites.history(store, namespace, signature)
                            if item.get("id") == saved["attempt"]), None)
            if (not attempt or attempt.get("state") != "finished" or not attempt.get("complete")
                    or attempt.get("specs_sha") != specs_sha
                    or attempt.get("reports") != saved.get("reports")
                    or attempt.get("artifact_dir") != saved.get("artifact_dir")
                    or not attempt.get("log") or attempt.get("log") != saved.get("log")
                    or attempt.get("exit_code") not in suite.complete):
                raise Blocked(f"{label}: local attempt {saved['attempt']} is missing, incomplete, or altered")
            log = inside(store.path, f"{attempt['artifact_dir']}/suite.log")
            if not log.is_file() or digest(log.read_bytes()) != attempt["log"]:
                raise Blocked(f"{label}: local attempt {saved['attempt']} has a missing or altered log")
            expected_reports = {f"junit-{index}.xml" for index in range(len(suite.junit))}
            if set(attempt["reports"]) != expected_reports:
                raise Blocked(f"{label}: local attempt {saved['attempt']} lacks required reports")
            tests = []
            for name in sorted(expected_reports):
                report = read_junit(inside(store.path, f"{attempt['artifact_dir']}/{name}"))
                if report.state in {"missing", "invalid"}:
                    raise Blocked(f"{label}: local attempt {saved['attempt']} has an invalid report")
                tests.extend(asdict(test) for test in report.tests)
            attempt = {**attempt, "tests": tests}
            suites._diagnose_duplicates(attempt)
            evidence[repository.name, suite_name] = attempt
        unresolved = [point.key for point in partial if evaluate(point, evidence, {}, local_repo=repository.name) != "passed"]
        if unresolved:
            raise Blocked(f"{label}: local verification evidence is not applicable: {', '.join(unresolved)}")
    except (KeyError, TypeError, Invalid) as error:
        raise Blocked(f"{label}: invalid or incomplete local evidence: {error}") from error


DATA_PATH = re.compile(
    r"(^|/)(?:migrations?|versions|alembic)(?:/|$)|(^|/)[^/]*migration[^/]*\.py$|\.sql$")


def _data_candidates(data: dict) -> dict[str, list[str]]:
    """Return persisted-data-looking phase paths that need an explicit review."""
    candidates = {}
    for phase in data.get("phases", []):
        if not isinstance(phase, dict):
            continue
        paths = [path for path in phase.get("paths", []) if isinstance(path, str) and DATA_PATH.search(path)]
        if paths:
            candidates[phase.get("id")] = paths
    return candidates


def _paths(data: dict) -> list[str]:
    allowed = []
    distinct = set()
    candidates = _data_candidates(data)
    for phase in sequence(data.get("phases"), "plan phases"):
        if not isinstance(phase, dict):
            raise Invalid("Plan phases must be mappings")
        key = identifier(phase.get("id"), "phase ID")
        if key in distinct:
            raise Invalid(f"Duplicate phase {key}")
        distinct.add(key)
        if "goal" in phase:
            string(phase["goal"], f"{key} goal")
        paths = [relative_path(path, f"{key} path") for path in sequence(phase.get("paths"), "phase paths")]
        allowed.extend(paths)
        sequence(phase.get("tests", []), "phase tests")
        dependencies = sequence(phase.get("artifacts", []), "phase artifacts")
        for needs in dependencies:
            if not isinstance(needs, dict):
                raise Invalid("Artifact dependencies must be mappings")
            identifier(needs.get("repo"), "artifact repo")
            relative_path(needs.get("path"), "artifact path")
            string(needs.get("commit"), "artifact revision")
        if "changes_data" in phase and type(phase["changes_data"]) is not bool:
            raise Invalid(f"{key}: changes_data must be a boolean")
        if phase.get("changes_data") and not all(phase.get(part) for part in ("previous_states", "transformation", "tests")):
            raise Invalid(f"{key}: define previous states, transformation, and tests for persisted data")
        if key in candidates and not phase.get("changes_data"):
            raise Invalid(f"{key}: declare changes_data and describe persisted-data handling for "
                          + ", ".join(candidates[key]))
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


def _partial_points(data, definition, repo, platform):
    parts = sequence(data.get("verification_parts"), "task verification parts")
    cases = set(definition.get("cases", []))
    covered = set()
    points = []
    for entry in parts:
        if not isinstance(entry, dict) or entry.get("case") not in cases:
            raise Invalid(f"{repo}: task verification part must name an assigned case")
        case = entry["case"]
        if case in covered:
            raise Invalid(f"{case}/{repo}: duplicate task verification part")
        covered.add(case)
        description = (string(entry["description"], f"{case} task verification description")
                       if "description" in entry else f"Task contribution to {case}")
        mode = entry.get("mode")
        if mode != "automated":
            raise Invalid(f"{case}/{repo}: task verification must be automated; manual validation belongs to delivery")
        links = []
        for item in sequence(entry.get("tests", []), f"{case} partial test links"):
            if not isinstance(item, dict) or item.get("repo") != repo:
                raise Invalid(f"{case}/{repo}: partial test link must name the task repo")
            classname = item.get("classname")
            if not isinstance(classname, str):
                raise Invalid(f"{case}/{repo}: invalid test classname")
            links.append(Link(repo, identifier(item.get("suite"), "suite ID"), classname,
                              string(item.get("name"), "JUnit name")))
        if not links:
            raise Invalid(f"{case}/{repo}: automated task verification needs a partial test link")
        if len(set(links)) != len(links):
            raise Invalid(f"{case}/{repo}: duplicate partial test link")
        points.append(Point(case, "task-part", "automated", platform, description, description, (repo,), tuple(links)))
    if covered != cases:
        raise Invalid(f"{repo}: every assigned case needs a task verification part")
    for phase in data.get("phases", []):
        links = []
        for item in sequence(phase.get("test_links", []), "phase test links"):
            if not isinstance(item, dict) or item.get("repo") != repo or not isinstance(item.get("classname"), str):
                raise Invalid(f"{repo}: phase test link must name the task repo and classname")
            links.append(Link(repo, identifier(item.get("suite"), "suite ID"), item["classname"],
                              string(item.get("name"), "JUnit name")))
        if len(set(links)) != len(links):
            raise Invalid(f"{repo}: duplicate phase test link")
        if phase.get("changes_data") and not links:
            raise Invalid(f"{repo}: persisted-data phase {phase.get('id')} needs an automated test link")
        if links:
            phase_id = identifier(phase.get("id"), "phase ID")
            description = (string(phase["goal"], "phase goal")
                           if "goal" in phase else f"Task phase {phase_id}")
            points.append(Point("TASK", f"phase-{phase_id}", "automated", platform, description,
                                description, (repo,), tuple(links)))
    if not points:
        raise Invalid(f"{repo}: task plan needs an explicit automated test link")
    return points


def _write_record(cwd: Path, target: str, data: dict, message: str):
    if target in scope.changed(cwd):
        raise Blocked(f"Preserve local changes before updating {target}: {cwd}")
    path = inside(cwd, target)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(yaml_bytes(data))
    return git.commit(cwd, [target], message)


def _write_plan(cwd: Path, yaml_name: str, data: dict, md_name: str, markdown: str, message: str):
    for name in (yaml_name, md_name):
        if name in scope.changed(cwd):
            raise Blocked(f"Preserve local changes before updating {name}: {cwd}")
        path = inside(cwd, name)
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise Blocked(f"Preserve existing plan path before updating {name}: {cwd}")
        if path.exists() and git.run(cwd, "ls-files", "--error-unmatch", "--", name, check=False).returncode:
            raise Blocked(f"Preserve untracked plan file before updating {name}: {cwd}")
    inside(cwd, yaml_name).parent.mkdir(parents=True, exist_ok=True)
    inside(cwd, md_name).write_text(markdown, encoding="utf-8")
    inside(cwd, yaml_name).write_bytes(yaml_bytes(data))
    return git.commit(cwd, [yaml_name, md_name], message)


def _apply_agent_files(cwd: Path, changes: list[dict], allowed: list[str]):
    dirty = scope.changed(cwd)
    prepared = []
    seen = set()
    for change in changes:
        name = relative_path(change["path"], "implementation file")
        if name in seen:
            raise Invalid(f"Duplicate implementation file in agent response: {name}")
        seen.add(name)
        if diagnostic := scope.check(cwd, name, allowed):
            raise Blocked(diagnostic.message)
        target = inside(cwd, name)
        if target.is_symlink():
            raise Blocked(f"Review symbolic link before applying an agent response: {name}")
        tracked = git.run(cwd, "ls-files", "--error-unmatch", "--", name, check=False).returncode == 0
        if target.exists() and not target.is_file():
            raise Blocked(f"Review existing path before applying an agent response: {name}")
        if name in dirty and not target.exists():
            raise Blocked(f"Preserve local deletion before applying an agent response: {name}")
        if target.is_file() and (name in dirty or not tracked):
            if target.read_bytes() != change["content"].encode():
                raise Blocked(f"Preserve local changes before applying an agent response: {name}")
        prepared.append((target, change["content"]))
    for target, content in prepared:
        if not target.is_file() or target.read_bytes() != content.encode():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)


def _include_dependencies(product, store, proposal, repository, task, definition, cwd):
    included = {}
    branch = proposals.task_ref(proposal.id, task)
    for need in definition.get("depends_on", []):
        source = git.resolve(repository.path, proposals.task_ref(proposal.id, need))
        state = state_at(proposal, repository, need, source)
        dependency_definition = proposal.tasks[need, repository.name]
        if (not state or state.get("state") != "implemented"
                or not agreement_usable(proposal, dependency_definition, state, repository.name, product=product)
                or not isinstance(state.get("tested"), str)
                or not git.resolve(repository.path, state["tested"], required=False)
                or not git.ancestor(repository.path, state["tested"], source)):
            raise Blocked(f"{need}/{repository.name}: dependency has no applicable implemented commit")
        provenance = f"refs/dsdd/provenance/{proposal.id}/{need}/{repository.name}/{source}"
        if git.resolve(repository.path, provenance, required=False) != source:
            raise Blocked(f"{need}/{repository.name}: dependency provenance is not yet recorded")
        verify_local_evidence(product, store, proposal, repository, need, state)
        current = git.resolve(cwd, "HEAD")
        if not git.ancestor(repository.path, source, current):
            if not git.clean(cwd):
                raise Blocked(f"Preserve local work before incorporating dependency {need}: {cwd}")
            merged = git.merge_candidate(repository.path, current, source, f"merge: incorporate dependency {need}")
            git.publish(repository.path, branch, current, merged, {proposals.task_ref(proposal.id, need): source})
        included[need] = {"repo": repository.name, "commit": source, "tested": state["tested"]}
    return included


def _review_entry(product, proposal, task, repo, since=None):
    """Find an affecting review since the plan, including chained reviews."""
    current, visited, impact = proposal, set(), None
    while current.revision != since:
        if current.revision in visited:
            raise Blocked(f"{proposal.id}: cyclic proposal review history")
        visited.add(current.revision)
        review = current.data.get("review") or {}
        if review.get("proposal_changed"):
            for entry in review.get("affected", []):
                if entry.get("task") == task and entry.get("repo") == repo and impact is None:
                    impact = entry
        previous = current.data.get("previous")
        if not previous:
            if since is None:
                return impact
            raise Blocked(f"{proposal.id}/{task}/{repo}: plan revision is not in the proposal review history")
        current = proposals.frozen(product, proposal.id, at=previous)
        if current.revision != previous:
            raise Blocked(f"{proposal.id}: proposal review history is ambiguous at {previous}")
    return impact


def _restart_record(product, proposal, task, repo):
    return f"restarts/{product.key}/{proposal.id}/{task}/{repo}/{proposal.revision}.json"


def _snapshot_ref(proposal, task, repo, revision, commit):
    return f"refs/dsdd/snapshots/{proposal.id}/{task}/{repo}/{revision}/{commit}"


def _restart_ref(proposal, task, repo, revision):
    return f"refs/dsdd/restarts/{proposal.id}/{task}/{repo}/{revision}"


def _dependency_bases(product, store, proposal, repository, task, definition):
    bases = {}
    for need in definition.get("depends_on", []):
        source = git.resolve(repository.path, proposals.task_ref(proposal.id, need), required=False)
        if not source:
            raise Blocked(f"{need}/{repository.name}: dependency has no implemented commit")
        state = state_at(proposal, repository, need, source)
        dependency = proposal.tasks[need, repository.name]
        if (not state or state.get("state") != "implemented"
                or not agreement_usable(proposal, dependency, state, repository.name, product=product)
                or not isinstance(state.get("tested"), str)
                or not git.resolve(repository.path, state["tested"], required=False)
                or not git.ancestor(repository.path, state["tested"], source)):
            raise Blocked(f"{need}/{repository.name}: dependency has no applicable implemented commit")
        provenance = f"refs/dsdd/provenance/{proposal.id}/{need}/{repository.name}/{source}"
        if git.resolve(repository.path, provenance, required=False) != source:
            raise Blocked(f"{need}/{repository.name}: dependency provenance is not yet recorded")
        verify_local_evidence(product, store, proposal, repository, need, state)
        bases[need] = {"repo": repository.name, "commit": source, "tested": state["tested"]}
    return bases


def _restart_task(product, store, proposal, definition, repository, task, cwd):
    """Reset an affected, not-yet-implemented task onto a clean reviewed base."""
    current = git.resolve(cwd, "HEAD")
    existing = state_at(proposal, repository, task, current)
    if existing and existing.get("state") == "implemented":
        return current
    impact = _review_entry(product, proposal, task, repository.name,
                           since=existing.get("revision") if existing else None)
    if not impact:
        return current
    key = _restart_record(product, proposal, task, repository.name)
    record = store.read(key)
    branch = proposals.task_ref(proposal.id, task)
    if record:
        candidate = record.get("candidate")
        previous = record.get("previous")
        if (not isinstance(previous, str) or not previous
                or record.get("snapshot") != _snapshot_ref(proposal, task, repository.name, proposal.revision, previous)
                or record.get("restart") != _restart_ref(proposal, task, repository.name, proposal.revision)):
            raise Blocked(f"{proposal.id}/{task}/{repository.name}: invalid restart record; inspect {key}")
        if record.get("state") == "prepared" and candidate and current == candidate:
            if (repository.head() != record.get("base")
                    or _dependency_bases(product, store, proposal, repository, task, definition) != record.get("dependencies")
                    or git.resolve(repository.path, record.get("snapshot", ""), required=False) != record.get("previous")):
                raise Blocked(f"{proposal.id}/{task}/{repository.name}: restart inputs changed; inspect {key}")
            restart = record.get("restart")
            existing_ref = git.resolve(repository.path, restart, required=False)
            if existing_ref not in (None, candidate):
                raise Blocked(f"{proposal.id}/{task}/{repository.name}: conflicting restart ref")
            if existing_ref is None:
                git.run(repository.path, "update-ref", restart, candidate, "")
            record["state"] = "activated"
            store.write(key, record)
            return current
        if (record.get("state") == "activated" and candidate
                and (current == candidate or git.ancestor(repository.path, candidate, current))):
            if (git.resolve(repository.path, record["restart"], required=False) != candidate
                    or git.resolve(repository.path, record["snapshot"], required=False) != previous):
                raise Blocked(f"{proposal.id}/{task}/{repository.name}: restart provenance is incomplete; inspect {key}")
            return current
        if record.get("previous") != current:
            raise Blocked(f"{proposal.id}/{task}/{repository.name}: restart state is ambiguous; "
                          f"inspect {key}")
    elif not existing:
        return current
    if not git.clean(cwd):
        raise Blocked(f"Preserve local changes before restarting {task}/{repository.name}: {cwd}")
    base = repository.head()
    if git.ancestor(repository.path, current, base):
        raise Blocked(f"{proposal.id}/{task}/{repository.name}: the reviewed base already contains "
                      "the previous task history; inspect before restarting")
    dependencies = _dependency_bases(product, store, proposal, repository, task, definition)
    snapshot = _snapshot_ref(proposal, task, repository.name, proposal.revision, current)
    restart = _restart_ref(proposal, task, repository.name, proposal.revision)
    if record:
        candidate = record.get("candidate")
        if (record.get("state") != "prepared" or record.get("base") != base
                or record.get("dependencies") != dependencies or record.get("snapshot") != snapshot
                or record.get("restart") != restart or not candidate
                or not git.resolve(repository.path, candidate, required=False)
                or not git.ancestor(repository.path, base, candidate)
                or any(not git.ancestor(repository.path, entry["commit"], candidate)
                       for entry in dependencies.values())):
            raise Blocked(f"{proposal.id}/{task}/{repository.name}: prepared restart inputs changed; inspect {key}")
    else:
        candidate = base
        for need, entry in dependencies.items():
            if not git.ancestor(repository.path, entry["commit"], candidate):
                candidate = git.merge_candidate(
                    repository.path, candidate, entry["commit"],
                    f"merge: restart {task} from dependency {need}")
    bound = git.resolve(repository.path, snapshot, required=False)
    if bound not in (None, current):
        raise Blocked(f"{proposal.id}/{task}/{repository.name}: snapshot ref already identifies "
                      f"a different commit: {snapshot}")
    if not bound:
        if record:
            raise Blocked(f"{proposal.id}/{task}/{repository.name}: prepared restart snapshot is missing; inspect {key}")
        git.run(repository.path, "update-ref", snapshot, current, "")
    active = git.resolve(repository.path, restart, required=False)
    if active not in (None, candidate):
        raise Blocked(f"{proposal.id}/{task}/{repository.name}: restart ref already identifies "
                      f"a different candidate: {restart}")
    record = {"proposal": proposal.id, "revision": proposal.revision, "task": task,
              "repo": repository.name, "state": "prepared", "previous": current,
              "base": base, "dependencies": dependencies, "candidate": candidate,
              "snapshot": snapshot, "restart": restart, "reason": impact.get("reason")}
    store.write(key, record)
    if git.resolve(cwd, "HEAD") != current or not git.clean(cwd):
        raise Blocked(f"{proposal.id}/{task}/{repository.name}: task checkout changed during restart")
    git.run(repository.path, "worktree", "remove", str(cwd))
    verify_refs = {repository.branch: base, snapshot: current, **{proposals.task_ref(proposal.id, need): value["commit"]
                                                for need, value in dependencies.items()}}
    transaction = "start\n" + "".join(f"verify {ref} {sha}\n" for ref, sha in verify_refs.items())
    transaction += f"update {branch} {candidate} {current}\nprepare\ncommit\n"
    updated = git.run(repository.path, "update-ref", "--stdin", data=transaction.encode(), check=False)
    short = branch.removeprefix("refs/heads/")
    if updated.returncode:
        git.run(repository.path, "worktree", "add", str(cwd), short)
        raise Blocked(f"{proposal.id}/{task}/{repository.name}: task ref changed or restart inputs advanced; "
                      f"both states were preserved at {snapshot}")
    if active is None:
        git.run(repository.path, "update-ref", restart, candidate, "")
    git.run(repository.path, "worktree", "add", str(cwd), short)
    record["state"] = "activated"
    store.write(key, record)
    return candidate


def _check_cancelled_dependencies(proposal, repository, task, plan, current):
    recorded = (plan or {}).get("dependencies", {})
    for (need, name), definition in proposal.tasks.items():
        if name != repository.name or definition.get("state") != "cancelled":
            continue
        prefix = f"refs/dsdd/provenance/{proposal.id}/{need}/{name}/"
        commits = set(git.refs(repository.path, prefix).values())
        if recorded.get(need, {}).get("commit"):
            commits.add(recorded[need]["commit"])
        if any(git.ancestor(repository.path, commit, current) for commit in commits):
            raise Blocked(f"{task}/{repository.name}: cancelled dependency {need} remains in task history; "
                          "preserve the work and prepare a valid base or cancel this task")


def plan(product: Product, store: Store, operation: dict, ref: str, task: str, repo: str, *,
         file: Path | None, close: bool):
    proposal, repository, definition = task_context(product, ref, task, repo)
    pending = blockers(product, proposal, definition, repository)
    if pending:
        raise Blocked("\n".join(pending))
    cwd = _worktree(product, store, proposal, repository, task, create=True)
    _restart_task(product, store, proposal, definition, repository, task, cwd)
    existing = state_at(proposal, repository, task, git.resolve(cwd, "HEAD"))
    if existing and existing.get("state") == "implemented":
        raise Blocked(f"{ref}/{task}/{repo} has been implemented")
    _check_cancelled_dependencies(proposal, repository, task, existing, git.resolve(cwd, "HEAD"))
    dependencies = _include_dependencies(product, store, proposal, repository, task, definition, cwd)
    current = git.resolve(cwd, "HEAD")
    filename = record_path(ref, task)
    md_filename = markdown_path(ref, task)
    old = state_at(proposal, repository, task, current)
    if old and old.get("state") == "implemented":
        raise Blocked(f"{ref}/{task}/{repo} has been implemented")
    if not git.clean(cwd):
        raise Blocked(f"Commit or preserve changes in the task checkout first: {cwd}")
    base = repository.head()
    if old and old["base"] != base and not git.ancestor(repository.path, base, current):
        # Preserve the reviewed plan and its Markdown across the base refresh.
        merge = git.merge_candidate(repository.path, current, base, f"merge: refresh {task} plan base")
        if (state_at(proposal, repository, task, merge) != old
                or git.blob(repository.path, merge, md_filename) != git.blob(repository.path, current, md_filename)):
            raise Blocked(f"Refreshing {task}/{repo} would change its existing plan; preserve and inspect both histories")
        git.publish(repository.path, proposals.task_ref(ref, task), current, merge, {repository.branch: base})
        current = merge
    snapshot = {"proposal": ref, "revision": proposal.revision, "base": base, "repo": repo,
                "task": definition, "cases": sorted(
                    key for key in proposal.changes if key in definition.get("cases", [])
                ), "contracts": proposal.contracts, "path": filename,
                "review": proposal.data.get("review", {}),
                "decisions": proposal.data.get("decisions", []),
                "findings": proposals.findings(product, proposal),
                "pinned": {"proposal": proposal.revision, "integration": base,
                           "dependencies": dependencies, "worktree": current}}
    if file:
        data = yaml_data(file.read_bytes(), str(file))
        source_md = file.with_suffix(".md")
        try:
            markdown = source_md.read_text(encoding="utf-8")
        except FileNotFoundError as error:
            raise Blocked(f"Plan Markdown is required alongside YAML: {source_md}") from error
    elif old:
        data = old.copy()
        raw_markdown = git.blob(repository.path, current, md_filename)
        if raw_markdown is None:
            raise Blocked("Historical plan has no Markdown; supply a new YAML and Markdown for review")
        markdown = raw_markdown.decode("utf-8")
    else:
        role = "plan-drafter"
        result = agents.completed(agents.invoke(store, operation, role,
                                                snapshot, repository.path), operation, role)
        files = result["files"]
        by_path = {entry["path"]: entry["content"] for entry in files}
        if len(files) != 2 or set(by_path) != {filename, md_filename}:
            raise Blocked(f"Planner must return {filename} and {md_filename}")
        data = yaml_data(by_path[filename], filename)
        markdown = by_path[md_filename]
    paths = _paths(data)
    _partial_points(data, definition, repo, repository.platforms[0])
    if not paths:
        raise Invalid("Plan needs at least one authorized implementation path")
    data.update(schema=1, repo=repo, task=task, proposal=ref, revision=proposal.revision,
                base=base, agreement=_agreement(proposal, definition), task_definition=definition,
                review=proposal.data.get("review", {}), state="draft", dependencies=dependencies)
    full_hash, phase_hashes = plan_document.fingerprints(data, markdown)
    if close:
        role = "plan-verifier"
        previous_phases = {phase["id"]: phase for phase in old["phases"]} if old else {}
        changed = git.changed(repository.path, old["base"], base) if old and old["base"] != base else set()
        same_agreement = old and agreement_matches(product, proposal, definition, old)
        complete = []
        verified = []
        prior_reviews = (old or {}).get("phase_reviews", {})
        reviews = {}
        for phase in data["phases"]:
            phase_id = phase["id"]
            unaffected = (same_agreement and old["state"] in {"planned", "implementing"}
                          and previous_phases.get(phase_id) == phase
                          and prior_reviews.get(phase_id, {}).get("fingerprint") == phase_hashes[phase_id]
                          and bool(prior_reviews.get(phase_id, {}).get("review"))
                          and not any(scope.includes(name, phase["paths"]) for name in changed))
            if unaffected:
                reviews[phase_id] = prior_reviews[phase_id]
            if unaffected and phase_id in old.get("completed_phases", []):
                complete.append(phase_id)
            if not unaffected:
                verified.append(phase_id)
        if verified:
            request = {**snapshot, "verify_phases": verified,
                       "data_review": {"candidates": _data_candidates(data)}}
            result = agents.invoke(store, operation, role, request, repository.path,
                                   artifacts={"plan.yaml": yaml_bytes(data).decode(), "plan.md": markdown})
            review = agents.completed(result, operation, role).get("review")
            if not review:
                raise Blocked("The plan verifier must record what it examined, its evidence, "
                              "and its persisted-data conclusion")
            declared = [path for phase in data["phases"] if phase.get("changes_data")
                        for path in phase.get("paths", [])]
            undeclared = [path for path in review.get("data_changes", [])
                          if not any(scope.includes(path, allowed) for allowed in declared)]
            if undeclared:
                raise Blocked("The plan verifier identified undeclared persisted-data changes: "
                              + ", ".join(sorted(undeclared)))
            data["independent_review"] = review
            for phase_id in verified:
                reviews[phase_id] = {"fingerprint": phase_hashes[phase_id], "review": review}
        elif old and old.get("independent_review"):
            data["independent_review"] = old["independent_review"]
        data["phase_reviews"] = reviews
        data["markdown_sha256"] = full_hash
        data["completed_phases"] = complete
        data["state"] = "implementing" if complete else "planned"
    commit = _write_plan(cwd, filename, data, md_filename, markdown,
                         f"docs: {'close' if close else 'draft'} {task} plan")
    return {"proposal": ref, "task": task, "repo": repo, "state": data["state"],
            "worktree": str(cwd), "commit": commit}


def implement(product: Product, store: Store, operation: dict, ref: str, task: str, repo: str,
              *, retry: bool, selected_phase: str | None = None, new_verification: bool = False,
              full_suite: bool = False):
    specs_sha = operation.setdefault("configuration_specs_sha", product.docs.head())
    store.save_operation(operation)
    current_actor = workspace.at_commit(product, product.docs.head()).actor
    product = replace(workspace.at_commit(product, specs_sha), actor=current_actor)
    proposal, repository, definition = task_context(product, ref, task, repo)
    pending = blockers(product, proposal, definition, repository)
    if pending:
        raise Blocked("\n".join(pending))
    cwd = _worktree(product, store, proposal, repository, task)
    initial = state_at(proposal, repository, task, git.resolve(cwd, "HEAD"))
    if ((not initial or initial.get("state") != "implemented")
            and _review_entry(product, proposal, task, repo, since=initial.get("revision") if initial else None)
            and (not initial or initial.get("revision") != proposal.revision
                 or initial.get("review") != proposal.data.get("review"))):
        raise Blocked(f"Proposal review affects {task}/{repo}. Replan it from the reviewed base first.")
    _check_cancelled_dependencies(proposal, repository, task, initial, git.resolve(cwd, "HEAD"))
    dependencies = (initial.get("dependencies", {}) if initial and initial.get("state") == "implemented"
                    else _include_dependencies(product, store, proposal, repository, task, definition, cwd))
    current = git.resolve(cwd, "HEAD")
    data = state_at(proposal, repository, task, current)
    if not data or data["state"] not in {"planned", "implementing", "implemented"}:
        raise Blocked(f"{ref}/{task}/{repo} needs a closed plan")
    if new_verification and not git.clean(cwd):
        raise Blocked(f"Preserve local changes before starting a new verification: {cwd}")
    if data["state"] == "implemented" and not new_verification and git.clean(cwd) and agreement_matches(product, proposal, definition, data):
        git.run(repository.path, "update-ref", f"refs/dsdd/provenance/{ref}/{task}/{repo}/{current}", current)
        return {"proposal": ref, "task": task, "repo": repo, "state": "implemented", "commit": current}
    plan_document.verify(data, git.blob(repository.path, current, markdown_path(ref, task)))
    if not agreement_matches(product, proposal, definition, data):
        raise Blocked(f"The agreement for {task} changed. Reverify its plan.")
    if data.get("dependencies", {}) != dependencies:
        raise Blocked(f"Dependencies for {task}/{repo} changed. Reverify its plan.")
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
    resolved = {decision.get("finding") for decision in proposal.data.get("decisions", [])
                if decision.get("decision") not in {"deferred", "postponed"}}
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
    # Record that implementation has started before invoking the agent. Otherwise the
    # task keeps reading as planned while code is being written, and consumers of the
    # task state (status, the visual addon) cannot tell that work is underway.
    if remaining and data["state"] == "planned" and git.clean(cwd):
        data["state"] = "implementing"
        current = _write_record(cwd, record_path(ref, task), data, f"docs: start {task} implementation")
    allowed = list(dict.fromkeys(path for phase_id in ready_phases for path in remaining[phase_id]["paths"]))
    scoped_contracts = {
        point.contract: proposal.contracts[point.contract] for point in proposal.points.values()
        if point.case in definition.get("cases", []) and point.contract and repo in point.participants
    }
    anchor = _request_anchor(repository, operation["steps"].get("code-request"), allowed, current,
                             f"{proposals.task_prefix(ref, task)}/findings.yaml")
    input_keys = {"proposal": ref, "repo": repo, "task": task, "revision": proposal.revision,
                  "plan": data, "phases": ready_phases, "paths": allowed,
                  "worktree_base": anchor, "contracts": scoped_contracts}
    ready = operation["steps"].get("code")
    if not remaining:
        candidate = data.get("tested", current) if new_verification else current
    elif ready and ready["commit"] == current and ready.get("phases") == ready_phases:
        candidate = current
    else:
        previous_sync = operation["steps"].get("contracts", {})
        owned = set(previous_sync.get("paths", [])) if previous_sync.get("base") == anchor else set()
        for name in owned:
            path = inside(cwd, name)
            expected = previous_sync.get("hashes", {}).get(name)
            if expected is None or not path.is_file() or digest(path.read_bytes()) != expected:
                raise Blocked(f"Synchronized contract has local changes; preserve them before continuing: {path}")
        dirty = scope.changed(cwd) - owned
        previous_request = operation["steps"].get("code-request")
        if dirty and previous_request != {"base": anchor, "paths": allowed}:
            raise Blocked(f"Review local changes in the task checkout before starting: {cwd}")
        unauthorized = set(dirty) - {name for name in dirty if scope.includes(name, allowed)}
        if unauthorized:
            raise Blocked(f"Task checkout has changes outside the requested scope: {', '.join(sorted(unauthorized))}")
        contract_paths = contracts.synchronize(product, cwd, scoped_contracts)
        operation["steps"]["contracts"] = {"base": anchor, "paths": contract_paths,
                                             "hashes": {name: digest(inside(cwd, name).read_bytes())
                                                        for name in contract_paths}}
        store.save_operation(operation)
        with_contracts = sorted(set(allowed) | set(contract_paths))
        input_keys["paths"] = with_contracts
        role = "implement"
        operation["steps"]["code-request"] = {"base": anchor, "paths": allowed}
        applicable_inputs = {key: value for key, value in input_keys.items() if key != "revision"}
        # The task agreement captures the applicable scope; unrelated proposal
        # revisions do not invalidate an otherwise identical request.
        applicable_inputs["agreement"] = data["agreement"]
        reviewed_markdown = git.blob(repository.path, current, markdown_path(ref, task)).decode("utf-8")
        result = agents.invoke(store, operation, role, input_keys, cwd,
                               artifacts={"plan.md": reviewed_markdown}, fingerprint_inputs=applicable_inputs)
        agents.completed(result, operation, role)
        if git.resolve(cwd, "HEAD") != current or git.head_ref(cwd) != proposals.task_ref(ref, task):
            raise Blocked("Implementation agent moved the task checkout or its branch")
        _apply_agent_files(cwd, result["files"], allowed)
        changed = scope.changed(cwd)
        outside = scope.diagnostics(cwd, with_contracts)
        if outside:
            raise Blocked("\n".join(message.message for message in outside))
        if result["findings"]:
            raise Blocked("Resolve implementation findings before marking the task implemented:\n" + "\n".join(result["findings"]))
        staged = git.run(cwd, "diff", "--cached", "--name-only", "-z", "--").stdout
        if staged:
            raise Blocked(f"Preserve staged changes before recording implementation: {cwd}")
        candidate = git.commit(cwd, sorted(changed), f"feat: implement {task}") if changed else current
        operation["steps"]["code"] = {"commit": candidate, "phases": ready_phases}
        store.save_operation(operation)
    plan_document.verify(data, git.blob(repository.path, candidate, markdown_path(ref, task)))
    data["completed_phases"] = list(dict.fromkeys([*data.get("completed_phases", []), *ready_phases]))
    if set(remaining) - set(ready_phases):
        data["state"] = "implementing"
        checkpoint = _write_record(cwd, record_path(ref, task), data, f"docs: record {task} phase progress")
        return {"proposal": ref, "task": task, "repo": repo, "state": "implementing", "commit": checkpoint,
                "completed_phases": data["completed_phases"], "phase_blockers": impediments}
    requested = _partial_points(data, definition, repo, repository.platforms[0])
    candidates = {**product.heads(), repo: candidate}
    for contract in scoped_contracts.values():
        contracts.verify(product, contract, candidates, (repo,))
    configured = suites.configured(product, specs_sha)
    for point in requested:
        for link in point.links:
            if (repo, link.suite) not in configured:
                raise Blocked(f"Missing suite {repo}/{link.suite} for {point.key}")
    evidence = {}
    last_task = []
    for point in requested:
        for link in (test for test in point.links if test.repo == repo):
            key = (repo, link.suite)
            if key not in configured:
                raise Blocked(f"Missing suite {repo}/{link.suite} for {point.key}")
            # A local suite attempt can support every point whose inputs it contains.
            assigned = [p for p in requested if any(test.suite == link.suite for test in p.links)]
            assigned_cases = {p.case for p in assigned}
            applicable_contracts = {p.contract: scoped_contracts[p.contract] for p in proposal.points.values()
                                    if p.case in assigned_cases and p.contract in scoped_contracts
                                    and repo in p.participants}
            scope_contracts = {"contracts": applicable_contracts,
                               "points": {p.key: point_signature(p, candidates, applicable_contracts) for p in assigned}}
            if key not in evidence:
                suite_links = _suite_links(assigned, repo, link.suite)

                def compute(suite=configured[key], suite_links=suite_links):
                    if not last_task:
                        last_task.append(_last_repo_task(product, proposal, repository, task))
                    return suites.plan_selection(
                        suite, suite_links, last_task=last_task[0], full_suite=full_suite,
                        exists=lambda name: git.blob(repository.path, candidate, name) is not None,
                        tree=git.files(repository.path, candidate))

                selection = _decide_selection(store, operation, f"{product.key}-{ref}-{task}-{repo}",
                                              configured[key], suite_links, retry=retry,
                                              full_suite=full_suite, compute=compute)
                evidence[key] = suites.execute(store, product, f"{product.key}-{ref}-{task}-{repo}",
                                               configured[key], candidates, scope_contracts, retry=retry,
                                               specs_sha=specs_sha, selection=selection)
                _check_selected_tests(selection, evidence[key], _suite_links(assigned, repo, link.suite))
    unresolved = [p.key for p in requested if evaluate(p, evidence, {}, local_repo=repo) != "passed"]
    if unresolved:
        raise Blocked(f"Local verification is incomplete: {', '.join(unresolved)}")
    role = "implement"
    assessment_head = git.resolve(cwd, "HEAD")
    if not git.ancestor(repository.path, candidate, assessment_head):
        raise Blocked("Tested commit is not in the task checkout history")
    check_inputs = {"action": "assess_plan", "proposal": ref, "task": task, "repo": repo,
                    "base": data["base"], "tested": candidate, "plan": data,
                    "changed_paths": sorted(git.changed(repository.path, data["base"], candidate)),
                    "suite_attempts": [{"id": item["id"], "inputs": item["inputs"],
                                        "complete": item["complete"], "reports": item["reports"]}
                                       for item in evidence.values()]}
    reviewed_markdown = git.blob(repository.path, candidate, markdown_path(ref, task)).decode("utf-8")
    response = agents.invoke(store, operation, role, check_inputs, cwd, step_key="implementation-check",
                             artifacts={"plan.md": reviewed_markdown})
    response = agents.completed(response, operation, role, step_key="implementation-check")
    if response["findings"] or response["files"] or not response.get("review"):
        raise Blocked("Implementation plan assessment needs a review and no unresolved findings or file edits")
    if git.resolve(cwd, "HEAD") != assessment_head or not git.clean(cwd):
        raise Blocked("Task checkout changed during implementation plan assessment; preserve and reassess it")
    data["plan_check"] = {"tested": candidate, "markdown_sha256": data["markdown_sha256"],
                          "review": response["review"]}
    data.update(state="implemented", tested=candidate, configuration_specs_sha=specs_sha,
                local_attempts=[{"attempt": x["id"], "inputs": x["inputs"], "reports": x["reports"],
                                 "log": x.get("log"),
                                 "specs_sha": x.get("specs_sha"),
                                 "artifact_dir": x["artifact_dir"]}
                                for x in evidence.values()])
    sha = _write_record(cwd, record_path(ref, task), data, f"docs: record {task} implementation")
    provenance = f"refs/dsdd/provenance/{ref}/{task}/{repo}/{sha}"
    git.run(repository.path, "update-ref", provenance, sha)
    return {"proposal": ref, "task": task, "repo": repo, "state": "implemented", "commit": sha}


def finding(product: Product, store: Store, ref: str, task: str, repo: str, *,
            summary: str, evidence: str, blocking: bool, affected: list[tuple[str, str]],
            phase: str | None = None):
    proposal, repo_obj, definition = task_context(product, ref, task, repo)
    cwd = _worktree(product, store, proposal, repo_obj, task)
    target = f"{proposals.task_prefix(ref, task)}/findings.yaml"
    head = git.resolve(cwd, "HEAD")
    plan_state = state_at(proposal, repo_obj, task, head)
    if plan_state and plan_state.get("state") == "implemented":
        raise Blocked(f"{ref}/{task}/{repo} is implemented; record the finding on the current task")
    data = read_mapping(cwd, head, target, {"findings": []})
    if phase is not None:
        plan = state_at(proposal, repo_obj, task, head)
        if not plan or phase not in {entry["id"] for entry in plan["phases"]}:
            raise Invalid(f"Unknown finding phase {phase}")
    for key, name in affected:
        if (key, name) not in proposal.tasks:
            raise Invalid(f"Unknown affected task {key}/{name}")
    entry = {"id": f"{repo}-{task}-F{uuid.uuid4().hex}", "summary": string(summary, "finding summary"),
             "evidence": string(evidence, "finding evidence"), "repo": repo, "task": task,
             "source": head, "affected": [list(scope) for scope in (affected or [(task, repo)])],
             "blocks": blocking, "actor": product.actor, **({"phase": phase} if phase else {})}
    data["findings"].append(entry)
    sha = _write_record(cwd, target, data, f"docs: record finding {entry['id']}")
    archive = f"refs/dsdd/findings/{ref}/{task}/{repo}/{sha}"
    git.run(repo_obj.path, "update-ref", archive, sha, "")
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


def integrate(product: Product, store: Store, ref: str, task: str, repo: str, approval: str | None,
              auto: bool = False):
    product = workspace.at_commit(product, product.docs.head())
    proposal, repository, definition = task_context(product, ref, task, repo)
    pending = blockers(product, proposal, definition, repository)
    pending.extend(f"{need} must be integrated into {repo}" for need in definition.get("depends_on", [])
                   if task_status(product, proposal, need, repository)[0] != "integrated")
    if pending:
        raise Blocked("\n".join(pending))
    branch = proposals.task_ref(ref, task)
    source = git.resolve(repository.path, branch)
    destination = repository.head()
    for need, entry in (state_at(proposal, repository, task, source) or {}).get("dependencies", {}).items():
        if not git.ancestor(repository.path, entry["commit"], destination):
            raise Blocked(f"{need}/{repo}: incorporated dependency is not present in the approved integration history")
        dependency = state_at(proposal, repository, need, entry["commit"])
        if not dependency or dependency.get("tested") != entry.get("tested"):
            raise Blocked(f"{need}/{repo}: incorporated dependency provenance is unavailable")
        paths = git.dependency_changed(repository.path, dependency["base"], dependency["tested"])
        paths = {path for path in paths if not path.startswith("docs/plans/")}
        if not _dependency_changes_approved(repository, dependency["tested"], destination, paths):
            raise Blocked(f"{need}/{repo}: integrated dependency differs from the incorporated version")
    for other_ref, other_sha in git.refs(repository.path, "refs/heads/dsdd/").items():
        if other_ref != branch and git.ancestor(repository.path, other_sha, source) and not git.ancestor(repository.path, other_sha, destination):
            raise Blocked(f"Integration would introduce unapproved task history: {other_ref}")
    own_provenance = f"refs/dsdd/provenance/{ref}/{task}/{repo}/"
    for provenance, other_sha in git.refs(repository.path, "refs/dsdd/provenance/").items():
        if (not provenance.startswith(own_provenance) and git.ancestor(repository.path, other_sha, source)
                and not git.ancestor(repository.path, other_sha, destination)):
            raise Blocked(f"Integration would introduce unapproved task provenance: {provenance}")
    plan = state_at(proposal, repository, task, source)
    if not plan or plan["state"] != "implemented" or not agreement_usable(proposal, definition, plan, repo, product=product):
        raise Blocked(f"{ref}/{task}/{repo} needs current implementation evidence")
    tested = plan.get("tested")
    if not isinstance(tested, str) or not git.resolve(repository.path, tested, required=False):
        raise Blocked(f"{ref}/{task}/{repo}: implementation has no valid tested commit")
    verify_local_evidence(product, store, proposal, repository, task, plan)
    if not git.ancestor(repository.path, tested, source) or any(
        not path.startswith(proposals.task_prefix(ref, task) + "/")
        for path in git.changed(repository.path, tested, source)
    ):
        raise Blocked("Task source has changed since local verification")
    token = digest([ref, task, repo, repository.branch, source, destination, product.actor])
    result = {"proposal": ref, "task": task, "repo": repo, "destination": repository.branch,
              "source_sha": source, "destination_sha": destination, "approval": token,
              "files": sorted(git.changed(repository.path, destination, source))}
    if auto:
        if approval is not None:
            raise Invalid("--auto and --approve are mutually exclusive")
        # Every blocker above already passed for this exact source/destination pair,
        # so the token is granted in the same call instead of by a separate user step.
        approval = token
    if approval is None:
        return {**result, "state": "approval-required"}
    if approval != token:
        raise Blocked("The approval does not match the current source and destination commits")
    with store.lock(f"{product.key}/integration/{repo}"), store.lock(f"{product.key}/docs-publication"):
        latest_sha = product.docs.head()
        latest_product = workspace.at_commit(product, latest_sha)
        latest_proposal = proposals.frozen(latest_product, ref, at=latest_sha)
        latest_definition = latest_proposal.tasks.get((task, repo))
        if (latest_product.actor != product.actor or latest_definition is None
                or latest_definition.get("state") == "cancelled"
                or _agreement(latest_proposal, latest_definition) != _agreement(proposal, definition)
                or blockers(latest_product, latest_proposal, latest_definition, repository)):
            raise Blocked("Integration preconditions changed; prepare a new approval")
        for need in latest_definition.get("depends_on", []):
            if task_status(latest_product, latest_proposal, need, repository)[0] != "integrated":
                raise Blocked(f"{need}/{repo}: dependency is no longer integrated")
        verify_local_evidence(latest_product, store, latest_proposal, repository, task, plan)
        git.run(repository.path, "update-ref", f"refs/dsdd/provenance/{ref}/{task}/{repo}/{source}", source)
        with git.hold_ref(product.root, product.docs.branch, latest_sha):
            candidate = git.merge_candidate(repository.path, destination, source,
                                            f"merge: integrate {ref} {task}\n\nApproved by: {product.actor}")
            own_prefix = proposals.task_prefix(ref, task) + "/"
            foreign_plans = [path for path in git.changed(repository.path, destination, candidate)
                             if path.startswith("docs/plans/") and not path.startswith(own_prefix)]
            if foreign_plans:
                raise Blocked("Integration would introduce another task's records: " + ", ".join(sorted(foreign_plans)))
            _migrations(repository.path, candidate)
            approval_record = {"branch": repository.branch, "source": source, "destination": destination,
                               "candidate": candidate, "actor": product.actor, "approval": token}
            tree = git.text(git.run(repository.path, "rev-parse", f"{candidate}^{{tree}}"))
            marker = git.text(git.run(repository.path, "commit-tree", tree, "-p", candidate,
                                      "-m", json.dumps(approval_record, sort_keys=True)))
            git.run(repository.path, "update-ref", f"refs/dsdd/integrations/{ref}/{task}/{repo}/{token}", marker)
            git.publish(repository.path, repository.branch, destination, candidate, {branch: source})
    from .queries import sprint_progress
    try:
        ready = [group for group in sprint_progress(latest_product, latest_proposal)
                 if group["ready_to_test"] and any(member["task"] == task and member["repo"] == repo
                                                   for member in group["tasks"])]
        push = workspace.push_reminders(latest_product,
                                        [name for group in ready for name in group["commits"]])
        notice = {}
    except (Blocked, Invalid, OSError) as error:
        ready, push = [], []
        notice = {"sprint_notice_error": str(error)}
    return {**result, "state": "integrated", "commit": candidate, "approved_by": product.actor,
            "ready_sprints": ready, "push_reminders": push, **notice}
