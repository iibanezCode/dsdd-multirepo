from types import SimpleNamespace
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from dsdd.errors import Invalid
from dsdd.proposals import _validate_tasks, review_impact
from dsdd.points import Link, Point
from dsdd.tasks import (_agreement, _apply_agent_files, _check_cancelled_dependencies, _dependency_changes_approved,
                        _partial_points, _paths, agreement_usable)


class TaskModelTests(unittest.TestCase):
    def setUp(self):
        self.product = SimpleNamespace(docs=SimpleNamespace(name="docs"), resolve_repo=lambda repo: repo)

    def task(self, repo, task="T01", **extra):
        return {"id": task, "repo": repo, "title": "Work", "cases": ["CORE-001"], **extra}

    def test_identity_dependencies_and_shared_case(self):
        tasks = [self.task("server"), self.task("web"), self.task("server", "T02", depends_on=["T01"])]
        self.assertEqual(len(_validate_tasks(self.product, {"tasks": tasks}, {})), 3)
        with self.assertRaisesRegex(Invalid, "Duplicate task"):
            _validate_tasks(self.product, {"tasks": tasks + [self.task("server")]}, {})
        with self.assertRaisesRegex(Invalid, "invalid local dependency"):
            _validate_tasks(self.product, {"tasks": [self.task("web", "T02", depends_on=["T01"])]}, {})
        with self.assertRaisesRegex(Invalid, "cycle"):
            _validate_tasks(self.product, {"tasks": [self.task("server", depends_on=["T02"]),
                                                     self.task("server", "T02", depends_on=["T01"])]}, {})

    def test_review_impact_requires_declared_dependent_tasks(self):
        original_tasks = _validate_tasks(self.product, {"tasks": [
            self.task("server"), self.task("server", "T02", depends_on=["T01"])]}, {})
        original = SimpleNamespace(tasks=original_tasks, deltas={}, points={}, contracts={}, data={})
        changed = [self.task("server", cases=["CORE-002"]),
                   self.task("server", "T02", depends_on=["T01"])]
        tasks = _validate_tasks(self.product, {"tasks": changed}, {})
        with self.assertRaisesRegex(Invalid, "T02/server"):
            review_impact(original, {"tasks": changed, "points": [],
                                     "review": {"affected": [{"task": "T01", "repo": "server",
                                                              "reason": "scope changed"}]}},
                          {}, tasks, reason="change T01", actor="Owner")
        impact = review_impact(original, {"tasks": changed, "points": [], "review": {"affected": []}},
                               {}, tasks, reason="change T01", actor="Owner")
        self.assertTrue(impact["proposal_changed"])
        affected = {(entry["task"], entry["repo"]): entry for entry in impact["affected"]}
        self.assertEqual(affected["T01", "server"]["source"], "derived")
        self.assertIn("depends on affected task T01", affected["T02", "server"]["reason"])

    def test_plan_declares_persisted_data_handling(self):
        base = {"id": "data", "goal": "Change data", "paths": ["migrations/001_init.py"], "tests": ["test"]}
        with self.assertRaisesRegex(Invalid, "declare changes_data"):
            _paths({"phases": [base]})
        base["changes_data"] = True
        with self.assertRaisesRegex(Invalid, "previous states"):
            _paths({"phases": [base]})
        base.update(previous_states=["version one"], transformation="add column", tests=["migration test"])
        self.assertEqual(_paths({"phases": [base]}), ["migrations/001_init.py"])
        ordinary = {"id": "code", "goal": "Change code", "paths": ["service.py"], "changes_data": False}
        self.assertEqual(_paths({"phases": [ordinary]}), ["service.py"])

    def test_cancelled_dependency_can_be_recorded_but_remains_blocked(self):
        from unittest.mock import patch
        from dsdd.tasks import blockers
        tasks = [self.task("server", state="cancelled"), self.task("server", "T02", depends_on=["T01"])]
        validated = _validate_tasks(self.product, {"tasks": tasks}, {})
        proposal = SimpleNamespace(tasks=validated, data={})
        with patch("dsdd.tasks.task_status", return_value=("cancelled", None)), \
             patch("dsdd.proposals.findings", return_value={}):
            self.assertTrue(blockers(self.product, proposal, validated["T02", "server"], SimpleNamespace(name="server")))

    def test_removed_cancelled_dependency_still_blocks_its_incorporated_history(self):
        from unittest.mock import patch
        from dsdd.errors import Blocked
        proposal = SimpleNamespace(id="sample", tasks={("T01", "server"): self.task("server", state="cancelled")})
        repo = SimpleNamespace(name="server", path=Path("/fixture"))
        plan = {"dependencies": {"T01": {"commit": "old"}}}
        with patch("dsdd.git.refs", return_value={}), patch("dsdd.git.ancestor", return_value=True):
            with self.assertRaisesRegex(Blocked, "cancelled dependency T01 remains"):
                _check_cancelled_dependencies(proposal, repo, "T02", plan, "candidate")
        with patch("dsdd.git.refs", return_value={}), patch("dsdd.git.ancestor", return_value=False):
            _check_cancelled_dependencies(proposal, repo, "T02", plan, "valid-base")
        with patch("dsdd.git.refs", return_value={"archived": "old"}), patch("dsdd.git.ancestor", return_value=True):
            with self.assertRaisesRegex(Blocked, "cancelled dependency T01 remains"):
                _check_cancelled_dependencies(proposal, repo, "T02", {"dependencies": {}}, "candidate")

    def test_cancelled_dependency_can_be_removed_on_a_separate_base_without_losing_work(self):
        from dsdd import git
        from dsdd.errors import Blocked
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / "repo"
            repo.mkdir()
            git.run(repo, "init", "-b", "main")
            git.run(repo, "config", "user.name", "Fixture")
            git.run(repo, "config", "user.email", "fixture@example.test")
            git.run(repo, "commit", "--allow-empty", "-m", "base")
            base = git.resolve(repo, "HEAD")
            (repo / "dependency.py").write_text("dependency = True\n")
            dependency = git.commit(repo, ["dependency.py"], "dependency")
            git.run(repo, "update-ref", f"refs/dsdd/provenance/sample/T01/server/{dependency}", dependency)
            (repo / "progress.py").write_text("preserved = True\n")
            work = git.commit(repo, ["progress.py"], "dependent work")
            proposal = SimpleNamespace(id="sample", tasks={("T01", "server"): self.task("server", state="cancelled")})
            repository = SimpleNamespace(name="server", path=repo)
            with self.assertRaisesRegex(Blocked, "cancelled dependency"):
                _check_cancelled_dependencies(proposal, repository, "T02", {}, work)
            with git.isolated(repo, base, root / "worktrees") as clean:
                git.run(clean, "cherry-pick", work)
                valid = git.resolve(clean, "HEAD")
                _check_cancelled_dependencies(proposal, repository, "T02", {}, valid)
                self.assertEqual((clean / "progress.py").read_text(), "preserved = True\n")
                self.assertFalse((clean / "dependency.py").exists())
            self.assertEqual(git.resolve(repo, "HEAD"), work)
            self.assertEqual((repo / "progress.py").read_text(), "preserved = True\n")

    def test_agent_response_does_not_overwrite_pending_local_work(self):
        from dsdd import git
        from dsdd.errors import Blocked
        with TemporaryDirectory() as temp:
            repo = Path(temp)
            git.run(repo, "init", "-b", "main")
            git.run(repo, "config", "user.name", "Fixture")
            git.run(repo, "config", "user.email", "fixture@example.test")
            (repo / "tracked.py").write_text("original\n")
            (repo / ".gitignore").write_text("ignored.py\n")
            git.commit(repo, ["tracked.py", ".gitignore"], "base")
            (repo / "tracked.py").write_text("user work\n")
            changes = [{"path": "new.py", "content": "new\n"},
                       {"path": "tracked.py", "content": "agent work\n"}]
            with self.assertRaisesRegex(Blocked, "Preserve local changes"):
                _apply_agent_files(repo, changes, ["new.py", "tracked.py"])
            self.assertFalse((repo / "new.py").exists())
            self.assertEqual((repo / "tracked.py").read_text(), "user work\n")
            (repo / "ignored.py").write_text("private local work\n")
            with self.assertRaisesRegex(Blocked, "Preserve local changes"):
                _apply_agent_files(repo, [{"path": "ignored.py", "content": "agent work\n"}], ["ignored.py"])
            self.assertEqual((repo / "ignored.py").read_text(), "private local work\n")
            (repo / "tracked.py").unlink()
            with self.assertRaisesRegex(Blocked, "Preserve local deletion"):
                _apply_agent_files(repo, [{"path": "tracked.py", "content": "agent work\n"}], ["tracked.py"])

    def test_automated_part_requires_own_explicit_link(self):
        definition = self.task("server")
        part = {"case": "CORE-001", "description": "Check contribution", "mode": "automated"}
        with self.assertRaisesRegex(Invalid, "needs a partial test link"):
            _partial_points({"verification_parts": [part]}, definition, "server", "API")
        part["tests"] = [{"repo": "server", "suite": "default", "classname": "C", "name": "test_part"}]
        self.assertEqual(_partial_points({"verification_parts": [part]}, definition, "server", "API")[0].links[0].name,
                         "test_part")

    def test_task_part_rejects_manual_even_when_product_case_is_manual(self):
        definition = self.task("server")
        part = {"case": "CORE-001", "description": "Contribution", "mode": "manual"}
        with self.assertRaisesRegex(Invalid, "manual validation belongs to delivery"):
            _partial_points({"verification_parts": [part]}, definition, "server", "API")
        part.update(mode="automated", tests=[{"repo": "server", "suite": "default",
                                               "classname": "C", "name": "test_part"}])
        self.assertEqual(len(_partial_points({"verification_parts": [part]}, definition, "server", "API")), 1)

    def test_task_without_cases_requires_linked_phase_tests(self):
        definition = {"id": "T01", "repo": "server", "cases": []}
        phase = {"id": "work", "goal": "Change", "paths": ["code.py"]}
        with self.assertRaisesRegex(Invalid, "explicit automated test link"):
            _partial_points({"verification_parts": [], "phases": [phase]}, definition, "server", "API")
        phase["test_links"] = [{"repo": "server", "suite": "default", "classname": "C", "name": "test_code"}]
        points = _partial_points({"verification_parts": [], "phases": [phase]}, definition, "server", "API")
        self.assertEqual(points[0].key, "TASK/phase-work")

    def test_data_phase_requires_executable_test_link(self):
        definition = self.task("server")
        plan = {"phases": [{"id": "data", "paths": ["migration.sql"], "changes_data": True,
                            "previous_states": ["old"], "transformation": "migrate", "tests": ["old data"]}],
                "verification_parts": [{"case": "CORE-001", "mode": "automated",
                    "tests": [{"repo": "server", "suite": "default", "classname": "C", "name": "test_code"}]}]}
        with self.assertRaisesRegex(Invalid, "persisted-data phase.*automated test link"):
            _partial_points(plan, definition, "server", "API")
        plan["phases"][0]["test_links"] = [{"repo": "server", "suite": "default",
                                            "classname": "Migrations", "name": "test_old_data"}]
        self.assertEqual(len(_partial_points(plan, definition, "server", "API")), 2)

    def test_compact_yaml_does_not_require_duplicated_prose(self):
        definition = self.task("server")
        plan = {"phases": [{"id": "work", "paths": ["code.py"]}],
                "verification_parts": [{"case": "CORE-001", "mode": "automated",
                    "tests": [{"repo": "server", "suite": "default", "classname": "C", "name": "test_code"}]}]}
        self.assertEqual(_paths(plan), ["code.py"])
        self.assertEqual(len(_partial_points(plan, definition, "server", "API")), 1)

    def test_changed_contract_keeps_historical_task_only_with_addressing_task(self):
        original = self.task("server")
        followup = self.task("server", "T03")
        point = Point("CORE-001", "shared", "automated", "API", "Check", "Ready",
                      ("server",), (Link("server", "default", "C", "test"),), "health")
        old = SimpleNamespace(points={point.key: point}, changes={}, contracts={"health": {"sha256": "old"}})
        plan = {"agreement": _agreement(old, original), "task_definition": dict(original)}
        current = SimpleNamespace(points={point.key: point}, changes={}, contracts={"health": {"sha256": "new"}},
                                  tasks={("T01", "server"): original, ("T03", "server"): followup})
        self.assertFalse(agreement_usable(current, original, plan, "server"))
        followup["addresses"] = ["T01"]
        self.assertTrue(agreement_usable(current, original, plan, "server"))
        self.assertFalse(agreement_usable(current, original, plan, "server", lambda *_: False))
        self.assertTrue(agreement_usable(current, original, plan, "server", lambda *_: True))
        followup["cases"] = ["CORE-002"]
        self.assertFalse(agreement_usable(current, original, plan, "server", lambda *_: True))

    def test_dependency_files_are_measured_from_where_the_tested_commit_branched(self):
        from dsdd import git
        from dsdd.tasks import _dependency_changes_approved
        with TemporaryDirectory() as temp:
            path = Path(temp) / "repo"
            path.mkdir()
            git.run(path, "init", "-b", "main")
            git.run(path, "config", "user.name", "Fixture")
            git.run(path, "config", "user.email", "fixture@example.test")
            (path / "service.py").write_text("one\n")
            (path / "contracts.lock").write_text("a\n")
            branch_point = git.commit(path, ["service.py", "contracts.lock"], "where the task branched")
            git.run(path, "checkout", "-b", "task")
            (path / "service.py").write_text("two\n")
            tested = git.commit(path, ["service.py"], "dependency tested")
            git.run(path, "checkout", "main")
            (path / "contracts.lock").write_text("b\n")
            moved = git.commit(path, ["contracts.lock"], "manual change while the task ran")
            # The recorded base is a later commit of the branch than the one the task was built on.
            self.assertFalse(git.ancestor(path, moved, tested))
            self.assertEqual(git.changed(path, moved, tested), {"service.py", "contracts.lock"})
            self.assertEqual(git.dependency_changed(path, moved, tested), {"service.py"})
            # An ancestor base keeps the plain diff.
            self.assertEqual(git.dependency_changed(path, branch_point, tested),
                             git.changed(path, branch_point, tested))
            # Unrelated or unknown bases fall back to the plain diff instead of failing.
            self.assertEqual(git.dependency_changed(path, tested, tested), set())
            git.run(path, "merge", "-q", "--no-edit", "task")
            merged = git.resolve(path, "HEAD")
            repo = SimpleNamespace(name="server", path=path)
            # Measured from the recorded base the task is charged with the manual lock change (the old bug)...
            self.assertFalse(_dependency_changes_approved(repo, tested, merged, git.changed(path, moved, tested)))
            # ...measured from where it branched, only its own files count and the integration passes.
            paths = git.dependency_changed(path, moved, tested)
            self.assertTrue(_dependency_changes_approved(repo, tested, merged, paths))
            # The control still blocks an unapproved edit of a file the dependency did change.
            (path / "service.py").write_text("rogue\n")
            rogue = git.commit(path, ["service.py"], "unapproved change")
            self.assertFalse(_dependency_changes_approved(repo, tested, rogue, paths))

    def test_later_approved_task_may_change_a_dependency_file(self):
        from dsdd import git
        from dsdd.tasks import _dependency_changes_approved
        with TemporaryDirectory() as temp:
            path = Path(temp) / "repo"
            path.mkdir()
            git.run(path, "init", "-b", "main")
            git.run(path, "config", "user.name", "Fixture")
            git.run(path, "config", "user.email", "fixture@example.test")
            (path / "service.py").write_text("one\n")
            base = git.commit(path, ["service.py"], "dependency base")
            (path / "extra.py").write_text("extra = True\n")
            tested = git.commit(path, ["extra.py"], "dependency tested")
            git.run(path, "checkout", "-b", "approved")
            (path / "service.py").write_text("two\n")
            source = git.commit(path, ["service.py"], "approved task")
            git.run(path, "checkout", "main")
            git.run(path, "merge", "--ff-only", "approved")
            destination = git.resolve(path, "HEAD")
            record = {"branch": "refs/heads/main", "source": source, "destination": tested,
                      "candidate": destination, "actor": "Owner", "approval": "token"}
            marker = git.text(git.run(path, "commit-tree", f"{destination}^{{tree}}", "-p", destination,
                                      "-m", json.dumps(record, sort_keys=True))).strip()
            git.run(path, "update-ref", f"refs/dsdd/integrations/sample/T02/server/token", marker)
            repo = SimpleNamespace(name="server", path=path)
            self.assertTrue(_dependency_changes_approved(repo, tested, destination, {"service.py", "extra.py"}))
            (path / "service.py").write_text("unapproved\n")
            rogue = git.commit(path, ["service.py"], "unapproved change")
            self.assertFalse(_dependency_changes_approved(repo, tested, rogue, {"service.py"}))
            self.assertEqual(git.resolve(path, "HEAD"), rogue)
            self.assertEqual(git.resolve(path, "HEAD~1"), destination)
            self.assertEqual(base, git.resolve(path, f"{tested}^"))
