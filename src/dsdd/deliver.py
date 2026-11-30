"""Plan a release, collect candidate evidence, and publish its catalog atomically."""

from dataclasses import dataclass, replace
from pathlib import Path
import re
import uuid

from . import contracts as contract_copies
from . import git, proposals, specs, tasks
from .catalog import Catalog, EVIDENCE, Effect, materialize
from .errors import Blocked, Invalid
from .points import JUnit_name, Point, attempt_for, evaluate, from_mapping, mappings, point_signature
from .publish import docs_commit, evidence_commit, read_mapping
from .storage import Store, atomic, digest, identifier, inside, now, sequence, string, yaml_bytes, yaml_data
from .testing import suites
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
    candidates = product.heads()
    for name, revision in requested.items():
        repo = product.resolve_repo(name)
        sha = git.resolve(repo.path, revision)
        if not git.ancestor(repo.path, sha, candidates[name]):
            raise Blocked(f"{name}: candidate is outside its local integration history")
        candidates[name] = sha
    return candidates


def _candidate_plans(product, proposals_list, candidates, already, reversals):
    assigned = {p.id: p for p in proposals_list}
    plan_records = []
    for proposal in proposals_list:
        decisions = {decision.get("finding") for decision in proposal.data.get("decisions", [])}
        unresolved = proposals.findings(product, proposal).keys() - decisions
        if unresolved:
            raise Blocked(f"{proposal.id}: review findings {', '.join(sorted(unresolved))}")
        for task_id, definition in proposal.tasks.items():
            if definition.get("state") == "cancelled":
                continue
            for repo in definition["repos"]:
                repository = product.resolve_repo(repo)
                sha = candidates[repo]
                plan = tasks.state_at(proposal, repository, task_id, sha)
                if (not plan or plan.get("state") != "implemented"
                        or plan.get("agreement") != tasks._agreement(proposal, definition)
                        or not git.ancestor(repository.path, plan["tested"], sha)):
                    raise Blocked(f"{repo}: candidate does not contain current implementation of {proposal.id}/{task_id}")
                plan_records.append(plan)
    for name, sha in candidates.items():
        repo = product.resolve_repo(name)
        for path in git.files(repo.path, sha, "docs/plans"):
            spec = re.fullmatch(rf"docs/plans/({proposals.REF})/({proposals.TASK})/plan\.yaml", path)
            if not spec:
                continue
            ref, task = spec.groups()
            plan = read_mapping(repo.path, sha, path, {})
            if plan.get("state") != "implemented" or ref in already:
                continue
            definition = assigned[ref].tasks.get(task) if ref in assigned else None
            if definition is not None and definition.get("state") != "cancelled":
                continue
            if not _reversed(repo, ref, task, sha, plan, reversals):
                raise Blocked(f"{name}: candidate retains excluded or cancelled work {ref}/{task}")
    return plan_records


def _reversed(repo, ref, task, candidate, plan, reversals):
    for reversal in reversals:
        if (reversal.get("proposal"), reversal.get("task"), reversal.get("repo")) != (ref, task, repo.name):
            continue
        if git.resolve(repo.path, reversal["candidate"]) != candidate:
            continue
        correction = git.resolve(repo.path, reversal["reversal"])
        original = plan["tested"]
        if not git.ancestor(repo.path, original, correction) or not git.ancestor(repo.path, correction, candidate):
            continue
        paths = git.changed(repo.path, plan["base"], original)
        paths = {path for path in paths if not path.startswith(proposals.task_prefix(ref, task) + "/")}
        if all(git.blob(repo.path, plan["base"], path) == git.blob(repo.path, candidate, path) for path in paths):
            return True
    return False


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
        paths[repo] = git.changed(product.resolve_repo(repo).path, old, sha) if old else set()
    affected = set()
    resolved = {repo: set() for repo in paths}
    for item in catalog.items.values():
        hits = []
        for line in item.parts.get("Evidence", ()):
            match = EVIDENCE.fullmatch(line.removeprefix("- **Evidence** (internal):").strip().removeprefix("- "))
            if match and match[3] in paths.get(match[1], set()):
                hits.append((match[1], match[3]))
        if hits:
            affected.add(item.id)
            for repo, path in hits:
                resolved[repo].add(path)
    map_data = read_mapping(product.root, parent, "specs/_map.yaml", {})
    for entry in map_data.get("entries", []):
        if entry.get("path") in paths.get(entry.get("repo"), set()):
            affected.update(entry.get("requirements", []))
            resolved[entry["repo"]].add(entry["path"])
    for plan in plans:
        affected.update(plan.get("regression", []))
    return affected, {name: sorted(difference - resolved[name]) for name, difference in paths.items()}


def prepare(product: Product, release: str, selected: list[str], requested: dict, reversals: list[dict]):
    identifier(release, "release ID")
    if len(set(selected)) != len(selected) or not selected:
        raise Invalid("Select one or more distinct proposals")
    parent = product.docs.head()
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
    plans = _candidate_plans(product, frozen, candidates, delivered, reversals)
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
    touched_modules = {item.module for e in changes.values() for item in (e.before, e.after) if item}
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
        elif item.module in touched_modules:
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
    available = suites.configured(product, candidates)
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
            suite = available[key]
            if point.joint and not set(point.participants).issubset(suite.participants):
                raise Blocked(f"{point.key}: joint suite lacks one or more participants")
            required[key] = suite
            data = scope.setdefault(key, {"contracts": {}, "points": {}})
            if point.contract:
                data["contracts"][point.contract] = entry
            data["points"][point.key] = point_signature(point, candidates, entry)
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
                          or any(test["status"] == "failed" for test in latest["tests"])))
            output[key] = suites.execute(store, run, namespace, suite, delivery.candidates, requirements,
                                         retry=repeat)
        elif latest:
            output[key] = latest
    return output


def _point_attempts(store: Store, namespace: str, delivery: Delivery, active: dict) -> dict:
    by_point = dict(active)
    missing = {key for key, scope in delivery.suite_contracts.items()
               if key not in active and scope.get("points")}
    if not missing:
        return by_point
    expected = {}
    for key in missing:
        _, current = suites.signature(delivery.suites[key], delivery.candidates, delivery.suite_contracts[key])
        expected[key] = digest({field: value for field, value in current.items() if field != "contracts"})
    root = store.path / "attempts" / namespace
    for path in root.glob("*/index.json"):
        for record in suites.history(store, namespace, path.parent.name):
            if record["state"] == "running":
                continue
            inputs = record["inputs"]
            key = (inputs["definition"]["repo"], inputs["definition"]["name"])
            if key not in missing or expected[key] != digest(
                {field: value for field, value in inputs.items() if field != "contracts"}
            ):
                continue
            scope = delivery.suite_contracts[key]
            for point, fingerprint in inputs["contracts"].get("points", {}).items():
                if scope["points"].get(point) != fingerprint:
                    continue
                point_key = (*key, point)
                if point_key not in by_point or record["started"] > by_point[point_key]["started"]:
                    by_point[point_key] = record
    return by_point


def _manual(store: Store, namespace: str, delivery: Delivery, product: Product, manual: list[dict], exceptions: list[dict]):
    path = f"manual/{namespace}.json"
    record = store.read(path, {"manual": [], "exceptions": []})
    for entry in manual:
        key = entry.get("point")
        point = delivery.points.get(key)
        if not point or point.mode != "manual" or entry.get("result") not in {"passed", "failed", "pending"}:
            raise Invalid(f"Invalid manual verification result: {key}")
        instance = string(entry.get("instance"), f"{key} instance or external environment")
        signature = point_signature(point, delivery.candidates, delivery.contracts.get(point.contract))
        saved = {"point": key, "signature": signature, "instance": instance,
                 "result": entry["result"], "actor": product.actor}
        prior = next((old for old in reversed(record["manual"]) if old["point"] == key), None)
        if prior is None or any(prior.get(k) != v for k, v in saved.items()):
            record["manual"].append({**saved, "id": uuid.uuid4().hex[:16], "recorded": now()})
    for entry in exceptions:
        saved = {key: string(entry.get(key), f"exception {key}") for key in ("point", "defect", "attempt", "reason")}
        saved["actor"] = product.actor
        if saved not in record["exceptions"]:
            record["exceptions"].append(saved)
    if manual or exceptions:
        store.write(path, record)
    return record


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
        accepted = [item for item in record["exceptions"] if delivery.reasons[key] != "approved proposal"
                    and item["point"] == key
                    and item["attempt"] in failure_attempts
                    and item["defect"] in delivery.catalog.items
                    and delivery.catalog.items[item["defect"]].kind == "defect"]
        waived = bool(failure_attempts) and failure_attempts == {item["attempt"] for item in accepted}
        if status != "passed" and not waived:
            blockers.append(f"{key}: {status}")
        required_points.append({"case": point.case, "point": point.point, "mode": point.mode, "status": status,
                                "platform": point.platform, "steps": point.steps, "expected": point.expected,
                                "inclusion": delivery.reasons[key], "attempts": attempt_ids,
                                "manual": manual.get(key), "exceptions": accepted})
    linked = {(link.repo, link.suite, link.classname, JUnit_name(link.name))
              for p in delivery.points.values() for link in p.links}
    for key in sorted(delivery.suites):
        attempt = attempts.get(key)
        if not attempt or not attempt["complete"]:
            blockers.append(f"{'/'.join(key)}: incomplete suite")
            continue
        for test in attempt["tests"]:
            if test["status"] == "failed" and (*key, test["classname"], JUnit_name(test["name"])) not in linked:
                blockers.append(f"{'/'.join(key)}: unlinked failure {test['classname']}/{test['name']}")
    return required_points, blockers


def _issues(delivery, matrix, blockers, attempts):
    lines = [f"# Delivery {delivery.id} issues", "", "## Candidates", ""]
    lines += [f"- {repo} at `{sha}`" for repo, sha in delivery.candidates.items()]
    lines += ["", "## Blockers", ""] + [f"- {message}" for message in blockers]
    lines += ["", "## Attempts and exceptions", ""]
    lines += [f"- {'/'.join(key)}: {attempt['id']} ({attempt['state']})"
              for key, attempt in sorted(attempts.items())]
    for item in matrix:
        for exception in item["exceptions"]:
            lines.append(f"- {exception['point']} / {exception['attempt']}: {exception['defect']} · "
                         f"{exception['reason']} · {exception['actor']}")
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
            for name, checksum in attempt["reports"].items():
                artifact = inside(store.path, f"{attempt['artifact_dir']}/{name}")
                if artifact.is_file() and digest(content := artifact.read_bytes()) == checksum:
                    archived[f"{target}/{name}"] = content
    archived[f"{folder}/manual.yaml"] = yaml_bytes(manual)
    return archived, all_attempts


def _past_issues(matrix, attempts):
    return any(row["exceptions"] or row["status"] == "failed" for row in matrix) or any(
        not attempt["complete"] or any(test["status"] == "failed" for test in attempt["tests"])
        for history in attempts.values() for attempt in history
    )


def _catalog_files(product, delivery):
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
                    raise Blocked(f"Plan cites an unknown requirement {requirement}")
                changes[requirement] = Effect(before, before)
            after = changes[requirement].after
            if after is None or after.kind != "requirement":
                raise Blocked(f"Plan cites a removed or invalid requirement {requirement}")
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
    data = read_mapping(product.root, delivery.parent, "specs/_map.yaml", {"modules": {}, "entries": []})
    data["baseline"] = delivery.candidates
    for proposal in delivery.proposals:
        for prefix, name in proposal.data.get("new_modules", {}).items():
            data["modules"][prefix] = {"name": name, "state": "closed", "sources": delivery.candidates}
            file = f"specs/{prefix}.md"
            if file in documents:
                documents[file] = documents[file].replace(f"# {prefix} — {prefix}\n", f"# {prefix} — {name}\n", 1)
    for path, content in documents.items():
        document = specs.parse(content, path)
        specs.evidence(product, document, delivery.candidates)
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
            continue
        requirements = [key for key in entry.get("requirements", []) if key in updated_catalog.items]
        entry["requirements"] = requirements
        if requirements:
            entry["module"] = updated_catalog.items[requirements[0]].module
        entries[entry["id"]] = entry
    for plan in delivery.plans:
        for original in plan.get("entry_points", []):
            entry = dict(original, repo=plan["repo"])
            if git.blob(product.resolve_repo(entry["repo"]).path, delivery.candidates[entry["repo"]], entry["path"]) is None:
                raise Blocked(f"Map entry {entry['id']} is missing in the candidate")
            if any(key not in updated_catalog.items for key in entry.get("requirements", [])):
                raise Blocked(f"Map entry {entry['id']} refers to a retired or unknown requirement")
            entries[entry["id"]] = entry
    data["entries"] = list(entries.values())
    return {**{name: value.encode() for name, value in documents.items()},
            "specs/_map.yaml": yaml_bytes(data),
            "specs/_points.yaml": yaml_bytes({"points": mappings(list(delivery.published_points.values())),
                                             "contracts": delivery.contracts})}


def _deliver(product: Product, store: Store, release: str, selected: list[str], *,
             requested: dict, preview: bool, retry: bool, manual: list[dict], exceptions: list[dict],
             reversals: list[dict]):
    prepared = prepare(product, release, selected, requested, reversals)
    if isinstance(prepared, dict):
        return prepared
    namespace = f"{product.key}-{release}"
    if preview and (manual or exceptions or retry):
        raise Invalid("Preview is read-only")
    record = {"manual": [], "exceptions": []}
    if preview:
        record = store.read(f"manual/{namespace}.json", record)
        attempts = _records(store, namespace, prepared)
    else:
        with store.lock(f"{product.key}/delivery-metadata/{release}"):
            record = _manual(store, namespace, prepared, product, manual, exceptions)
        attempts = _records(store, namespace, prepared, run=product, retry=retry)
    matrix, blockers = _matrix(prepared, attempts, record, _point_attempts(store, namespace, prepared, attempts))
    result = {"release": release, "state": "preview" if preview else "blocked" if blockers else "delivered",
              "proposals": {p.id: p.revision for p in prepared.proposals}, "candidates": prepared.candidates,
              "matrix": matrix, "blockers": blockers, "untraced": prepared.untraced,
              "suites": [{"repo": key[0], "suite": key[1],
                          "attempt": attempts[key]["id"] if key in attempts else None,
                          "complete": bool(attempts.get(key, {}).get("complete"))} for key in sorted(prepared.suites)]}
    if preview:
        return result
    folder = f"release/{release}"
    archived, history = _evidence_files(store, namespace, folder, record)
    issues = _issues(prepared, matrix, blockers, attempts)
    if _past_issues(matrix, history):
        issues += "\n## Attempt history\n\n"
        for key, entries in sorted(history.items()):
            for r in sorted(entries, key=lambda a: a["started"]):
                state = "failed" if r["complete"] and any(t["status"] == "failed" for t in r["tests"]) else (
                    "complete" if r["complete"] else "incomplete"
                )
                issues += f"- {'/'.join(key)} {r['id']}: {state}\n"
    if blockers:
        filename = f"delivery/{namespace}/{folder}/issues.md"
        atomic(inside(store.path, filename), issues.encode())
        archived[f"{folder}/issues.md"] = issues.encode()
        sha = evidence_commit(product, store, release, prepared.parent, archived)
        return {**result, "issues": str(inside(store.path, filename)), "evidence_commit": sha}
    updates = {**_catalog_files(product, prepared), **archived}
    result.update(published_at=now(), actor=product.actor)
    updates[f"{folder}/release.yaml"] = yaml_bytes(result)
    if _past_issues(matrix, history):
        updates[f"{folder}/issues.md"] = issues.encode()
    try:
        sha = docs_commit(product, store, prepared.parent, updates, f"docs: close release {release}",
                          ("specs/", folder + "/"))
    except Blocked as error:
        if product.docs.head() != prepared.parent:
            raise CandidateAdvanced(str(error)) from error
        raise
    return {**result, "commit": sha}


class CandidateAdvanced(Blocked):
    pass


def deliver(product: Product, store: Store, release: str, selected: list[str], *,
            requested: dict, preview: bool, retry: bool, manual: list[dict], exceptions: list[dict],
            reversals: list[dict]):
    for attempt in range(3):
        try:
            return _deliver(product, store, release, selected, requested=requested, preview=preview,
                            retry=retry and attempt == 0, manual=manual if attempt == 0 else [],
                            exceptions=exceptions if attempt == 0 else [], reversals=reversals)
        except CandidateAdvanced:
            if attempt == 2:
                raise
