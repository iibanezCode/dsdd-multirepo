from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from dsdd import git, proposals, queries, tasks, version
from dsdd.errors import Blocked
from dsdd.storage import yaml_bytes
from dsdd.workspace import Repo

SHA = "a" * 40


def proposal(name, pairs):
    definitions = {(task, repo): {"id": task, "repo": repo, "priority": 0} for task, repo in pairs}
    return SimpleNamespace(id=name, data={"decisions": []}, tasks=definitions)


def run_status(proposal_list, findings, resolve_repo=None):
    repos = {}
    product = SimpleNamespace(
        name="fixture", root=Path("/nonexistent"), actor="Owner", harness=None,
        docs=SimpleNamespace(head=lambda: SHA),
        resolve_repo=resolve_repo or (lambda name: repos.setdefault(name, SimpleNamespace(name=name))))
    sprints = lambda product, p: [{"tasks": [{"task": task, "repo": repo, "state": "pending", "commit": SHA}
                                              for task, repo in p.tasks], "ready_to_test": False,
                                    "commits": {}}]
    store = SimpleNamespace(operations=lambda root: [])
    with patch.object(proposals, "delivered", return_value={}), \
            patch.object(proposals, "all_frozen", return_value=proposal_list), \
            patch.object(proposals, "findings", side_effect=findings) as read, \
            patch.object(queries, "read_mapping", return_value={"spec_modules": {}}), \
            patch.object(queries, "sprint_progress", side_effect=sprints), \
            patch.object(version, "current", return_value={"version": "0", "local_changes": False}):
        return queries.status(product, store, None, None, None), read


class StatusFindingsTests(TestCase):
    def test_status_reads_findings_once_per_proposal(self):
        first = proposal("p1", [("T01", "server"), ("T02", "server"), ("T01", "client")])
        second = proposal("p2", [("T01", "server"), ("T02", "client")])
        finding = {"id": "F1", "summary": "unsafe", "blocks": True, "affected": [["T01", "server"]]}
        result, read = run_status([first, second], lambda product, p: {"F1": finding} if p.id == "p1" else {})
        self.assertEqual([call.args[1].id for call in read.call_args_list], ["p1", "p2"])
        rows = {(row["proposal"], row["task"], row["repo"]): row for row in result["tasks"]}
        self.assertEqual(rows["p1", "T01", "server"]["blockers"],
                         [{"message": "F1: unsafe", "actor": "Owner"}])
        self.assertEqual(rows["p1", "T02", "server"]["blockers"], [])
        self.assertEqual([entry["id"] for entry in result["findings"]], ["F1"])

    def test_proposals_without_open_tasks_still_read_findings_once(self):
        done = proposal("p1", [("T01", "server")])
        with patch.object(queries.tasks, "blockers") as blockers:
            result, read = run_status([done], lambda product, p: {})
        self.assertEqual(read.call_count, 1)
        self.assertEqual(blockers.call_args.kwargs.get("findings", blockers.call_args.args[-1]), {})

    def test_blockers_order_matches_with_and_without_precomputed_findings(self):
        records = {f"F{n}": {"id": f"F{n}", "summary": f"s{n}", "blocks": True,
                             "affected": [["T01", "server"]]} for n in (3, 1, 2)}
        records["F9"] = {"id": "F9", "summary": "other task", "blocks": True, "affected": [["T02", "server"]]}
        records["F8"] = {"id": "F8", "summary": "advisory", "blocks": False, "affected": [["T01", "server"]]}
        p = SimpleNamespace(id="p", data={"decisions": [{"finding": "F1", "decision": "resolved"}]})
        repo = SimpleNamespace(name="server")
        with patch.object(proposals, "findings", return_value=records) as read:
            fresh = tasks.blockers(None, p, {"id": "T01"}, repo)
        self.assertEqual(fresh, ["F3: s3", "F2: s2"])
        with patch.object(proposals, "findings", side_effect=AssertionError("must not read")):
            self.assertEqual(tasks.blockers(None, p, {"id": "T01"}, repo, records), fresh)
            self.assertEqual(tasks.blockers(None, p, {"id": "T01"}, repo, {}), [])
        read.assert_called_once()

    def test_ambiguous_finding_across_repositories_still_blocks_status(self):
        with TemporaryDirectory() as temp:
            repos = {}
            for name, summary in (("server", "one"), ("client", "two")):
                path = Path(temp) / name
                path.mkdir()
                git.run(path, "init", "-b", "main")
                git.run(path, "config", "user.name", "Fixture")
                git.run(path, "config", "user.email", "fixture@example.test")
                git.run(path, "commit", "--allow-empty", "-m", "base")
                target = path / f"docs/plans/p/{'T01' if name == 'server' else 'T02'}/findings.yaml"
                target.parent.mkdir(parents=True)
                target.write_bytes(yaml_bytes({"findings": [{"id": "F1", "summary": summary, "blocks": True,
                                                             "affected": [["T01", "server"]]}]}))
                git.commit(path, [str(target.relative_to(path))], "record finding")
                repos[name] = Repo(name, path, "refs/heads/main", "python", ("API",))
            p = proposal("p", [("T01", "server"), ("T02", "client")])
            with patch.object(proposals, "delivered", return_value={}), \
                    patch.object(proposals, "all_frozen", return_value=[p]), \
                    patch.object(queries, "read_mapping", return_value={"spec_modules": {}}), \
                    patch.object(queries, "sprint_progress", return_value=[{"tasks": [
                        {"task": "T01", "repo": "server", "state": "pending", "commit": SHA},
                        {"task": "T02", "repo": "client", "state": "pending", "commit": SHA}],
                        "ready_to_test": False, "commits": {}}]):
                product = SimpleNamespace(name="f", root=Path(temp), actor="Owner", harness=None,
                                          docs=SimpleNamespace(head=lambda: SHA), resolve_repo=repos.__getitem__)
                with self.assertRaisesRegex(Blocked, "Ambiguous historical finding F1"):
                    queries.status(product, SimpleNamespace(operations=lambda root: []), None, None, None)
