from types import SimpleNamespace
import unittest

from dsdd.deliver import _issues, _matrix
from dsdd.points import Link, Point
from dsdd.suite_runner.suites import _diagnose_duplicates


class DeliveryEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.links = (Link("server", "default", "Server", "test_contract"),
                      Link("client", "default", "Client", "test_contract"))
        self.point = Point("CORE-001", "contract", "automated", "API", "step", "result",
                           ("server", "client"), self.links)
        self.delivery = SimpleNamespace(
            points={self.point.key: self.point}, reasons={self.point.key: "automated regression"},
            catalog=SimpleNamespace(items={"CORE-D01": SimpleNamespace(kind="defect")}),
            suites={(link.repo, link.suite): None for link in self.links})
        self.attempts = {(link.repo, link.suite): {
            "id": link.repo, "complete": True,
            "tests": [{"classname": link.classname, "name": link.name, "status": "passed"}],
        } for link in self.links}
        self.attempts[("server", "default")]["tests"][0]["status"] = "failed"
        self.exception = {"point": self.point.key, "defect": "CORE-D01", "attempt": "server",
                          "reason": "known", "repo": "server", "suite": "default",
                          "classname": "Server", "name": "test_contract"}

    def matrix(self):
        return _matrix(self.delivery, self.attempts, {"manual": [], "exceptions": [self.exception]})

    def test_exception_does_not_cover_skipped_or_a_different_failure(self):
        client = self.attempts[("client", "default")]["tests"][0]
        for status in ("skipped", "failed"):
            client["status"] = status
            self.assertTrue(self.matrix()[1], status)
        client["status"] = "passed"
        self.assertEqual(self.matrix()[1], [])
        self.attempts[("server", "default")]["id"] = "new-attempt"
        self.assertTrue(self.matrix()[1])
        self.attempts[("server", "default")]["id"] = "server"
        self.exception["name"] = "another_test"
        self.assertTrue(self.matrix()[1])

    def test_issues_show_the_pending_link_when_another_link_fails(self):
        self.attempts[("client", "default")]["tests"][0]["status"] = "skipped"
        rows, blockers = self.matrix()
        self.delivery.id = "release"
        self.delivery.candidates = {"server": "server-sha", "client": "client-sha"}
        for attempt in self.attempts.values():
            attempt["state"] = "finished"
        self.exception["actor"] = "Owner"
        text = _issues(self.delivery, rows, blockers, self.attempts)
        self.assertIn("client/default · Client/test_contract: pending", text)

    def test_empty_and_skipped_regression_suite_blocks(self):
        self.delivery.points = {}
        self.delivery.suites = {("server", "default"): None}
        for tests in ([], [{"classname": "C", "name": "test", "status": "skipped"}]):
            self.attempts[("server", "default")]["tests"] = tests
            self.assertIn("server/default: no tests executed", self.matrix()[1])

    def test_duplicate_identity_blocks_even_with_an_exception(self):
        attempt = self.attempts[("server", "default")]
        attempt["tests"].append({"classname": "Server", "name": "test_contract()", "status": "passed"})
        _diagnose_duplicates(attempt)
        self.assertTrue(any("duplicate JUnit identity" in issue for issue in self.matrix()[1]))

    def test_exception_covers_only_one_failure_in_the_same_attempt(self):
        extra = Link("server", "default", "Server", "test_other")
        self.point = Point("CORE-001", "contract", "automated", "API", "step", "result",
                           ("server", "client"), (*self.links, extra))
        self.delivery.points = {self.point.key: self.point}
        tests = self.attempts[("server", "default")]["tests"]
        tests.append({"classname": "Server", "name": "test_other", "status": "failed"})
        self.assertTrue(self.matrix()[1])
        tests[-1]["status"] = "passed"
        self.assertEqual(self.matrix()[1], [])

    def test_equal_identity_in_different_suites_is_not_duplicate(self):
        for attempt in self.attempts.values():
            attempt["tests"] = [{"classname": "Shared", "name": "test_same", "status": "passed"}]
            _diagnose_duplicates(attempt)
            self.assertEqual(attempt["duplicate_tests"], [])

    def test_proposal_failure_can_be_accepted_without_defect_reference(self):
        self.delivery.reasons[self.point.key] = 'approved proposal'
        self.exception.pop('defect')
        rows, blockers = self.matrix()
        self.assertEqual(blockers, [])
        self.assertEqual(rows[0]['status'], 'failed')
        self.assertTrue(rows[0]['links'][0]['accepted_with_exception'])
        self.attempts[('server', 'default')]['id'] = 'another-attempt'
        self.assertTrue(self.matrix()[1])

    def test_manual_omission_and_block_require_reason_and_are_not_passed(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from dsdd.deliver import _manual
        from dsdd.errors import Invalid
        from dsdd.storage import Store
        manual = Point('CORE-002', 'review', 'manual', 'API', 'Check', 'Ready', ('server',), ())
        self.delivery.points = {manual.key: manual}
        self.delivery.reasons = {manual.key: 'approved proposal'}
        self.delivery.suites = {}
        self.delivery.candidates = {'server': 'candidate'}
        self.delivery.contracts = {}
        product = SimpleNamespace(actor='Owner')
        with TemporaryDirectory() as temp:
            store = Store(Path(temp))
            with self.assertRaisesRegex(Invalid, 'reason'):
                _manual(store, 'release', self.delivery, product,
                        [{'point': manual.key, 'result': 'omitted'}], [])
            record = _manual(store, 'release', self.delivery, product,
                             [{'point': manual.key, 'result': 'blocked', 'reason': 'waiting'}], [])
            rows, blockers = _matrix(self.delivery, {}, record)
            self.assertEqual(rows[0]['status'], 'blocked')
            self.assertTrue(blockers)
            record = _manual(store, 'release', self.delivery, product,
                             [{'point': manual.key, 'result': 'omitted', 'reason': 'approved omission'}], [])
            rows, blockers = _matrix(self.delivery, {}, record)
            self.assertEqual(rows[0]['status'], 'omitted')
            self.assertEqual(rows[0]['manual']['actor'], 'Owner')
            self.assertNotIn('instance', rows[0]['manual'])
            self.assertFalse(blockers)
            self.assertEqual(len(record['manual']), 2)

    def test_unlinked_failure_acceptance_is_specific_to_test_and_attempt(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from dsdd.deliver import _manual, _unlinked_failures
        from dsdd.storage import Store
        self.delivery.points = {}
        self.delivery.suites = {('server', 'default'): None}
        self.delivery.candidates = {'server': 'candidate'}
        self.delivery.contracts = {}
        attempt = self.attempts[('server', 'default')]
        product = SimpleNamespace(actor='Owner')
        with TemporaryDirectory() as temp:
            store = Store(Path(temp))
            entry = {'repo': 'server', 'suite': 'default', 'classname': 'Server',
                     'name': 'test_contract', 'attempt': 'server', 'reason': 'known failure'}
            record = _manual(store, 'release', self.delivery, product, [], [entry])
            rows = _unlinked_failures(self.delivery, self.attempts, record)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]['status'], 'failed')
            self.assertEqual(rows[0]['exceptions'][0]['actor'], 'Owner')
            self.assertEqual(_matrix(self.delivery, self.attempts, record)[1], [])
            attempt['id'] = 'another-attempt'
            self.assertTrue(_matrix(self.delivery, self.attempts, record)[1])

    def test_case_summary_preserves_details_and_aggregates_omissions(self):
        from dsdd.deliver import _case_summary
        def row(point, status):
            return {'case': 'CORE-001', 'platform': 'API', 'point': point, 'status': status}
        rows = [row('a', 'passed'), row('b', 'omitted')]
        summary = _case_summary(rows)[0]
        self.assertEqual(summary['status'], 'partially_verified_with_omission')
        self.assertEqual(summary['points'], rows)
        rows[0]['status'] = 'omitted'
        self.assertEqual(_case_summary(rows)[0]['status'], 'omitted')
        rows[0]['status'] = 'blocked'
        self.assertEqual(_case_summary(rows)[0]['status'], 'pending')
        rows[0]['status'] = 'failed'
        self.assertEqual(_case_summary(rows)[0]['status'], 'failed')

    def test_candidate_change_makes_manual_result_pending_without_losing_history(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from dsdd.deliver import _manual
        from dsdd.storage import Store
        point = Point('CORE-002', 'review', 'manual', 'API', 'Check', 'Ready', ('server',), ())
        self.delivery.points = {point.key: point}
        self.delivery.reasons = {point.key: 'impact'}
        self.delivery.suites = {}
        self.delivery.candidates = {'server': 'old'}
        self.delivery.contracts = {}
        with TemporaryDirectory() as temp:
            store = Store(Path(temp))
            record = _manual(store, 'release', self.delivery, SimpleNamespace(actor='Owner'),
                             [{'point': point.key, 'result': 'passed'}], [])
            self.assertEqual(_matrix(self.delivery, {}, record)[0][0]['status'], 'passed')
            self.delivery.candidates = {'server': 'new'}
            rows, blockers = _matrix(self.delivery, {}, record)
            self.assertEqual(rows[0]['status'], 'pending')
            self.assertTrue(blockers)
            self.assertEqual(len(record['manual']), 1)
            self.assertEqual(record['manual'][0]['result'], 'passed')
