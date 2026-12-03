from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dsdd.suite_runner.junit import TestResult, read_junit


class ReadJUnitTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory) / "results.xml"

    def read_report(self, xml):
        self.path.write_text(xml, encoding="utf-8")
        return read_junit(self.path)

    def test_missing_report(self):
        self.assertEqual(read_junit(self.path).state, "missing")

    def test_truncated_report_never_yields_partial_results(self):
        report = self.read_report('<testsuite><testcase name="first"/>')
        self.assertEqual(report.state, "invalid")
        self.assertEqual(report.tests, ())
        self.assertTrue(report.diagnostic)

    def test_unrelated_xml_is_invalid(self):
        report = self.read_report("<configuration/>")
        self.assertEqual(report.state, "invalid")
        self.assertIn("configuration", report.diagnostic)

    def test_valid_empty_report(self):
        for xml in ('<testsuite tests="0"/>', '<testsuites><testsuite/></testsuites>'):
            with self.subTest(xml=xml):
                report = self.read_report(xml)
                self.assertEqual(report.state, "empty")
                self.assertEqual(report.tests, ())

    def test_preserves_junit_identity_and_result_order(self):
        report = self.read_report("""<testsuites><testsuite>
            <testcase classname="demo.AuthTest" name="test_AUTH_001_signsIn()"/>
            <testcase classname="demo.AuthTest" name="signsOut[expired]"><failure/></testcase>
            <testcase classname="demo.AuthTest" name="expires[invalid]"><error/></testcase>
            <testcase classname="demo.AuthTest" name="expires[missing]"><skipped/></testcase>
            </testsuite></testsuites>""")
        self.assertEqual(report.state, "results")
        self.assertEqual(
            report.tests,
            (
                TestResult("demo.AuthTest", "test_AUTH_001_signsIn()", "passed"),
                TestResult("demo.AuthTest", "signsOut[expired]", "failed"),
                TestResult("demo.AuthTest", "expires[invalid]", "failed"),
                TestResult("demo.AuthTest", "expires[missing]", "skipped"),
            ),
        )

    def test_reads_namespaced_report_and_failure(self):
        report = self.read_report("""<testsuite xmlns="urn:example:junit">
            <testcase name="checks_status"><failure/></testcase>
            </testsuite>""")
        self.assertEqual(report.tests, (TestResult("", "checks_status", "failed"),))
