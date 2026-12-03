from pathlib import Path
from dataclasses import replace
from tempfile import TemporaryDirectory
import sys
import unittest

from dsdd import git
from dsdd.deliver import _records
from dsdd.errors import Invalid
from dsdd.storage import Store
from dsdd.suite_runner.suites import Suite, execute, from_mapping, history, signature
from dsdd.workspace import Product, Repo
from types import SimpleNamespace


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
Path("first.xml").write_text('<testsuite><testcase name="first"><skipped/></testcase></testsuite>' if mode == "skipped" else '<testsuite><testcase name="first"/></testsuite>')
Path("second.xml").write_text(
    '<testsuite>' if mode == "broken" else
    '<testsuite><testcase name="first()"/></testsuite>' if mode == "duplicate" else
    '<testsuite><testcase name="second"><skipped/></testcase></testsuite>' if mode == "skipped" else
    '<testsuite><testcase name="second"/></testsuite>'
)
""")
        sha = git.commit(self.repo, ["verify.py"], "test: create controlled reports")
        repo = Repo("executor", self.repo, "refs/heads/main", "python", ("API",))
        self.product = Product(self.repo, "fixture", repo, {repo.name: repo}, "Fixture")
        self.candidates = {repo.name: sha}
        self.store = Store(self.home / "state")
        self.suite = Suite(repo.name, "default", (sys.executable, "verify.py", str(self.flag)),
                           (0,), ("first.xml", "second.xml"), (), (), (), True)

    def test_suite_rejects_fields_outside_its_schema(self):
        config = {"default": {"command": ["python", "verify.py"],
                              "junit": ["first.xml"], "unsupported": True}}
        with self.assertRaisesRegex(Invalid, "unsupported suite fields"):
            from_mapping(config, "executor")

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

    def test_history_rejects_changed_results_or_log_even_with_unchanged_reports(self):
        self.flag.write_text("complete")
        attempt = execute(self.store, self.product, "release", self.suite, self.candidates, {})
        key, _ = signature(self.suite, self.candidates, {})
        index = f"attempts/release/{key}/index.json"
        saved = self.store.read(index)
        changed = self.store.read(index)
        changed[0]["tests"][0]["status"] = "failed"
        self.store.write(index, changed)
        self.assertIn("differ from", history(self.store, "release", key)[0]["diagnostic"])
        self.store.write(index, saved)
        (self.store.path / attempt["artifact_dir"] / "suite.log").write_text("altered")
        self.assertIn("log", history(self.store, "release", key)[0]["diagnostic"])

    def test_duplicates_between_reports_are_retained_and_retryable(self):
        self.flag.write_text("duplicate")
        first = execute(self.store, self.product, "release", self.suite, self.candidates, {})
        self.assertTrue(first["complete"])
        self.assertEqual(first["duplicate_tests"], [["", "first"]])
        self.assertEqual(len(first["reports"]), 2)
        self.flag.write_text("complete")
        second = execute(self.store, self.product, "release", self.suite, self.candidates, {}, retry=True)
        self.assertEqual(second["duplicate_tests"], [])
        self.assertNotEqual(first["id"], second["id"])

    def test_delivery_retry_repeats_a_suite_with_only_skips(self):
        self.flag.write_text("skipped")
        first = execute(self.store, self.product, "release", self.suite, self.candidates, {})
        self.assertTrue(first["complete"])
        self.flag.write_text("complete")
        key = (self.suite.repo, self.suite.name)
        delivery = SimpleNamespace(suites={key: self.suite}, suite_contracts={key: {}},
                                   candidates=self.candidates, points={}, parent="specs-sha")
        second = _records(self.store, "release", delivery, run=self.product, retry=True)[key]
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(second["tests"][0]["status"], "passed")

    def test_suite_fingerprint_changes_with_its_entire_verification_set(self):
        first = {"points": {"CORE-001/a": "one", "CORE-001/b": "two"}}
        reduced = {"points": {"CORE-001/a": "one"}}
        other = replace(self.suite, name="other")
        first_key, _ = signature(self.suite, self.candidates, first)
        reduced_key, _ = signature(self.suite, self.candidates, reduced)
        other_key, _ = signature(other, self.candidates, {})
        changed_definition = replace(self.suite, command=(sys.executable, "other.py"))
        changed_key, _ = signature(changed_definition, self.candidates, first)
        self.assertNotEqual(first_key, reduced_key)
        self.assertNotEqual(first_key, changed_key)
        self.assertEqual(other_key, signature(other, self.candidates, {})[0])
