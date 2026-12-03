"""Plan a release, collect candidate evidence, and publish its catalog atomically."""

from dataclasses import asdict, dataclass, replace
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
import json
import re
import uuid

from . import contracts as contract_copies
from . import delivery_matrix, git, proposals, specs, tasks, workspace
from .catalog import Catalog, EVIDENCE, Effect, materialize
from .errors import Blocked, Invalid
from .points import JUnit_name, Point, attempt_for, evaluate, from_mapping, mappings, point_signature, suite_point_signature
from .publish import _stage, evidence_commit, read_mapping
from .storage import Store, atomic, digest, identifier, inside, now, sequence, string, yaml_bytes, yaml_data
from .suite_runner import suites
from .workspace import Product


@dataclass
class Delivery:
    id: str
    parent: str
    proposals: list[proposals.Proposal]
    candidates: dict[str, str]
    catalog: Catalog
    changes: dict
    points: dict
    published_points: dict
    reasons: dict
    contracts: dict
    suites: dict
    suite_contracts: dict
    plans: list
    untraced: dict


def _heads(product, requested):
    candidates = {name: repo.head() for name, repo in product.repos.items() if name != product.docs.name}
    for name, revision in requested.items():
        if name == product.docs.name:
            raise Invalid("The specs repository is configuration support, not a delivery candidate")
        repo = product.resolve_repo(name)
        sha = git.resolve(repo.path, revision)
        if not git.ancestor(repo.path, sha, candidates[name]):
            raise Blocked(f"{name}: candidate is outside its local integration history")
        candidates[name] = sha
    return candidates


def _patch_id(path: Path, diff: bytes):
    if not diff.strip():
        return None
    result = git.run(path, "patch-id", "--stable", data=diff, check=False)
    if result.returncode or not result.stdout.strip():
        return None
    return git.text(result).split()[0]


def _commit_patch_id(path: Path, commit: str):
    return _patch_id(path, git.run(path, "show", "--format=", "--no-ext-diff", "--no-renames", commit).stdout)


def _delivered_commits(previous_candidates, repo_name):
    return sorted({sha for (_, name), shas in previous_candidates.items() if name == repo_name for sha in shas})


def _candidate_patch_ids(repo, name, candidate, previous_candidates):
    """Patch identities of commits that this candidate adds to its delivered history."""
    delivered = _delivered_commits(previous_candidates, name)
    args = ["rev-list", "--no-merges", candidate, *(["--not", *delivered] if delivered else [])]
    identities = {}
    for commit in git.text(git.run(repo.path, *args)).splitlines():
        if identity := _commit_patch_id(repo.path, commit):
            identities.setdefault(identity, commit)
    return identities


def _excluded_patch_ids(repo, task, plan):
    """Patch identities that represent the excluded task's own code changes."""
    base, tested = plan.get("base"), plan.get("tested")
    if not (isinstance(base, str) and isinstance(tested, str)
            and git.resolve(repo.path, base, required=False)
            and git.resolve(repo.path, tested, required=False)):
        return None
    identities = {}
    for commit in git.text(git.run(repo.path, "rev-list", "--first-parent", "--no-merges",
                                   f"{base}..{tested}")).splitlines():
        if identity := _commit_patch_id(repo.path, commit):
            identities.setdefault(identity, commit)
    combined = _patch_id(repo.path, git.run(repo.path, "diff", "--no-ext-diff", "--no-renames",
                                            base, tested).stdout)
    if combined:
        identities.setdefault(combined, tested)
    return identities


def _unresolved_findings(product, proposal, findings=None):
    decided = {entry.get("finding") for entry in proposal.data.get("decisions", [])
               if entry.get("decision") not in {"deferred", "postponed"}}
    records = findings if findings is not None else proposals.findings(product, proposal)
    return {key: value for key, value in records.items() if key not in decided}

def _finding_blocks_selected(proposal, finding):
    return bool(finding.get("blocks") and any(
        (definition := proposal.tasks.get(tuple(pair))) is not None
        and definition.get("state") != "cancelled" for pair in finding.get("affected", [])))


def _finding_blockers(product, selected):
    blockers = []
    for proposal in selected:
        findings = proposals.findings(product, proposal)
        reviewed = {entry.get("finding") for entry in proposal.data.get("decisions", [])}
        unresolved = _unresolved_findings(product, proposal, findings)
        pending = set(findings) - reviewed
        pending.update(key for key, finding in unresolved.items() if _finding_blocks_selected(proposal, finding))
        if pending:
            blockers.append(f"{proposal.id}: review findings {', '.join(sorted(pending))}")
    return blockers


def _candidate_plans(product, proposals_list, candidates, previous_candidates=None, store=None):
    assigned = {p.id: p for p in proposals_list}
    previous_candidates = previous_candidates or {}
    def was_delivered(ref, repo, commit):
        return any(git.ancestor(repo.path, commit, prior)
                   for prior in previous_candidates.get((ref, repo.name), []))
    plan_records = []
    for proposal in proposals_list:
        unresolved = _unresolved_findings(product, proposal)
        blocking = [key for key, finding in unresolved.items() if _finding_blocks_selected(proposal, finding)]
        if blocking:
            raise Blocked(f"{proposal.id}: blocking findings {', '.join(sorted(blocking))}")
        for (task_id, task_repo), definition in proposal.tasks.items():
            if definition.get("state") == "cancelled":
                continue
            for repo in [task_repo]:
                repository = product.resolve_repo(repo)
                sha = candidates[repo]
                plan = tasks.state_at(proposal, repository, task_id, sha)
                def replacement_ready(other_id, other_definition):
                    other = tasks.state_at(proposal, repository, other_id, sha)
                    tested = other.get("tested") if other else None
                    return bool(other and other.get("state") == "implemented"
                                and other.get("agreement") == tasks._agreement(proposal, other_definition)
                                and isinstance(tested, str) and git.resolve(repository.path, tested, required=False)
                                and git.ancestor(repository.path, tested, sha)
                                and tasks.integration_approved(proposal, repository, other_id, sha, other))
                tested = plan.get("tested") if plan else None
                if (not plan or plan.get("state") != "implemented"
                        or not tasks.agreement_usable(proposal, definition, plan, repo, replacement_ready)
                        or not isinstance(tested, str) or not git.resolve(repository.path, tested, required=False)
                        or not git.ancestor(repository.path, tested, sha)):
                    raise Blocked(f"{repo}: candidate does not contain current implementation of {proposal.id}/{task_id}")
                if not tasks.integration_approved(proposal, repository, task_id, sha, plan):
                    raise Blocked(f"{repo}: candidate has no applicable integration approval for {proposal.id}/{task_id}")
                if store is not None:
                    tasks.verify_local_evidence(product, store, proposal, repository, task_id, plan)
                plan_records.append(plan)
    for name, sha in candidates.items():
        repo = product.resolve_repo(name)
        transported = []
        for provenance_ref, implementation in git.refs(repo.path, "refs/dsdd/provenance/").items():
            match = re.fullmatch(rf"refs/dsdd/provenance/({proposals.REF})/({proposals.TASK})/{re.escape(name)}/([0-9a-f]+)", provenance_ref)
            if not match or match[3] != implementation:
                raise Blocked(f"{name}: invalid task provenance record {provenance_ref}")
            ref, task = match[1], match[2]
            definition = assigned[ref].tasks.get((task, name)) if ref in assigned else None
            if definition is not None and definition.get("state") != "cancelled":
                continue
            plan = read_mapping(repo.path, implementation, tasks.record_path(ref, task), {})
            tested = plan.get("tested")
            evidence = tested if isinstance(tested, str) and git.resolve(repo.path, tested, required=False) else implementation
            if was_delivered(ref, repo, evidence) or was_delivered(ref, repo, implementation):
                continue
            if git.ancestor(repo.path, implementation, sha):
                raise Blocked(f"{name}: candidate history contains excluded or cancelled work {ref}/{task}")
            transported.append((ref, task, plan))
        if transported:
            candidate_ids = _candidate_patch_ids(repo, name, sha, previous_candidates)
            for ref, task, plan in transported:
                identities = _excluded_patch_ids(repo, task, plan)
                if identities is None:
                    raise Blocked(f"{name}: excluded or cancelled work {ref}/{task} has insufficient "
                                  "provenance to verify the candidate")
                for identity, commit in identities.items():
                    if identity in candidate_ids:
                        raise Blocked(f"{name}: candidate history contains transported excluded or cancelled work "
                                      f"{ref}/{task} ({candidate_ids[identity]} repeats {commit})")
        history = git.run(repo.path, "log", "--full-history", "--format=", "--name-only", "--no-renames", "-z",
                          sha, "--", "docs/plans").stdout.decode(errors="surrogateescape")
        for path in set(filter(None, history.split("\0"))):
            spec = re.fullmatch(rf"docs/plans/({proposals.REF})/({proposals.TASK})/plan\.yaml", path)
            if not spec:
                continue
            ref, task = spec.groups()
            definition = assigned[ref].tasks.get((task, name)) if ref in assigned else None
            if definition is not None and definition.get("state") != "cancelled":
                continue
            revisions = git.text(git.run(repo.path, "log", "--full-history", "--format=%H", sha, "--", path)).splitlines()
            for revision in revisions:
                plan = read_mapping(repo.path, revision, path, {})
                tested = plan.get("tested")
                evidence = tested if isinstance(tested, str) and git.resolve(repo.path, tested, required=False) else revision
                if plan.get("state") == "implemented" and not was_delivered(ref, repo, evidence):
                    raise Blocked(f"{name}: candidate history contains excluded or cancelled work {ref}/{task}")
    return plan_records


def _impact(product, parent, candidates, catalog, plans):
    release_files = [path for path in git.files(product.root, parent, "release")
                     if re.fullmatch(r"release/[^/]+/release\.yaml", path)]
    releases = [read_mapping(product.root, parent, path) for path in release_files]
    last = max((r for r in releases if r.get("state") == "delivered"),
               key=lambda r: r["published_at"], default={})
    baseline = read_mapping(product.root, parent, "specs/_map.yaml", {}).get("baseline", {})
    paths = {}
    for repo, sha in candidates.items():
        old = last.get("candidates", {}).get(repo) or baseline.get(repo)
        repo_path = product.resolve_repo(repo).path
        resolved = git.resolve(repo_path, old, required=False) if old else None
        paths[repo] = (git.changed(repo_path, resolved, sha)
                       if resolved and git.ancestor(repo_path, resolved, sha) else None)
    affected = set()
    resolved = {repo: set() for repo in paths}
    for item in catalog.items.values():
        hits = []
        for line in item.parts.get("Evidence", ()):
            match = EVIDENCE.fullmatch(line.removeprefix("- **Evidence** (internal):").strip().removeprefix("- "))
            if not match or match[1] not in paths:
                continue
            repo, evidence_sha, path = match[1], match[2], match[3]
            changed = paths[repo]
            if changed is None:
                repo_path = product.resolve_repo(repo).path
                base = git.resolve(repo_path, evidence_sha, required=False)
                if base and git.ancestor(repo_path, base, candidates[repo]):
                    changed = git.changed(repo_path, base, candidates[repo])
            if changed is not None and path in changed:
                hits.append((repo, path))
        if hits:
            affected.add(item.id)
            for repo, path in hits:
                resolved[repo].add(path)
    map_data = read_mapping(product.root, parent, "specs/_map.yaml", {})
    for entry in map_data.get("entries", []):
        if entry.get("path") in (paths.get(entry.get("repo")) or set()):
            affected.update(entry.get("requirements", []))
            resolved[entry["repo"]].add(entry["path"])
    for plan in plans:
        affected.update(plan.get("regression", []))
    return affected, {name: sorted(difference - resolved[name]) if difference is not None else None
                      for name, difference in paths.items()}


def prepare(product: Product, release: str, selected: list[str], requested: dict, *, parent=None, store=None):
    identifier(release, "release ID")
    if len(set(selected)) != len(selected) or not selected:
        raise Invalid("Select one or more distinct proposals")
    parent = parent or product.docs.head()
    existing = read_mapping(product.root, parent, f"release/{release}/release.yaml")
    if existing is not None:
        if set(existing["proposals"]) != set(selected):
            raise Blocked(f"{release} has already been used for different proposals")
        return existing
    candidates = _heads(product, requested)
    delivered = proposals.delivered(product, parent)
    if delivered.intersection(selected):
        raise Blocked("A selected proposal has already been delivered")
    frozen = [proposals.frozen(product, name, at=parent) for name in selected]
    previous_candidates = {}
    for path in git.files(product.root, parent, "release"):
        if not re.fullmatch(r"release/[^/]+/release\.yaml", path):
            continue
        record = read_mapping(product.root, parent, path, {})
        if record.get("state") != "delivered":
            continue
        for ref in record.get("proposals", {}):
            for name, sha in record.get("candidates", {}).items():
                previous_candidates.setdefault((ref, name), []).append(sha)
    plans = _candidate_plans(product, frozen, candidates, previous_candidates, store)
    catalog = Catalog.read(product.root, parent)
    catalog.require_valid()
    raw = read_mapping(product.root, parent, "specs/_points.yaml", {"points": []})
    baseline_points = from_mapping(raw["points"])
    changes = {}
    changed_points = {}
    contracts = {}
    for proposal in frozen:
        delta = proposals.rebase(product, proposal, catalog)
        conflicts = proposals.overlapping(changes, delta)
        if conflicts:
            raise Blocked(f"Selected proposals overlap: {', '.join(sorted(conflicts))}")
        changes.update(delta)
        changed_points.update(proposal.points)
        for key, entry in proposal.contracts.items():
            if key in contracts and contracts[key] != entry:
                raise Blocked(f"Selected proposals use different contracts under {key}")
            contracts[key] = entry
    touched_modules = {item.spec_module for e in changes.values() for item in (e.before, e.after) if item}
    affected, untraced = _impact(product, parent, candidates, catalog, plans)
    points = {}
    reasons = {}
    for key, point in baseline_points.items():
        item = catalog.items.get(point.case)
        if not item or point.case in changes:
            continue
        if point.mode == "automated":
            reason = "automated regression"
        elif item.parts.get("Priority") and "High" in item.parts["Priority"][0]:
            reason = "High priority"
        elif point.case in affected or item.parent in affected:
            reason = "candidate changes affect the case"
        elif item.spec_module in touched_modules:
            reason = "impact cannot be excluded in a touched module"
        else:
            continue
        reasons[key] = reason
        points[key] = point
    points.update(changed_points)
    reasons.update({key: "approved proposal" for key in changed_points})
    published_points = {key: p for key, p in baseline_points.items() if p.case not in changes}
    published_points.update({key: p for key, p in changed_points.items() if changes[p.case].after})
    for case in catalog.items.values():
        if case.kind == "case" and case.id not in changes and not any(p.case == case.id for p in baseline_points.values()):
            raise Blocked(f"{case.id}: migrate its legacy verification declarations to stable points before delivery")

    old_contracts = read_mapping(product.root, parent, "specs/_points.yaml", {}).get("contracts", {})
    full_contracts = {**old_contracts, **contracts}
    contract_paths = {}
    for contract_id, contract in full_contracts.items():
        path = contract.get("path")
        if path in contract_paths and contract_paths[path] != contract_id:
            raise Blocked(f"Shared contracts {contract_paths[path]} and {contract_id} use the same file: {path}")
        contract_paths[path] = contract_id
    available = suites.configured(product, parent)
    required = {key: suite for key, suite in available.items() if suite.regression}
    scope = {}
    per_point = {}
    for point in points.values():
        for name in point.participants:
            product.resolve_repo(name)
        if point.contract:
            entry = full_contracts.get(point.contract)
            if entry is None:
                raise Blocked(f"{point.key}: missing contract {point.contract}")
            contract_copies.verify(product, entry, candidates, point.participants)
        else:
            entry = None
        per_point[point.key] = entry
        for link in point.links:
            key = (link.repo, link.suite)
            if key not in available:
                raise Blocked(f"{point.key}: missing suite {link.repo}/{link.suite}")
            required[key] = available[key]
            data = scope.setdefault(key, {"contracts": {}, "points": {}})
            if point.contract:
                data["contracts"][point.contract] = entry
            data["points"][point.key] = suite_point_signature(point, link.repo, candidates, entry)
    for key in required:
        scope.setdefault(key, {})
    return Delivery(release, parent, frozen, candidates, catalog, changes, points, published_points, reasons,
                    full_contracts, required, scope, plans, untraced)


def _records(store, namespace, delivery, *, run=None, retry=False):
    output = {}
    for key, suite in delivery.suites.items():
        requirements = delivery.suite_contracts[key]
        signature, _ = suites.signature(suite, delivery.candidates, requirements)
        history = suites.history(store, namespace, signature)
        latest = history[-1] if history else None
        if run:
            required = {(link.classname, JUnit_name(link.name)) for point in delivery.points.values()
                        for link in point.links if (link.repo, link.suite) == key}
            statuses = {(test["classname"], JUnit_name(test["name"])) for test in latest["tests"]
                        if test["status"] == "passed"} if latest else set()
            repeat = bool(retry and latest and (not latest["complete"] or required - statuses
                          or latest.get("duplicate_tests")
                          or not any(test["status"] in {"passed", "failed"} for test in latest["tests"])
                          or any(test["status"] == "failed" for test in latest["tests"])))
            output[key] = suites.execute(store, run, namespace, suite, delivery.candidates, requirements,
                                         retry=repeat, specs_sha=delivery.parent)
        elif latest:
            output[key] = latest
    return output


def _point_attempts(store: Store, namespace: str, delivery: Delivery, active: dict) -> dict:
    # A suite attempt is applicable only to its complete current point set.
    return dict(active)


def _manual(store: Store, namespace: str, delivery: Delivery, product: Product, manual: list[dict],
            exceptions: list[dict], *, persist=True):
    path = f"manual/{namespace}.json"
    record = store.read(path, {"manual": [], "exceptions": []})
    for entry in manual:
        key = entry.get("point")
        point = delivery.points.get(key)
        if not point or point.mode != "manual" or entry.get("result") not in {"passed", "failed", "pending", "blocked", "omitted"}:
            raise Invalid(f"Invalid manual verification result: {key}")
        signature = point_signature(point, delivery.candidates, delivery.contracts.get(point.contract))
        saved = {"point": key, "signature": signature, "result": entry["result"], "actor": product.actor}
        if entry["result"] in {"blocked", "omitted"}:
            saved["reason"] = string(entry.get("reason"), f"{key} reason")
        prior = next((old for old in reversed(record["manual"]) if old["point"] == key), None)
        if prior is None or any(prior.get(k) != v for k, v in saved.items()):
            record["manual"].append({**saved, "id": uuid.uuid4().hex[:16], "recorded": now()})
    for entry in exceptions:
        saved = {key: string(entry.get(key), f"exception {key}") for key in ("attempt", "reason")}
        point_key = entry.get("point")
        point = delivery.points.get(point_key) if point_key else None
        if point_key and not point:
            raise Invalid(f"Unknown exception point: {point_key}")
        if point:
            saved["point"] = point_key
        if entry.get("defect") is not None:
            saved["defect"] = string(entry["defect"], "exception defect")
        if not point or point.mode == "automated":
            saved.update({key: string(entry.get(key), f"exception {key}")
                          for key in ("repo", "suite", "name")})
            saved["classname"] = entry.get("classname")
            if not isinstance(saved["classname"], str):
                raise Invalid("exception classname: expected text")
            if not point and (saved["repo"], saved["suite"]) not in delivery.suites:
                raise Invalid("Exception names an unknown suite")
        saved["actor"] = product.actor
        if saved not in record["exceptions"]:
            record["exceptions"].append(saved)
    if persist and (manual or exceptions):
        store.write(path, record)
    return record


def _matrix_journal_path(namespace):
    return f"delivery/{namespace}/matrix-pending.json"

def _recover_matrix_inputs(store, namespace, matrix_raw):
    name = _matrix_journal_path(namespace)
    journal = store.read(name)
    if journal is None:
        return
    if (not isinstance(journal, dict) or not isinstance(journal.get("transaction_id"), str)
            or not journal["transaction_id"] or not isinstance(journal.get("seen"), dict)
            or not all(isinstance(journal.get(key), str) for key in ("before_hash", "after_hash", "matrix_hash"))):
        raise Blocked(f"Invalid interrupted matrix update; preserve and inspect {inside(store.path, name)}")
    current = store.read(f"manual/{namespace}.json", {"manual": [], "exceptions": []})
    checksum = digest(current)
    if checksum == journal.get("before_hash"):
        after = journal.get("after")
        if (not isinstance(after, dict) or digest(after) != journal.get("after_hash")
                or digest(matrix_raw) != journal.get("matrix_hash")):
            raise Blocked(f"Interrupted matrix update is ambiguous; preserve and inspect {inside(store.path, name)}")
        store.write(f"manual/{namespace}.json", after)
        store.write(f"delivery/{namespace}/matrix-inputs.json", journal["seen"])
        inside(store.path, name).unlink()
        return
    if checksum == journal.get("after_hash"):
        seen_path = f"delivery/{namespace}/matrix-inputs.json"
        applied = store.read(seen_path, {})
        if applied.get("transaction_id") == journal.get("transaction_id"):
            inside(store.path, name).unlink()
            return
        if digest(matrix_raw) == journal.get("matrix_hash"):
            store.write(seen_path, journal["seen"])
            inside(store.path, name).unlink()
            return
    raise Blocked(f"Interrupted matrix update is ambiguous; preserve and inspect {inside(store.path, name)}")

def _commit_matrix_inputs(store, namespace, matrix_file, matrix_raw, before, after, seen):
    name = _matrix_journal_path(namespace)
    if before != after:
        transaction_id = uuid.uuid4().hex
        seen = {**seen, "transaction_id": transaction_id}
        journal = {"transaction_id": transaction_id, "matrix_hash": digest(matrix_raw),
                   "before_hash": digest(before), "after_hash": digest(after),
                   "before": before, "after": after, "seen": seen}
        store.write(name, journal)
        delivery_matrix.verify_unchanged(matrix_file, matrix_raw)
        store.write(f"manual/{namespace}.json", after)
        delivery_matrix.verify_unchanged(matrix_file, matrix_raw)
        store.write(f"delivery/{namespace}/matrix-inputs.json", seen)
        inside(store.path, name).unlink()
    else:
        delivery_matrix.verify_unchanged(matrix_file, matrix_raw)
        store.write(f"delivery/{namespace}/matrix-inputs.json", seen)


def _incorporate_previous_matrix(store, namespace, product, prepared, target, raw, manual, exceptions, seen):
    """Record newly edited decisions against the prior, pinned selection."""
    context = seen.get("matrix_context")
    if not isinstance(context, dict):
        raise Blocked(f"Prior matrix selection inputs are unavailable; preserve and inspect {target}")
    try:
        points = from_mapping(context["points"], "prior matrix points")
        candidates, contracts = context["candidates"], context["contracts"]
        suites_by_key = {tuple(key): None for key in context["suites"]}
        if not isinstance(candidates, dict) or not isinstance(contracts, dict):
            raise ValueError("invalid pinned inputs")
        previous = SimpleNamespace(points=points, candidates=candidates, contracts=contracts, suites=suites_by_key)
        recorded = seen.get("manual", {})
        if set(recorded) - {entry["point"] for entry in manual}:
            raise Blocked(f"Recorded results were deleted; preserve and inspect {target}")
        old_exceptions = seen.get("exception_entries", [])
        if exceptions[:len(old_exceptions)] != old_exceptions:
            raise Blocked(f"Recorded exceptions were changed or deleted; preserve and inspect {target}")
        additions = [entry for entry in manual if recorded.get(entry["point"]) != digest(entry)]
        new_exceptions = exceptions[len(old_exceptions):]
        with store.lock(f"{product.key}/docs-publication"):
            if product.docs.head() != prepared.parent:
                raise CandidateAdvanced("Specs changed before recording previous matrix decisions")
            with git.hold_ref(product.root, product.docs.branch, prepared.parent):
                before = store.read(f"manual/{namespace}.json", {"manual": [], "exceptions": []})
                after = _manual(store, namespace, previous, product, additions, new_exceptions, persist=False)
                next_seen = {**seen, "manual": {entry["point"]: digest(entry) for entry in manual},
                             "exceptions": digest(exceptions), "exception_entries": exceptions}
                _commit_matrix_inputs(store, namespace, target, raw, before, after, next_seen)
    except (KeyError, TypeError, ValueError, Invalid) as error:
        raise Blocked(f"Prior matrix selection inputs are invalid; preserve and inspect {target}: {error}") from error


def _known_defect(delivery, key):
    effect = getattr(delivery, "changes", {}).get(key)
    item = effect.after if effect is not None else delivery.catalog.items.get(key)
    return bool(item and item.kind == "defect")


def _unlinked_failures(delivery, attempts, record):
    linked = {(link.repo, link.suite, link.classname, JUnit_name(link.name))
              for point in delivery.points.values() for link in point.links}
    rows = []
    for key in sorted(delivery.suites):
        attempt = attempts.get(key)
        if not attempt or not attempt.get("complete") or attempt.get("duplicate_tests"):
            continue
        for test in attempt["tests"]:
            identity = (*key, test["classname"], JUnit_name(test["name"]))
            if test["status"] != "failed" or identity in linked:
                continue
            accepted = [item for item in record["exceptions"] if not item.get("point")
                        and item.get("attempt") == attempt["id"]
                        and (item.get("repo"), item.get("suite"), item.get("classname"),
                             JUnit_name(item.get("name", ""))) == identity
                        and (not item.get("defect") or _known_defect(delivery, item["defect"]))]
            rows.append({"repo": key[0], "suite": key[1], "classname": test["classname"],
                         "name": test["name"], "attempt": attempt["id"], "status": "failed",
                         "exceptions": accepted})
    return rows


def _matrix(delivery, attempts, record, evidence_by_point=None):
    applicable = attempts if evidence_by_point is None else evidence_by_point
    manual = {}
    for entry in record["manual"]:
        point = delivery.points.get(entry["point"])
        if point and entry["signature"] == point_signature(point, delivery.candidates, delivery.contracts.get(point.contract)):
            manual[point.key] = entry
    required_points = []
    blockers = []
    for key, point in sorted(delivery.points.items()):
        status = evaluate(point, applicable, manual)
        attempt_ids = sorted({attempt["id"] for link in point.links
                              if (attempt := attempt_for(applicable, point, link))})
        failure_attempts = set()
        if point.mode == "manual" and status == "failed" and manual[key].get("id"):
            failure_attempts.add(manual[key]["id"])
            attempt_ids.append(manual[key]["id"])
        for link in point.links:
            attempt = attempt_for(applicable, point, link)
            if attempt and attempt["complete"] and any(
                test["status"] == "failed" and test["classname"] == link.classname
                and JUnit_name(test["name"]) == JUnit_name(link.name) for test in attempt["tests"]
            ):
                failure_attempts.add(attempt["id"])
        accepted = [item for item in record["exceptions"] if item.get("point") == key
                    and item["attempt"] in failure_attempts
                    and (not item.get("defect") or _known_defect(delivery, item["defect"]))]
        if point.mode == "automated":
            link_results = []
            links_detail = []
            used_exceptions = []
            for link in point.links:
                attempt = attempt_for(applicable, point, link)
                matching = [] if not attempt or not attempt["complete"] or attempt.get("duplicate_tests") else [
                    test for test in attempt["tests"] if test["classname"] == link.classname
                    and JUnit_name(test["name"]) == JUnit_name(link.name)
                ]
                if not matching or any(test["status"] == "skipped" for test in matching):
                    link_results.append("pending")
                elif any(test["status"] == "failed" for test in matching):
                    covered = [item for item in accepted if item.get("repo") == link.repo
                               and item.get("suite") == link.suite and item.get("classname") == link.classname
                               and JUnit_name(item.get("name", "")) == JUnit_name(link.name)
                               and item["attempt"] == attempt["id"]]
                    used_exceptions.extend(covered)
                    link_results.append("excepted" if covered else "failed")
                else:
                    link_results.append("passed")
                links_detail.append({**vars(link), "status": "failed" if link_results[-1] == "excepted" else link_results[-1],
                                     "accepted_with_exception": link_results[-1] == "excepted",
                                     "attempt": attempt["id"] if attempt else None})
            accepted = used_exceptions
            waived = bool(link_results) and all(value in {"passed", "excepted"} for value in link_results)
        else:
            link_results = []
            links_detail = []
            waived = (status == "omitted" or
                      (bool(failure_attempts) and failure_attempts == {item["attempt"] for item in accepted}))
        if status != "passed" and not waived:
            blockers.append(f"{key}: {status}")
        if "pending" in link_results and status != "pending":
            blockers.append(f"{key}: pending test link")
        required_points.append({"case": point.case, "point": point.point, "mode": point.mode, "status": status,
                                "platform": point.platform, "steps": point.steps, "expected": point.expected,
                                "inclusion": delivery.reasons[key], "attempts": attempt_ids,
                                "manual": ({name: value for name, value in manual[key].items() if name != "instance"}
                                           if key in manual else None),
                                "exceptions": accepted, "links": links_detail})
    for key in sorted(delivery.suites):
        attempt = attempts.get(key)
        if not attempt or not attempt["complete"]:
            blockers.append(f"{'/'.join(key)}: incomplete suite")
            continue
        if attempt.get("duplicate_tests"):
            for classname, name in attempt["duplicate_tests"]:
                blockers.append(f"{'/'.join(key)}: duplicate JUnit identity {classname}/{name}")
            continue
        if not any(test["status"] in {"passed", "failed"} for test in attempt["tests"]):
            blockers.append(f"{'/'.join(key)}: no tests executed")
    for failure in _unlinked_failures(delivery, attempts, record):
        if not failure["exceptions"]:
            blockers.append(f"{failure['repo']}/{failure['suite']}: unlinked failure "
                            f"{failure['classname']}/{failure['name']}")
    return required_points, blockers


def _case_summary(matrix):
    groups = {}
    for row in matrix:
        groups.setdefault((row["case"], row["platform"]), []).append(row)
    result = []
    for (case, platform), rows in sorted(groups.items()):
        states = {row["status"] for row in rows}
        if "failed" in states:
            status = "failed"
        elif states & {"pending", "blocked"}:
            status = "pending"
        elif states == {"omitted"}:
            status = "omitted"
        elif "omitted" in states and states <= {"passed", "omitted"}:
            status = "partially_verified_with_omission"
        elif states == {"passed"}:
            status = "passed"
        else:
            status = "pending"
        result.append({"case": case, "platform": platform, "status": status, "points": rows})
    return result


def _issues(delivery, matrix, blockers, attempts, record=None):
    lines = [f"# Delivery {delivery.id} issues", "", "## Candidates", ""]
    lines += [f"- {repo} at `{sha}`" for repo, sha in delivery.candidates.items()]
    lines += ["", "## Blockers", ""] + [f"- {message}" for message in blockers]
    lines += ["", "## Attempts and exceptions", ""]
    lines += [f"- {'/'.join(key)}: {attempt['id']} ({attempt['state']})"
              for key, attempt in sorted(attempts.items())]
    for item in matrix:
        if item["mode"] == "manual" and item["status"] in {"failed", "blocked", "omitted"}:
            manual = item.get("manual") or {}
            lines.append(f"- {item['case']}/{item['point']}: {item['status']} · "
                         f"{manual.get('reason', '')} · {manual.get('actor', '')}")
        for link in item.get("links", []):
            if link["status"] != "passed":
                lines.append(f"- {item['case']}/{item['point']} · {link['repo']}/{link['suite']} · "
                             f"{link['classname']}/{link['name']}: {link['status']} "
                             f"(attempt {link['attempt'] or 'none'})")
        for exception in item["exceptions"]:
            lines.append(f"- {exception['point']} / {exception['attempt']}: {exception.get('defect', 'no defect reference')} · "
                         f"{exception['reason']} · {exception['actor']}")
    for failure in _unlinked_failures(delivery, attempts, record or {"exceptions": []}):
        lines.append(f"- {failure['repo']}/{failure['suite']} · {failure['classname']}/{failure['name']}: "
                     f"failed (attempt {failure['attempt']})")
        for exception in failure["exceptions"]:
            lines.append(f"  accepted: {exception['reason']} · {exception['actor']}")
    return "\n".join(lines) + "\n"


def _evidence_files(store: Store, namespace: str, folder: str, manual: dict):
    archived = {}
    all_attempts = {}
    indices = sorted((store.path / "attempts" / namespace).glob("*/index.json"))
    for path in indices:
        signature = path.parent.name
        for attempt in suites.history(store, namespace, signature):
            if attempt["state"] == "running":
                continue
            suite = attempt["inputs"]["definition"]
            key = (suite["repo"], suite["name"])
            all_attempts.setdefault(key, []).append(attempt)
            target = f"{folder}/test-results/{key[0]}/{key[1]}/{attempt['id']}"
            archived[f"{target}/attempt.yaml"] = yaml_bytes(attempt)
            if attempt.get("log"):
                log = inside(store.path, f"{attempt['artifact_dir']}/suite.log")
                if log.is_file() and digest(content := log.read_bytes()) == attempt["log"]:
                    archived[f"{target}/suite.log"] = content
            for name, checksum in attempt["reports"].items():
                artifact = inside(store.path, f"{attempt['artifact_dir']}/{name}")
                if artifact.is_file() and digest(content := artifact.read_bytes()) == checksum:
                    archived[f"{target}/{name}"] = content
    archived[f"{folder}/manual.yaml"] = yaml_bytes(manual)
    return archived, all_attempts


def _past_issues(matrix, attempts):
    return any(row["exceptions"] or row["status"] in {"failed", "blocked", "omitted"} for row in matrix) or any(
        not attempt["complete"] or attempt.get("duplicate_tests")
        or not any(test["status"] in {"passed", "failed"} for test in attempt["tests"])
        or any(test["status"] == "failed" for test in attempt["tests"])
        for history in attempts.values() for attempt in history
    )


def _repair_evidence_renames(product, document, candidates):
    """Repair only a unique, byte-identical added path for a deleted citation."""
    content, corrections = document.text, []
    for item in document.items:
        for line in item.parts.get("Evidence", ()):
            citation = line.removeprefix("- **Evidence** (internal):").strip().removeprefix("- ").strip()
            match = EVIDENCE.fullmatch(citation)
            if not match:
                continue
            repo, rev, old_path, line_number, symbol = match.groups()
            if repo not in candidates:
                continue
            try:
                location = product.resolve_repo(repo).path
                source = git.resolve(location, rev, required=False)
                candidate = candidates[repo]
                if not source or not git.ancestor(location, source, candidate):
                    continue
                old = git.blob(location, source, old_path)
                if old is None or git.blob(location, candidate, old_path) is not None:
                    continue
                if not 1 <= int(line_number) <= len(old.splitlines()):
                    continue
                changed = git.run(location, "diff", "--name-status", "--no-renames", "-z",
                                  source, candidate, "--").stdout.decode(errors="surrogateescape").split("\0")
                pairs = list(zip(changed[0::2], changed[1::2]))
                if ("D", old_path) not in pairs:
                    continue
                matches = [path for status, path in pairs if status == "A"
                           and git.blob(location, candidate, path) == old]
                if len(matches) != 1:
                    continue
                detected = git.run(location, "diff", "--name-status", "--find-renames=100%", "-z",
                                   source, candidate, "--").stdout.decode(errors="surrogateescape").split("\0")
                renamed = []
                index = 0
                while index < len(detected) and detected[index]:
                    status = detected[index]
                    width = 3 if status.startswith(("R", "C")) else 2
                    if index + width > len(detected):
                        break
                    if status == "R100":
                        renamed.append((detected[index + 1], detected[index + 2]))
                    index += width
                if renamed.count((old_path, matches[0])) != 1:
                    continue
                if symbol and symbol.rsplit(".", 1)[-1].encode() not in old:
                    continue
                new_path = matches[0]
                replacement = f"{repo}@{candidate} {new_path}:{line_number}"
                if symbol:
                    replacement += f" · {symbol}"
                if not EVIDENCE.fullmatch(replacement):
                    continue
                lines = content.splitlines(keepends=True)
                start = max(item.line, 0)
                end = next((index for index in range(start, len(lines)) if lines[index].startswith("#")), len(lines))
                index = next((index for index in range(start, end)
                              if lines[index].rstrip("\r\n") == line and citation in lines[index]), None)
                if index is None:
                    continue
                lines[index] = lines[index].replace(citation, replacement, 1)
                content = "".join(lines)
                corrections.append({"item": item.id, "before": citation, "after": replacement})
            except (Blocked, Invalid, OSError):
                continue
    return content, corrections


def _catalog_files(product, delivery, diagnostics=None, corrections=None):
    diagnostics = diagnostics if diagnostics is not None else []
    corrections = corrections if corrections is not None else []
    changes = delivery.changes.copy()
    references = {}
    for plan in delivery.plans:
        repo = plan["repo"]
        sha = delivery.candidates[repo]
        for entry in plan.get("evidence", []):
            requirement = entry["requirement"]
            if requirement not in changes:
                before = delivery.catalog.items.get(requirement)
                if before is None:
                    diagnostics.append(f"Plan cites an unknown requirement {requirement}")
                    continue
                changes[requirement] = Effect(before, before)
            after = changes[requirement].after
            if after is None or after.kind != "requirement":
                diagnostics.append(f"Plan cites a removed or invalid requirement {requirement}")
                continue
            path = entry["path"]
            line = entry["line"]
            symbol = entry.get("symbol")
            suffix = f" · {symbol}" if symbol else ""
            references.setdefault(requirement, set()).add(f"{repo}@{sha} {path}:{line}{suffix}")
    for requirement, citations in references.items():
        effect = changes[requirement]
        after = effect.after
        remaining = after.parts.get("Evidence", ())
        existing = {line.removeprefix("- **Evidence** (internal):").strip().removeprefix("- ")
                    for line in remaining}
        new = tuple(f"  - {line}" for line in sorted(citations - existing))
        fields = {**after.parts, "Evidence": (*(remaining or ("- **Evidence** (internal):",)), *new)}
        changes[requirement] = Effect(effect.before, replace(after, parts=fields))
    documents = materialize(delivery.catalog, changes, delivery.id)
    data = read_mapping(product.root, delivery.parent, "specs/_map.yaml", {"spec_modules": {}, "entries": []})
    data["baseline"] = delivery.candidates
    for proposal in delivery.proposals:
        for prefix, name in proposal.data.get("new_spec_modules", {}).items():
            data["spec_modules"][prefix] = {"name": name, "state": "closed", "sources": delivery.candidates}
            file = f"specs/{prefix}.md"
            if file in documents:
                documents[file] = documents[file].replace(f"# {prefix} — {prefix}\n", f"# {prefix} — {name}\n", 1)
    for path, content in list(documents.items()):
        document = specs.parse(content, path)
        repaired, repairs = _repair_evidence_renames(product, document, delivery.candidates)
        if repairs:
            documents[path] = repaired
            document = specs.parse(repaired, path)
            corrections.extend(repairs)
        specs.evidence(product, document, delivery.candidates, diagnostics=diagnostics)
    updated_catalog = Catalog({**delivery.catalog.documents, **{
        Path(path).stem: specs.parse(content, path) for path, content in documents.items()
    }})
    updated_catalog.require_valid()
    entries = {}
    for original in data.get("entries", []):
        entry = dict(original)
        if entry.get("repo") in delivery.candidates and entry.get("path") and git.blob(
            product.resolve_repo(entry["repo"]).path, delivery.candidates[entry["repo"]], entry["path"]
        ) is None:
            diagnostics.append(f"Map entry {entry['id']} is missing in the candidate")
            entries[entry["id"]] = entry
            continue
        requirements = entry.get("requirements", [])
        missing = [key for key in requirements if key not in updated_catalog.items]
        if missing:
            diagnostics.append(f"Map entry {entry['id']} refers to a retired or unknown requirement: "
                               + ", ".join(sorted(missing)))
        valid = [key for key in requirements if key in updated_catalog.items]
        if valid:
            entry["spec_module"] = updated_catalog.items[valid[0]].spec_module
        entries[entry["id"]] = entry
    for plan in delivery.plans:
        for original in plan.get("entry_points", []):
            entry = dict(original, repo=plan["repo"])
            if git.blob(product.resolve_repo(entry["repo"]).path, delivery.candidates[entry["repo"]], entry["path"]) is None:
                diagnostics.append(f"Map entry {entry['id']} is missing in the candidate")
                continue
            if any(key not in updated_catalog.items for key in entry.get("requirements", [])):
                diagnostics.append(f"Map entry {entry['id']} refers to a retired or unknown requirement")
                continue
            entries[entry["id"]] = entry
    data["entries"] = list(entries.values())
    return {**{name: value.encode() for name, value in documents.items()},
            "specs/_map.yaml": yaml_bytes(data),
            "specs/_points.yaml": yaml_bytes({"points": mappings(list(delivery.published_points.values())),
                                             "contracts": delivery.contracts})}


def _selection(product, prepared):
    payload = {"actor": product.actor, "candidates": prepared.candidates,
               "proposals": {p.id: p.revision for p in prepared.proposals},
               "points": sorted(prepared.points),
               "point_definitions": {key: asdict(point) for key, point in sorted(prepared.points.items())},
               "inclusion_reasons": dict(sorted(prepared.reasons.items())),
               "contracts": {key: prepared.contracts[key] for key in sorted(
                   {point.contract for point in prepared.points.values() if point.contract})},
               "suites": {f"{repo}/{name}": asdict(suite)
                          for (repo, name), suite in sorted(prepared.suites.items())}}
    return json.loads(json.dumps(payload))


def _closure_payload(selection, delivery, matrix, attempts, record=None, trace_diagnostics=None, trace_corrections=None):
    """Material current evidence, without irrelevant attempt history or specs SHA."""
    fields = ("id", "state", "complete", "inputs", "exit_code", "reports", "log",
              "tests", "duplicate_tests", "report_errors")
    used_contracts = {point.contract for point in delivery.points.values() if point.contract}
    return json.loads(json.dumps({
        "selection": selection,
        "points": {key: asdict(point) for key, point in sorted(delivery.points.items())},
        "contracts": {key: delivery.contracts[key] for key in sorted(used_contracts)}, "matrix": matrix,
        "trace_diagnostics": sorted(trace_diagnostics or []),
        "trace_corrections": trace_corrections or [],
        "unlinked_failures": _unlinked_failures(delivery, attempts, record or {"exceptions": []}),
        "attempts": {f"{repo}/{suite}": {field: attempt.get(field) for field in fields}
                     for (repo, suite), attempt in sorted(attempts.items())},
    }, sort_keys=True))


def _deliver(product: Product, store: Store, release: str, selected: list[str], *,
             requested: dict, preview: bool, retry: bool, manual: list[dict], exceptions: list[dict],
             confirmation: str | None, close_confirmation: str | None):
    if close_confirmation is not None and (preview or retry or manual or exceptions or confirmation is not None):
        raise Invalid("Final confirmation must be a separate action without selection confirmation or new results")
    specs_sha = product.docs.head()
    product = workspace.at_commit(product, specs_sha)
    prepared = prepare(product, release, selected, requested, parent=specs_sha, store=store)
    if isinstance(prepared, dict):
        return prepared
    namespace = f"{product.key}-{release}"
    if preview and store.read(_matrix_journal_path(namespace)) is not None:
        raise Blocked("An interrupted matrix update requires non-preview recovery before inspection")
    selection = _selection(product, prepared)
    token = digest(selection)
    selection_path = f"delivery/{namespace}/selection.json"
    lock = f"{product.key}/delivery-metadata/{release}"
    with store.lock(lock):
        selections = store.read(selection_path, {"presented": None, "confirmed": None})
        previously_confirmed = selections["confirmed"]
        if preview:
            selections["presented"] = selection
            store.write(selection_path, selections)
        elif confirmation is not None:
            if confirmation != token or selections["presented"] != selection:
                raise Blocked("Confirmation does not match the currently presented delivery selection")
            selections["confirmed"] = selection
            store.write(selection_path, selections)
        confirmed = selections["confirmed"]
    if preview and (manual or exceptions or retry or confirmation):
        raise Invalid("Preview is read-only")
    record = {"manual": [], "exceptions": []}
    matrix_file = matrix_raw = None
    matrix_seen_path = f"delivery/{namespace}/matrix-inputs.json"
    if not preview:
        matrix_file, matrix_raw, matrix_manual, matrix_exceptions, _ = delivery_matrix.open_matrix(
            product, store, prepared, recover=lambda raw: _recover_matrix_inputs(store, namespace, raw),
            reconcile=lambda target, raw, manual, exceptions, seen: _incorporate_previous_matrix(
                store, namespace, product, prepared, target, raw, manual, exceptions, seen))
        delivery_matrix.verify_retired(product, store, prepared)
        seen = store.read(matrix_seen_path, {"manual": {}, "exceptions": None})
        missing_manual = set(seen.get("manual", {})) - {entry["point"] for entry in matrix_manual}
        if missing_manual:
            raise Blocked("Do not delete recorded matrix results; set the point to pending to change it")
        previous_exceptions = seen.get("exception_entries", [])
        if matrix_exceptions[:len(previous_exceptions)] != previous_exceptions:
            raise Blocked("Recorded matrix exceptions cannot be changed or deleted; preserve them for review")
        changed_manual = [entry for entry in matrix_manual
                          if seen.get("manual", {}).get(entry["point"]) != digest(entry)]
        exceptions_hash = digest(matrix_exceptions)
        changed_exceptions = matrix_exceptions[len(previous_exceptions):]
        if close_confirmation is not None and (changed_manual or changed_exceptions):
            raise Blocked("Editable matrix has new decisions; present results again before final confirmation")
        if {entry.get("point") for entry in manual} & {entry["point"] for entry in changed_manual}:
            raise Blocked("The same manual point changed in the matrix and command; reconcile the inputs")
        manual = [*changed_manual, *manual]
        exceptions = [*changed_exceptions, *exceptions]
    if preview:
        record = store.read(f"manual/{namespace}.json", record)
        attempts = _records(store, namespace, prepared)
    else:
        with store.lock(f"{product.key}/delivery-metadata/{release}"), store.lock(f"{product.key}/docs-publication"):
            if product.docs.head() != prepared.parent:
                raise CandidateAdvanced("Specs changed before recording delivery decisions")
            with git.hold_ref(product.root, product.docs.branch, prepared.parent):
                before = store.read(f"manual/{namespace}.json", {"manual": [], "exceptions": []})
                record = _manual(store, namespace, prepared, product, manual, exceptions, persist=False)
                next_seen = {**seen, "manual": {entry["point"]: digest(entry) for entry in matrix_manual},
                             "exceptions": exceptions_hash, "exception_entries": matrix_exceptions}
                _commit_matrix_inputs(store, namespace, matrix_file, matrix_raw, before, record, next_seen)
        attempts = _records(store, namespace, prepared, run=product, retry=retry)
    matrix, blockers = _matrix(prepared, attempts, record, _point_attempts(store, namespace, prepared, attempts))
    trace_diagnostics, trace_corrections = [], []
    catalog_updates = _catalog_files(product, prepared, trace_diagnostics, trace_corrections)
    blockers.extend(_finding_blockers(product, prepared.proposals))
    if not preview and confirmed != selection:
        blockers.append("Delivery selection requires explicit confirmation before publication")
    closure = _closure_payload(selection, prepared, matrix, attempts, record, trace_diagnostics, trace_corrections)
    closure_token = digest(closure)
    closure_required = selections.get("closure_confirmed") != closure
    if not preview:
        with store.lock(lock):
            selections = store.read(selection_path, {"presented": None, "confirmed": None})
            if close_confirmation is not None:
                if (blockers or close_confirmation != closure_token
                        or selections.get("closure_presented") != closure
                        or selections.get("confirmed") != selection):
                    raise Blocked("Final confirmation does not match the currently presented results")
                selections["closure_confirmed"] = closure
            elif not blockers:
                selections["closure_presented"] = closure
            closure_required = selections.get("closure_confirmed") != closure
            store.write(selection_path, selections)
        if closure_required and not blockers:
            blockers.append("Delivery closure requires explicit confirmation of the presented results")
    result = {"release": release, "state": "preview" if preview else "blocked" if blockers else "delivered",
              "proposals": {p.id: p.revision for p in prepared.proposals}, "candidates": prepared.candidates,
              "matrix": matrix, "case_summary": _case_summary(matrix), "unlinked_failures": _unlinked_failures(prepared, attempts, record),
              "blockers": blockers, "untraced": prepared.untraced, "trace_diagnostics": trace_diagnostics,
              "trace_corrections": trace_corrections,
              "configuration_specs_sha": prepared.parent, "selection": selection,
              "confirmation_token": token, "confirmation_required": confirmed != selection,
              "closure_confirmation_token": closure_token if not preview else None,
              "closure_confirmation_required": closure_required,
              "selection_change": {"before": previously_confirmed, "after": selection}
                                  if previously_confirmed is not None and previously_confirmed != selection else None,
              "suites": [{"repo": key[0], "suite": key[1],
                          "attempt": attempts[key]["id"] if key in attempts else None,
                          "complete": bool(attempts.get(key, {}).get("complete"))} for key in sorted(prepared.suites)]}
    if preview:
        return result
    delivery_matrix.verify_unchanged(matrix_file, matrix_raw)
    snapshot_data = {"release": release, "selection": selection, "case_summary": result["case_summary"],
                     "unlinked_failures": result["unlinked_failures"], "blockers": blockers,
                     "trace_diagnostics": trace_diagnostics, "trace_corrections": trace_corrections}
    snapshot_path = delivery_matrix.snapshot(product, prepared, snapshot_data)
    result["editable_matrix"] = matrix_file.relative_to(product.root).as_posix()
    result["results_snapshot"] = snapshot_path.relative_to(product.root).as_posix()
    folder = f"release/{release}"
    archived, history = _evidence_files(store, namespace, folder, record)
    issues = _issues(prepared, matrix, blockers, attempts, record)
    if _past_issues(matrix, history):
        issues += "\n## Attempt history\n\n"
        for key, entries in sorted(history.items()):
            for r in sorted(entries, key=lambda a: a["started"]):
                state = ("ambiguous" if r.get("duplicate_tests") else
                         "empty" if r["complete"] and not any(t["status"] in {"passed", "failed"} for t in r["tests"]) else
                         "failed" if r["complete"] and any(t["status"] == "failed" for t in r["tests"]) else
                         "complete" if r["complete"] else "incomplete")
                issues += f"- {'/'.join(key)} {r['id']}: {state}\n"
    if blockers:
        filename = f"delivery/{namespace}/{folder}/issues.md"
        atomic(inside(store.path, filename), issues.encode())
        archived[f"{folder}/issues.md"] = issues.encode()
        sha = evidence_commit(product, store, release, prepared.parent, archived)
        return {**result, "issues": str(inside(store.path, filename)), "evidence_commit": sha}
    updates = {**catalog_updates, **archived}
    result.update(published_at=now(), actor=product.actor,
                  archived_results=f"{folder}/published-results.yaml")
    updates[result["archived_results"]] = yaml_bytes(snapshot_data)
    release_record = {key: value for key, value in result.items()
                      if key not in {"editable_matrix", "results_snapshot"}}
    updates[f"{folder}/release.yaml"] = yaml_bytes(release_record)
    if _past_issues(matrix, history):
        updates[f"{folder}/issues.md"] = issues.encode()
    try:
        with store.lock(lock), store.lock(f"{product.key}/docs-publication"), ExitStack() as refs:
            selections = store.read(selection_path, {"presented": None, "confirmed": None})
            if selections["confirmed"] != selection:
                raise Blocked("Delivery selection requires explicit confirmation before publication")
            if selections.get("closure_confirmed") != closure:
                raise Blocked("Delivery closure requires explicit confirmation of the presented results")
            if product.docs.head() != prepared.parent:
                raise CandidateAdvanced("Specs changed before publication")
            for name in sorted(prepared.candidates):
                repo = product.resolve_repo(name)
                refs.enter_context(git.hold_ref(repo.path, repo.branch, repo.head()))
            if _heads(product, requested) != prepared.candidates:
                raise CandidateAdvanced("Delivery candidates changed before publication")
            for proposal in prepared.proposals:
                for (task_id, repo_name), definition in proposal.tasks.items():
                    if definition.get("state") == "cancelled":
                        continue
                    repo = product.resolve_repo(repo_name)
                    plan = tasks.state_at(proposal, repo, task_id, prepared.candidates[repo_name])
                    tasks.verify_local_evidence(product, store, proposal, repo, task_id, plan)
            sha = _stage(product, store, prepared.parent, updates, f"docs: close release {release}",
                         ("specs/", folder + "/"))
            for proposal in prepared.proposals:
                for (task_id, repo_name), definition in proposal.tasks.items():
                    if definition.get("state") == "cancelled":
                        continue
                    repo = product.resolve_repo(repo_name)
                    plan = tasks.state_at(proposal, repo, task_id, prepared.candidates[repo_name])
                    tasks.verify_local_evidence(product, store, proposal, repo, task_id, plan)
            latest_manual = store.read(f"manual/{namespace}.json", {"manual": [], "exceptions": []})
            latest_attempts = _records(store, namespace, prepared)
            latest_matrix, latest_blockers = _matrix(prepared, latest_attempts, latest_manual,
                                                     _point_attempts(store, namespace, prepared, latest_attempts))
            latest_blockers.extend(_finding_blockers(product, prepared.proposals))
            if latest_blockers:
                raise Blocked("Delivery evidence changed before publication: " + "; ".join(latest_blockers))
            if _closure_payload(selection, prepared, latest_matrix, latest_attempts, latest_manual, trace_diagnostics, trace_corrections) != closure:
                raise Blocked("Delivery results changed after final confirmation; present and confirm them again")
            delivery_matrix.verify_unchanged(matrix_file, matrix_raw)
            delivery_matrix.verify_retired(product, store, prepared)
            git.publish(product.root, product.docs.branch, prepared.parent, sha)
    except Blocked as error:
        if product.docs.head() != prepared.parent:
            raise CandidateAdvanced(str(error)) from error
        raise
    return {**result, "commit": sha,
            "push_reminders": workspace.push_reminders(product, [product.docs.name, *prepared.candidates])}


class CandidateAdvanced(Blocked):
    pass


def deliver(product: Product, store: Store, release: str, selected: list[str], *,
            requested: dict, preview: bool, retry: bool, manual: list[dict], exceptions: list[dict],
            confirmation: str | None = None, close_confirmation: str | None = None):
    # Keep manual decisions, retries and publication for this delivery coherent
    # across operations and sessions. The lease is released after interruption.
    with store.lock(f"{product.key}/delivery-run/{release}"):
        for attempt in range(3):
            try:
                return _deliver(product, store, release, selected, requested=requested, preview=preview,
                                retry=retry and attempt == 0, manual=manual if attempt == 0 else [],
                                exceptions=exceptions if attempt == 0 else [],
                                confirmation=confirmation if attempt == 0 else None,
                                close_confirmation=close_confirmation if attempt == 0 else None)
            except CandidateAdvanced:
                if attempt == 2:
                    raise
