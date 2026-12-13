from pathlib import Path
from dataclasses import replace
from tempfile import TemporaryDirectory
import os
import sys
import time
import unittest
from unittest import mock

from dsdd import git
from dsdd.deliver import _records
from dsdd.errors import Invalid
from dsdd.storage import Store
from dsdd.suite_runner.suites import DEFAULT_SUITE_TIMEOUT, Suite, execute, from_mapping, history, signature, suite_timeout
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


    def _hanging(self):
        pids = self.home / "pids"
        code = ("import subprocess, sys, time, os\n"
                "child = subprocess.Popen(['sleep', '300'])\n"
                f"open({str(pids)!r}, 'w').write(f'{{os.getpid()}} {{child.pid}}')\n"
                "time.sleep(300)\n")
        return replace(self.suite, command=(sys.executable, "-c", code)), pids

    @staticmethod
    def _alive(pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True

    def test_timeout_kills_the_group_and_records_an_incomplete_finished_attempt(self):
        suite, pids = self._hanging()
        started = time.monotonic()
        with mock.patch.dict(os.environ, {"DSDD_SUITE_TIMEOUT": "1.5"}):
            record = execute(self.store, self.product, "release", suite, self.candidates, {})
        self.assertLess(time.monotonic() - started, 30)
        self.assertEqual((record["state"], record["complete"], record["timed_out"]), ("finished", False, True))
        self.assertEqual(record["timeout_s"], 1.5)
        self.assertIn("timed out after 1.5 s", record["diagnostic"])
        self.assertLess(record["exit_code"], 0)
        parent, grandchild = map(int, pids.read_text().split())
        deadline = time.monotonic() + 5
        while (self._alive(parent) or self._alive(grandchild)) and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertFalse(self._alive(parent))
        self.assertFalse(self._alive(grandchild))
        log = (self.store.path / record["artifact_dir"] / "suite.log").read_text()
        self.assertIn("timed out after 1.5 s", log)
        stored = history(self.store, "release", next(iter((self.store.path / "attempts/release").iterdir())).name)
        self.assertEqual(stored[-1]["diagnostic"], record["diagnostic"])
        # the attempt is retryable and the worktree and locks are gone
        self.assertEqual(list((self.store.path / "worktrees").glob("*")) if (self.store.path / "worktrees").exists() else [], [])
        with mock.patch.dict(os.environ, {"DSDD_SUITE_TIMEOUT": "1.5"}):
            again = execute(self.store, self.product, "release", suite, self.candidates, {}, retry=True)
        self.assertNotEqual(again["id"], record["id"])
        self.assertEqual(again["retry_of"], record["id"])
        self.assertNotIn("warnings", again)

    def test_timeout_does_not_change_definition_or_signature(self):
        before = signature(self.suite, self.candidates, {})
        with mock.patch.dict(os.environ, {"DSDD_SUITE_TIMEOUT": "7"}):
            self.assertEqual(signature(self.suite, self.candidates, {}), before)
        self.assertNotIn("timeout", before[1]["definition"])

    def test_timeout_configuration(self):
        self.assertEqual(suite_timeout({}), DEFAULT_SUITE_TIMEOUT)
        self.assertEqual(suite_timeout({"DSDD_SUITE_TIMEOUT": "90"}), 90)
        self.assertIsNone(suite_timeout({"DSDD_SUITE_TIMEOUT": "0"}))
        for bad in ("abc", "-1", "nan", "inf"):
            with self.assertRaises(Invalid):
                suite_timeout({"DSDD_SUITE_TIMEOUT": bad})

    def test_a_fast_suite_is_unaffected_by_the_timeout(self):
        self.flag.write_text("complete")
        with mock.patch.dict(os.environ, {"DSDD_SUITE_TIMEOUT": "60"}):
            record = execute(self.store, self.product, "release", self.suite, self.candidates, {})
        self.assertTrue(record["complete"])
        self.assertNotIn("timed_out", record)
        self.assertNotIn("retry_of", record)

    def test_retry_over_a_complete_attempt_warns_without_blocking(self):
        self.flag.write_text("complete")
        first = execute(self.store, self.product, "release", self.suite, self.candidates, {})
        second = execute(self.store, self.product, "release", self.suite, self.candidates, {}, retry=True)
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(second["retry_of"], first["id"])
        self.assertIn("already complete", second["warnings"][0])
        log = (self.store.path / second["artifact_dir"] / "suite.log").read_text()
        self.assertIn("warning: Retry of attempt " + first["id"], log)
        self.assertTrue(second["complete"])

    def test_retry_over_an_incomplete_attempt_links_without_warning(self):
        first = execute(self.store, self.product, "release", self.suite, self.candidates, {})
        self.assertFalse(first["complete"])
        second = execute(self.store, self.product, "release", self.suite, self.candidates, {}, retry=True)
        self.assertEqual(second["retry_of"], first["id"])
        self.assertNotIn("warnings", second)
