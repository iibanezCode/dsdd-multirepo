from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dsdd import contracts, git
from dsdd.errors import Blocked
from dsdd.points import Link, Point, evaluate, from_mapping, point_signature, suite_point_signature
from dsdd.storage import digest
from dsdd.workspace import Product, Repo


class VerificationTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        repos = {}
        for name in ("docs", "server", "client"):
            path = self.home / name
            path.mkdir()
            git.run(path, "init", "-b", "main")
            git.run(path, "config", "user.name", "Fixture")
            git.run(path, "config", "user.email", "fixture@example.test")
            git.run(path, "commit", "--allow-empty", "-m", "chore: base")
            repos[name] = Repo(name, path, "refs/heads/main", "python", ("API",))
        self.product = Product(repos["docs"].path, "fixture", repos["docs"], repos, "Fixture")

    def test_contract_copy_tracks_revision_and_hash(self):
        docs = self.product.root
        file = docs / "contracts" / "health.json"
        file.parent.mkdir()
        file.write_text('{"status":"ready"}')
        source = git.commit(docs, ["contracts/health.json"], "docs: freeze contract")
        original = {"path": "health.json", "sha256": digest(file.read_bytes()), "revision": source}
        for name in ("server", "client"):
            path = self.product.repos[name].path
            names = contracts.synchronize(self.product, path, {"health": original})
            git.commit(path, names, "docs: synchronize frozen contract")
        file.write_text('{"status":"new"}')
        git.commit(docs, ["contracts/health.json"], "docs: update later contract")
        contracts.verify(self.product, original, self.product.heads(), ("server", "client"))
        client = self.product.repos["client"].path
        (client / "contracts" / "health.json").write_text('{"status":"tampered"}')
        git.commit(client, ["contracts/health.json"], "docs: corrupt copy for fixture")
        with self.assertRaisesRegex(Blocked, "copy or lock differs"):
            contracts.verify(self.product, original, self.product.heads(), ("server", "client"))

    def test_point_requires_each_participant_and_keeps_failures_visible(self):
        links = (Link("server", "default", "Server", "test_contract"),
                 Link("client", "default", "Client", "test_contract"))
        point = Point("CORE-001", "contract", "automated", "API", "Use the interaction",
                      "The agreed result appears", ("server", "client"), links, "health")
        attempts = {}
        for link in links:
            self.assertEqual(evaluate(point, attempts, {}), "pending")
            attempts[link.repo, link.suite] = {"complete": True, "tests": [
                {"classname": link.classname, "name": link.name, "status": "passed"},
            ]}
        self.assertEqual(evaluate(point, attempts, {}), "passed")
        attempts[("client", "default")]["tests"][0]["status"] = "skipped"
        self.assertEqual(evaluate(point, attempts, {}), "pending")
        attempts[("server", "default")]["tests"][0]["status"] = "failed"
        self.assertEqual(evaluate(point, attempts, {}), "failed")

    def test_shared_contract_needs_independent_links_without_interaction_field(self):
        value = {"case": "CORE-001", "id": "contract", "mode": "automated", "platform": "API",
                 "steps": "Check", "expected": "Ready", "participants": ["server", "client"],
                 "contract": "health", "tests": [
                     {"repo": repo, "suite": "default", "classname": "Contract", "name": "test_contract"}
                     for repo in ("server", "client")]}
        point = from_mapping([value])["CORE-001/contract"]
        self.assertEqual(len(point.links), 2)
        value["tests"].pop()
        from dsdd.errors import Invalid
        with self.assertRaisesRegex(Invalid, "each participant"):
            from_mapping([value])
        value["tests"].append({"repo": "client", "suite": "default", "name": "test_contract"})
        with self.assertRaisesRegex(Invalid, "declare classname"):
            from_mapping([value])

    def test_participant_suite_does_not_depend_on_other_candidate(self):
        links = (Link("server", "default", "C", "test"), Link("client", "default", "C", "test"))
        point = Point("CORE-001", "shared", "automated", "API", "Check", "Ready",
                      ("server", "client"), links, "health")
        before = {"server": "server-sha", "client": "old-client"}
        after = {"server": "server-sha", "client": "new-client"}
        self.assertEqual(suite_point_signature(point, "server", before, {}),
                         suite_point_signature(point, "server", after, {}))
        self.assertNotEqual(point_signature(point, before, {}), point_signature(point, after, {}))
