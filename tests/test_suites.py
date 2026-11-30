from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest

from dsdd import git
from dsdd.errors import Invalid
from dsdd.storage import Store
from dsdd.testing.suites import Suite, execute, from_bytes, history, signature
from dsdd.workspace import Product, Repo


class SuiteEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.repo = self.home / "repo"
        self.repo.mkdir()
        git.run(self.repo, "init", "-b", "main")
        git.run(self.repo, "config", "user.name", "Fixture")
        git.run(self.repo, "config", "user.email", "fixture@example.test")
        self.flag = self.home / "mode"
        self.flag.write_text("broken")
        (self.repo / "verify.py").write_text("""
from pathlib import Path
import sys

mode = Path(sys.argv[1]).read_text()
Path("first.xml").write_text('<testsuite><testcase name="first"/></testsuite>')
Path("second.xml").write_text(
    '<testsuite>' if mode == "broken" else '<testsuite><testcase name="second"/></testsuite>'
)
""")
        sha = git.commit(self.repo, ["verify.py"], "test: create controlled reports")
        repo = Repo("executor", self.repo, "refs/heads/main", "python", ("API",))
        self.product = Product(self.repo, "fixture", repo, {repo.name: repo}, "Fixture", {})
        self.candidates = {repo.name: sha}
        self.store = Store(self.home / "state")
        self.suite = Suite(repo.name, "default", (sys.executable, "verify.py", str(self.flag)),
                           (0,), ("first.xml", "second.xml"), (), (), (), True)

    def test_suite_rejects_fields_outside_its_schema(self):
        config = b"""schema: 1
suites:
  default:
    command: [python, verify.py]
    junit: [first.xml]
    unsupported: true
"""
        with self.assertRaisesRegex(Invalid, "unsupported suite fields"):
            from_bytes(config, "executor")

    def test_partial_report_cannot_prove_a_suite_and_retry_preserves_attempts(self):
        first = execute(self.store, self.product, "release", self.suite, self.candidates, {})
        self.assertFalse(first["complete"])
        self.assertEqual(first["report_errors"][0]["state"], "invalid")
        self.assertEqual(len(first["reports"]), 2)
        self.flag.write_text("complete")
        cached = execute(self.store, self.product, "release", self.suite, self.candidates, {})
        self.assertEqual(first["id"], cached["id"])
        second = execute(self.store, self.product, "release", self.suite, self.candidates, {}, retry=True)
        self.assertTrue(second["complete"])
        self.assertNotEqual(first["id"], second["id"])
        self.assertFalse((self.repo / "first.xml").exists())
        key, _ = signature(self.suite, self.candidates, {})
        self.assertEqual([attempt["id"] for attempt in history(self.store, "release", key)],
                         [first["id"], second["id"]])
        (self.store.path / second["artifact_dir"] / "junit-1.xml").write_text("<testsuite/>")
        self.assertFalse(history(self.store, "release", key)[-1]["complete"])
