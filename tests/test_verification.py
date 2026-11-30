from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dsdd import contracts, git
from dsdd.errors import Blocked
from dsdd.points import Link, Point, evaluate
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
        self.product = Product(repos["docs"].path, "fixture", repos["docs"], repos, "Fixture", {})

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
                      "The agreed result appears", ("server", "client"), links, "health", "ready")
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
