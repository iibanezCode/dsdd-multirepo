"""Selective test execution at the end of `implement`: opt-in, mapping, signature, re-verification."""
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import asdict
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main as run_tests, mock
import json
import os
import sys

from dsdd.cli import main as cli_main
from dsdd import git, proposals, tasks, workspace
from dsdd.errors import Blocked, Invalid
from dsdd.points import Link
from dsdd.storage import Store, yaml_bytes, yaml_data
from dsdd.suite_runner import suites
from dsdd.suite_runner.suites import (SELECTED_ENV, Select, SelectiveSuite, Suite, from_mapping,
                                      map_links, plan_selection, resolve_guard, signature)
import test_workflow as workflow_fixture

GOLDEN_DEFINITION = {
    "repo": "executor", "name": "default", "command": ("sh", "-c", "pytest"), "complete": (0,),
    "junit": ("r.xml",), "requires": (), "resources": (), "environment": ("FOO",), "regression": True}
# Computed with the code of main (d537442), before `select` existed.
GOLDEN_SIGNATURE = "740f87d78b4c5de8f4d07e88395e03b2a706d158da568e42f8739367ad386f8f"
SCOPE = {"contracts": {}, "points": {}}


def link(classname, name="test_ok", repo="server", suite="default"):
    return Link(repo, suite, classname, name)


def selective(guard=("tests/test_guard*.py",), mapper="pytest-module"):
    return from_mapping({"default": {"command": ["sh", "-c", "run ${DSDD_SELECTED_FILES:-}"], "junit": ["r.xml"],
                                     "select": {"mapper": mapper, "guard": list(guard)}}}, "server")["default"]


class BackwardCompatibilityTests(TestCase):
    def setUp(self):
        self.suite = from_mapping({"default": {"command": ["sh", "-c", "pytest"], "junit": ["r.xml"],
                                               "environment": ["FOO"]}}, "executor")["default"]

    def test_golden_definition_and_signature_of_a_suite_without_select(self):
        self.assertIs(type(self.suite), Suite)
        self.assertEqual(asdict(self.suite), GOLDEN_DEFINITION)
        with mock.patch.dict(os.environ):
            os.environ.pop("FOO", None)
            key, inputs = signature(self.suite, {"executor": "abc"}, SCOPE)
        self.assertEqual(key, GOLDEN_SIGNATURE)
        self.assertEqual(set(inputs), {"definition", "candidates", "contracts", "environment"})

    def test_full_mode_does_not_change_the_signature(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("FOO", None)
            plain = signature(self.suite, {"executor": "abc"}, SCOPE)
            full = signature(self.suite, {"executor": "abc"}, SCOPE, {"mode": "full", "reason": "x"})
        self.assertEqual(plain, full)
        self.assertEqual(plain[0], GOLDEN_SIGNATURE)

    def test_select_is_validated_and_other_fields_unchanged(self):
        base = {"command": ["sh", "-c", "run ${DSDD_SELECTED_FILES:-}"], "junit": ["r.xml"]}
        for select in ({}, {"mapper": "nope"}, {"mapper": "path", "extra": 1}, "path",
                       {"mapper": "path", "guard": ["../x"]}, {"mapper": "path", "guard": ["/abs"]},
                       {"mapper": "path", "guard": ["a b"]}, {"mapper": "path", "guard": ["-x"]},
                       {"mapper": "path", "guard": [1]}, {"mapper": "path", "guard": ["a", "a"]}):
            with self.assertRaises(Invalid, msg=select):
                from_mapping({"default": {**base, "select": select}}, "server")
        for guard in (["."], ["./"], ["*"], ["**"], ["**/*"], ["./*"]):
            with self.assertRaisesRegex(Invalid, "whole repository", msg=guard):
                from_mapping({"default": {**base, "select": {"mapper": "path", "guard": guard}}}, "server")
        for command in (["pytest"], ["sh", "-c", "pytest $DSDD_SELECTED_FILES"],
                        ["sh", "-c", "pytest ${DSDD_SELECTED_FILES}"]):
            with self.assertRaisesRegex(Invalid, "literal", msg=command):
                from_mapping({"default": {"command": command, "junit": ["r.xml"],
                                          "select": {"mapper": "path"}}}, "server")
        for command in (["sh", "-c", 'pytest "${DSDD_SELECTED_FILES:-}"'],
                        ["sh", "-c", 'pytest "-x ${DSDD_SELECTED_FILES:-}"'],
                        ["sh", "-c", "pytest '${DSDD_SELECTED_FILES:-}'"]):
            with self.assertRaisesRegex(Invalid, "inside quotes", msg=command):
                from_mapping({"default": {"command": command, "junit": ["r.xml"],
                                          "select": {"mapper": "path"}}}, "server")
        # Quotes elsewhere in the script do not matter, only around the token.
        from_mapping({"default": {"command": ["sh", "-c", 'cd "x" && pytest ${DSDD_SELECTED_FILES:-}'],
                                  "junit": ["r.xml"], "select": {"mapper": "path"}}}, "server")
        suite = from_mapping({"default": {**base, "select": {"mapper": "path"}}}, "server")["default"]
        self.assertEqual(suite.select, Select("path", ()))
        self.assertEqual(asdict(suite)["select"], {"mapper": "path", "guard": ()})

    def test_every_asdict_consumer_sees_the_historical_shape(self):
        # deliver._selection and the re-verification compare asdict(suite); with no select it is unchanged.
        self.assertNotIn("select", asdict(self.suite))
        self.assertIsNone(self.suite.select)


class MappingTests(TestCase):
    def test_pytest_module(self):
        select = Select("pytest-module")
        links = [link("tests.test_b"), link("tests.test_a"), link("tests.test_a", "test_other")]
        self.assertEqual(map_links(select, links), (["tests/test_a.py", "tests/test_b.py"], None))
        self.assertEqual(map_links(select, list(reversed(links))), map_links(select, links))
        for bad in ("tests.sub.test_a", "tests.helper", "test_a", "Service", "tests.test_a.TestCase",
                    "tests/test_a", "other.test_a", "tests.test_"):
            files, reason = map_links(select, [link("tests.test_ok"), link(bad)])
            self.assertIsNone(files, bad)
            self.assertIn("does not match", reason)

    def test_path(self):
        select = Select("path")
        self.assertEqual(map_links(select, [link("src/b.test.ts"), link("a/c.test.tsx"), link("src/b.test.ts")]),
                         (["a/c.test.tsx", "src/b.test.ts"], None))
        for bad in ("../x.test.ts", "a/../x.test.ts", "/abs/x.test.ts", "-x.test.ts", "a//x.test.ts",
                    "./x.test.ts", "x.spec.ts", "x.test.js", "a b.test.ts", ".git/x.test.ts"):
            self.assertIsNone(map_links(select, [link(bad)])[0], bad)

    def test_no_links_is_never_a_selection(self):
        self.assertIsNone(map_links(Select("path"), [])[0])

    def test_mapping_is_a_pure_function_of_the_links(self):
        # It never touches the filesystem: a file that does not exist is still mapped.
        self.assertEqual(map_links(Select("pytest-module"), [link("tests.test_absent")])[0],
                         ["tests/test_absent.py"])

    def test_plan_selection_decisions(self):
        suite = selective()
        links = [link("tests.test_a"), link("tests.test_b")]
        plain = from_mapping({"default": {"command": ["x"], "junit": ["r.xml"]}}, "server")["default"]
        self.assertIsNone(plan_selection(plain, links, last_task=False, full_suite=False))
        chosen = plan_selection(suite, links, last_task=False, full_suite=False)
        self.assertEqual((chosen["mode"], chosen["files"], chosen["guard"], chosen["linked"]),
                         ("linked", ["tests/test_a.py", "tests/test_b.py"], ["tests/test_guard*.py"], 2))
        self.assertIn("last task", plan_selection(suite, links, last_task=True, full_suite=False)["reason"])
        self.assertIn("--full-suite", plan_selection(suite, links, last_task=False, full_suite=True)["reason"])
        unmapped = plan_selection(suite, [*links, link("Service")], last_task=False, full_suite=False)
        self.assertEqual(unmapped["mode"], "full")
        self.assertIn("'Service'", unmapped["reason"])
        missing = plan_selection(suite, links, last_task=False, full_suite=False,
                                 exists=lambda name: name != "tests/test_b.py")
        self.assertEqual(missing["mode"], "full")
        self.assertIn("tests/test_b.py", missing["reason"])


class SignatureTests(TestCase):
    def test_selective_signature_changes_and_is_stable(self):
        suite = selective()
        candidates = {"server": "abc"}
        full = signature(suite, candidates, SCOPE)
        one = {"mode": "linked", "files": ["tests/test_a.py"], "guard": ["tests/test_guard*.py"], "reason": None}
        two = {**one, "files": ["tests/test_b.py", "tests/test_a.py"]}
        first = signature(suite, candidates, SCOPE, one)
        self.assertNotEqual(first[0], full[0])
        self.assertEqual(first, signature(suite, candidates, SCOPE, dict(one, linked=99)))
        self.assertEqual(first[1]["selection"], {"mode": "linked", "files": ["tests/test_a.py"],
                                                 "guard": ["tests/test_guard*.py"]})
        self.assertNotEqual(first[0], signature(suite, candidates, SCOPE, two)[0])
        self.assertEqual(signature(suite, candidates, SCOPE, two), signature(
            suite, candidates, SCOPE, {**two, "files": ["tests/test_a.py", "tests/test_b.py"]}))
        self.assertEqual(full, signature(suite, candidates, SCOPE, {"mode": "full", "reason": "x"}))
        self.assertNotIn("selection", full[1])
        self.assertIn("select", full[1]["definition"])


class RecordedSelectionTests(TestCase):
    """D7: the full/linked decision comes from the record; its deterministic part is cross-checked."""

    def check(self, suite, recorded, links):
        tasks._check_recorded_selection("p/T01/server", "att", suite, recorded, links)

    def test_coherent_selection_is_accepted(self):
        suite = selective()
        recorded = {"mode": "linked", "files": ["tests/test_a.py", "tests/test_b.py"], "guard": ["tests/test_guard*.py"]}
        self.check(suite, recorded, [link("tests.test_a")])
        self.check(suite, recorded, [link("tests.test_a"), link("tests.test_b")])

    def test_incoherent_selection_is_rejected(self):
        suite = selective()
        good = {"mode": "linked", "files": ["tests/test_a.py"], "guard": ["tests/test_guard*.py"]}
        cases = [
            (selective(), {**good, "files": ["tests/test_b.py"]}, [link("tests.test_a")]),  # mapped file not run
            (suite, {**good, "guard": []}, [link("tests.test_a")]),  # guard differs from the definition
            (suite, good, [link("tests.test_a"), link("Service")]),  # an unmappable link now exists
            (suite, {**good, "mode": "full"}, [link("tests.test_a")]),
            (suite, {**good, "files": "tests/test_a.py"}, [link("tests.test_a")]),
            (from_mapping({"default": {"command": ["x"], "junit": ["r.xml"]}}, "server")["default"], good,
             [link("tests.test_a")]),  # the suite never declared select
        ]
        for suite, recorded, links in cases:
            with self.assertRaises(Blocked, msg=recorded):
                self.check(suite, recorded, links)


class LastTaskTests(TestCase):
    def proposal(self, **states):
        definitions = {("T01", "server"): {}, ("T02", "server"): {}, ("T03", "server"): {"state": "cancelled"},
                       ("T01", "client"): {}, ("T04", "server"): {}}
        proposal = SimpleNamespace(id="p", tasks=definitions)
        status = {("T01", "server"): "implemented", ("T02", "server"): "pending", ("T03", "server"): "cancelled",
                  ("T01", "client"): "pending", ("T04", "server"): "integrated", **states}
        return proposal, status

    def last(self, task, repo="server", **states):
        proposal, status = self.proposal(**states)
        repository = SimpleNamespace(name=repo)
        with mock.patch.object(tasks, "task_status", lambda product, proposal, other, repository: (
                status[other, repository.name], None)):
            return tasks._last_repo_task(None, proposal, repository, task)

    def test_pending_sibling_means_not_last(self):
        self.assertFalse(self.last("T01"))

    def test_cancelled_and_other_repo_tasks_are_ignored(self):
        # T03 is cancelled and client/T01 is another repo's: T02 is the only server task left.
        self.assertTrue(self.last("T02"))

    def test_last_once_every_sibling_is_implemented_or_integrated(self):
        self.assertTrue(self.last_with("T01", {("T02", "server"): "implemented"}))

    def last_with(self, task, states):
        proposal, status = self.proposal()
        status.update(states)
        repository = SimpleNamespace(name="server")
        with mock.patch.object(tasks, "task_status", lambda product, proposal, other, repository: (
                status[other, repository.name], None)):
            return tasks._last_repo_task(None, proposal, repository, task)

    def test_any_unfinished_state_counts_as_pending(self):
        for state in ("planning", "planned", "implementing", "pending"):
            self.assertFalse(self.last_with("T01", {("T02", "server"): state}), state)
        self.assertFalse(self.last_with("T02", {("T04", "server"): "implementing"}))


class ExecuteEnvironmentTests(TestCase):
    """D4: DSDD_SELECTED_FILES is always set or removed; guard globs are expanded and empty ones ignored."""

    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.repo = self.home / "repo"
        (self.repo / "tests").mkdir(parents=True)
        git.run(self.repo, "init", "-b", "main")
        git.run(self.repo, "config", "user.name", "Fixture")
        git.run(self.repo, "config", "user.email", "fixture@example.test")
        (self.repo / "run.py").write_text(
            "import os, sys\nfrom pathlib import Path\n"
            "missing = [a for a in sys.argv[1:] if not Path(a).exists()]\n"
            "Path('seen.txt').write_text(repr(os.environ.get('DSDD_SELECTED_FILES')))\n"
            "tests = ''.join(f'<testcase classname=\"{a}\" name=\"t\"/>' for a in sys.argv[1:])\n"
            "Path('r.xml').write_text('<testsuite>' + tests + '</testsuite>')\n"
            "sys.exit(2 if missing else 0)\n")
        for name in ("test_a", "test_guard1", "test_guard2"):
            (self.repo / "tests" / f"{name}.py").write_text("")
        sha = git.commit(self.repo, ["run.py", "tests/test_a.py", "tests/test_guard1.py", "tests/test_guard2.py"], "test: fixture")
        repo = workspace.Repo("server", self.repo, "refs/heads/main", "python", ("API",))
        self.product = workspace.Product(self.repo, "fixture", repo, {"server": repo}, "Fixture")
        self.candidates = {"server": sha}
        self.store = Store(self.home / "state")
        self.suite = SelectiveSuite("server", "default",
                                    ("sh", "-c", f"{sys.executable} run.py ${{DSDD_SELECTED_FILES:-}}"), (0,),
                                    ("r.xml",), (), (), (), True,
                                    Select("pytest-module", ("tests/test_guard*.py",)))

    def run_suite(self, selection, suite=None, **kwargs):
        return suites.execute(self.store, self.product, "ns", suite or self.suite, self.candidates, SCOPE,
                              selection=selection, **kwargs)

    def test_selected_files_guard_expansion_and_empty_glob(self):
        selection = plan_selection(self.suite, [link("tests.test_a")], last_task=False, full_suite=False)
        with mock.patch.dict(os.environ, {SELECTED_ENV: "tests/exported.py"}):
            record = self.run_suite(selection)
        self.assertTrue(record["complete"], record.get("diagnostic"))
        self.assertEqual([test["classname"] for test in record["tests"]],
                         ["tests/test_a.py", "tests/test_guard1.py", "tests/test_guard2.py"])
        self.assertEqual(record["selection"]["guard_files"], ["tests/test_guard1.py", "tests/test_guard2.py"])
        self.assertEqual(record["inputs"]["selection"]["guard"], ["tests/test_guard*.py"])
        self.assertEqual(record["selection"]["executed"], 3)
        self.assertEqual(record["selection"]["mode"], "linked")
        self.assertEqual(record["inputs"]["selection"]["files"], ["tests/test_a.py"])

    def test_variable_is_removed_in_full_runs_and_without_selection(self):
        for selection in ({"mode": "full", "reason": "last task"}, None):
            with self.subTest(selection=selection), mock.patch.dict(os.environ, {SELECTED_ENV: "tests/exported.py"}):
                record = self.run_suite(selection, retry=True)
                self.assertTrue(record["complete"], record.get("diagnostic"))
                self.assertEqual(record["tests"], [])  # run.py got no arguments
                if selection:
                    self.assertEqual(record["selection"], {"mode": "full", "reason": "last task"})
                    self.assertNotIn("selection", record["inputs"])
                else:
                    self.assertNotIn("selection", record)

    def test_variable_is_unset_in_the_child_environment(self):
        suite = Suite("server", "plain", ("sh", "-c", "echo \"SEL=[${DSDD_SELECTED_FILES-unset}]\"; echo '<testsuite/>' > r.xml"),
                      (0,), ("r.xml",), (), (), (), True)
        with mock.patch.dict(os.environ, {SELECTED_ENV: "tests/exported.py"}):
            record = self.run_suite(None, suite)
        self.assertTrue(record["complete"])
        self.assertIn("SEL=[unset]", (self.store.path / record["artifact_dir"] / "suite.log").read_text())

    def test_resolve_guard(self):
        tree = ["tests/test_a.py", "tests/test_guard1.py", "tests/test_guard2.py", "-odd.py", "tests/.hidden.py"]
        self.assertEqual(resolve_guard(tree, ["tests/test_guard*.py", "tests/test_a.py"]),
                         (["tests/test_a.py", "tests/test_guard1.py", "tests/test_guard2.py"], None))
        self.assertEqual(resolve_guard(tree, ["tests/*.py"])[0],
                         ["tests/test_a.py", "tests/test_guard1.py", "tests/test_guard2.py"])  # dotfile skipped
        self.assertEqual(resolve_guard(tree, ["*.py"]), (["./-odd.py"], None))  # option-looking name prefixed
        self.assertEqual(resolve_guard(tree, ["tests/test_guard*.py", "tests/none*.py"]),
                         ([], "guard pattern matched nothing: tests/none*.py"))
        files, reason = resolve_guard([*tree, "tests/test_guard 3.py"], ["tests/test_guard*.py"])
        self.assertEqual(files, [])
        self.assertIn("whitespace", reason)

    def test_guard_that_matches_nothing_or_has_blanks_falls_back_to_full(self):
        suite = SelectiveSuite("server", "default", ("sh", "-c", "x ${DSDD_SELECTED_FILES:-}"), (0,), ("r.xml",),
                               (), (), (), True, Select("pytest-module", ("tests/test_guard*.py", "gone/*.py")))
        tree = git.files(self.repo, self.candidates["server"])
        chosen = plan_selection(suite, [link("tests.test_a")], last_task=False, full_suite=False, tree=tree)
        self.assertEqual(chosen, {"mode": "full", "reason": "guard pattern matched nothing: gone/*.py"})
        blanks = plan_selection(self.suite, [link("tests.test_a")], last_task=False, full_suite=False,
                                tree=[*tree, "tests/test_guard 3.py"])
        self.assertEqual(blanks["mode"], "full")
        self.assertIn("whitespace", blanks["reason"])
        # Executing a linked selection whose guard cannot be resolved is a recorded failure, never a silent skip.
        forced = {"mode": "linked", "files": ["tests/test_a.py"], "guard": ["gone/*.py"], "reason": None}
        record = self.run_suite(forced, suite)
        self.assertFalse(record["complete"])
        self.assertIn("guard pattern matched nothing", record["diagnostic"])

    def test_option_looking_guard_file_is_prefixed_when_executed(self):
        (self.repo / "-odd.py").write_text("")
        sha = git.commit(self.repo, ["-odd.py"], "test: odd name")
        self.candidates = {"server": sha}
        suite = SelectiveSuite("server", "default", self.suite.command, (0,), ("r.xml",), (), (), (), True,
                               Select("pytest-module", ("*.py",)))
        selection = plan_selection(suite, [link("tests.test_a")], last_task=False, full_suite=False,
                                   tree=git.files(self.repo, sha))
        record = self.run_suite(selection, suite)
        self.assertIn("./-odd.py", [test["classname"] for test in record["tests"]])

    def test_deliver_runs_the_complete_suite_without_the_variable(self):
        from dsdd import deliver
        key = ("server", "default")
        delivery = SimpleNamespace(suites={key: self.suite}, suite_contracts={key: SCOPE}, points={},
                                   candidates=self.candidates, parent="specs")
        real = suites.execute
        with mock.patch.object(suites, "execute", wraps=real) as spy, \
                mock.patch.dict(os.environ, {SELECTED_ENV: "tests/exported.py"}):
            output = deliver._records(self.store, "release", delivery, run=self.product)
        self.assertNotIn("selection", spy.call_args.kwargs)
        record = output[key]
        self.assertTrue(record["complete"], record.get("diagnostic"))
        self.assertEqual(record["tests"], [])  # the runner received no file arguments
        self.assertNotIn("selection", record)
        self.assertNotIn("selection", record["inputs"])


class SelectiveWorkflowTests(TestCase):
    """Round trip through the real CLI: implement -> selective attempt -> re-verification."""

    GEN = ("import sys\nfrom pathlib import Path\nfrom xml.etree import ElementTree as ET\n"
           "args = sys.argv[1:] or sorted(str(p) for p in Path('tests').glob('test_*.py'))\n"
           "missing = [a for a in args if not Path(a).exists()]\n"
           "root = ET.Element('testsuite')\n"
           "for a in args:\n"
           "    ET.SubElement(root, 'testcase', classname='tests.' + Path(a).stem, name='test_ok')\n"
           "ET.ElementTree(root).write('report.xml')\n"
           "sys.exit(2 if missing else 0)\n")

    def setUp(self):
        self.fixture = workflow_fixture.WorkflowTests("runTest")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        fixture = self.fixture
        manifest = yaml_data(fixture.manifest.read_bytes(), "manifest")
        manifest["repos"][1]["suites"] = {"default": {
            "command": ["sh", "-c", 'exec "$0" gen.py ${DSDD_SELECTED_FILES:-}', sys.executable],
            "junit": ["report.xml"],
            "select": {"mapper": "pytest-module", "guard": ["tests/test_guard*.py"]}}}
        fixture.manifest.write_bytes(yaml_bytes(manifest))
        fixture.cli("setup", "--manifest", fixture.manifest, "--confirm")

    def propose(self, first_link="tests.test_a", second_link="tests.test_b"):
        fixture = self.fixture
        points = [{"case": "CORE-001", "id": "api", "mode": "automated", "platform": "API",
                   "participants": ["server"], "steps": "Check", "expected": "Ready",
                   "tests": [{"repo": "server", "suite": "default", "classname": first_link, "name": "test_ok"},
                             {"repo": "server", "suite": "default", "classname": second_link, "name": "test_ok"}]}]
        agreement = fixture.input("agreement.yaml", {
            "title": "Two tasks", "objective": "Split", "new_spec_modules": {"CORE": "Core"},
            "tasks": [{"id": "T01", "repo": "server", "title": "First", "cases": ["CORE-001"]},
                      {"id": "T02", "repo": "server", "title": "Second", "cases": ["CORE-001"], "depends_on": ["T01"]}],
            "points": points})
        delta = fixture.input("delta_CORE.md", workflow_fixture.SPEC.replace("## 4. Functional requirements", "## CORE")
                              .replace("API: Automated · Device: Manual", "API: Automated"))
        fixture.cli("propose", "sel", "--file", agreement, "--delta", delta, "--freeze")
        self.links = {"T01": first_link, "T02": second_link}
        for task, paths in (("T01", ["service.py", "gen.py", "tests/test_a.py", "tests/test_guard1.py"]),
                            ("T02", ["tests/test_b.py"])):
            plan = fixture.input(f"{task}.yaml", {
                "phases": [{"id": "work", "goal": "Implement", "paths": paths}],
                "evidence": [{"requirement": "CORE-R01", "path": "service.py", "line": 1}] if task == "T01" else [],
                "verification_parts": [{"case": "CORE-001", "description": task, "mode": "automated",
                                        "tests": [{"repo": "server", "suite": "default",
                                                   "classname": self.links[task], "name": "test_ok"}]}]})
            self.plans = getattr(self, "plans", {})
            self.plans[task] = plan

        original = fixture.agent

        def agent(role, inputs, cwd):
            result = original(role, inputs, cwd)
            if role == "implement" and inputs.get("action") != "assess_plan":
                files = {"T01": {"service.py": workflow_fixture.SERVICE, "gen.py": self.GEN, "tests/test_a.py": "",
                                 "tests/test_guard1.py": ""},
                         "T02": {"tests/test_b.py": ""}}[inputs["task"]]
                result["files"] = [{"path": name, "content": content} for name, content in files.items()]
            return result
        fixture.handler = agent

    def attempts(self):
        out = []
        for path in sorted((self.fixture.state / "attempts").glob("**/index.json")):
            out.extend(json.loads(path.read_text()))
        return out

    def ran(self, attempt):
        return sorted(test["classname"] for test in attempt["tests"])

    def plan_and_implement(self, task, *flags):
        self.fixture.cli("plan", "sel", task, "server", "--file", self.plans[task], "--close")
        return self.fixture.cli("implement", "sel", task, "server", *flags)

    def reverify(self, task):
        fixture = self.fixture
        store = Store(fixture.state)
        product = workspace.discover(fixture.docs, store)
        proposal = proposals.frozen(product, "sel")
        repository = product.resolve_repo("server")
        plan = tasks.state_at(proposal, repository, task, git.resolve(repository.path, proposals.task_ref("sel", task)))
        self.assertEqual(plan["state"], "implemented")
        tasks.verify_local_evidence(product, store, proposal, repository, task, plan)
        return plan

    def test_selective_then_full_round_trip_with_changed_last_task(self):
        self.propose()
        with mock.patch.dict(os.environ, {SELECTED_ENV: "tests/exported.py"}):
            self.plan_and_implement("T01")
            (first,) = self.attempts()
            self.assertEqual(first["selection"]["mode"], "linked")
            self.assertEqual(self.ran(first), ["tests.test_a", "tests.test_guard1"])  
            self.assertEqual(first["inputs"]["selection"]["files"], ["tests/test_a.py"])
            self.assertTrue(first["complete"])
            self.reverify("T01")  # T02 still unimplemented: the recorded decision and the state agree
            self.plan_and_implement("T02")
        second = [a for a in self.attempts() if a["id"] != first["id"]]
        self.assertEqual(len(second), 1)
        # T02 is the last task of the repo: full suite, no selection in the signature, exported variable ignored.
        self.assertEqual(second[0]["selection"], {"mode": "full", "reason": "last task of the repository in the proposal"})
        self.assertNotIn("selection", second[0]["inputs"])
        self.assertEqual(self.ran(second[0]), ["tests.test_a", "tests.test_b", "tests.test_guard1"])
        # T01 would now be computed as "last", but its recorded selective attempt still re-verifies.
        plan = self.reverify("T01")
        self.assertEqual(plan["local_attempts"][0]["inputs"]["selection"]["mode"], "linked")
        self.reverify("T02")

    def test_full_suite_flag_runs_the_whole_suite(self):
        self.propose()
        self.plan_and_implement("T01", "--full-suite")
        (attempt,) = self.attempts()
        self.assertEqual(attempt["selection"], {"mode": "full", "reason": "--full-suite requested"})
        self.assertEqual(self.ran(attempt), ["tests.test_a", "tests.test_guard1"])  # everything the repo has so far
        self.assertNotIn("selection", attempt["inputs"])
        self.reverify("T01")

    def test_unmappable_link_falls_back_to_full(self):
        self.propose(first_link="tests.sub.test_a")
        self.fixture.cli("plan", "sel", "T01", "server", "--file", self.plans["T01"], "--close")
        self.fixture.cli("implement", "sel", "T01", "server", exit=3)  # the fixture suite cannot report that name
        (attempt,) = self.attempts()
        self.assertEqual(attempt["selection"]["mode"], "full")
        self.assertIn("does not match mapper pytest-module", attempt["selection"]["reason"])
        self.assertNotIn("selection", attempt["inputs"])
        self.assertEqual(self.ran(attempt), ["tests.test_a", "tests.test_guard1"])

    def test_full_attempt_is_not_reused_as_selective(self):
        self.propose()
        self.plan_and_implement("T01")
        self.fixture.cli("implement", "sel", "T01", "server", "--new-verification", "--full-suite")
        self.assertEqual(sorted(a["selection"]["mode"] for a in self.attempts()), ["full", "linked"])
        self.assertEqual(len({a["inputs"].get("selection") is None for a in self.attempts()}), 2)

    def test_retry_keeps_the_saved_selection_after_a_sibling_changes_state(self):
        self.propose()
        self.plan_and_implement("T01")
        (first,) = self.attempts()
        self.assertEqual(first["selection"]["mode"], "linked")
        # The sibling is now "implemented": a recomputation would pick the full suite.
        with mock.patch.object(tasks, "_last_repo_task", return_value=True) as last:
            # One invocation only: `--retry` re-runs the suite on every resume, and the role
            # request that follows (the plan assessment) is not what this test is about.
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                cli_main(["--root", str(self.fixture.docs), "--state-dir", str(self.fixture.state), "--json",
                          "implement", "sel", "T01", "server", "--new-verification", "--retry"])
        last.assert_not_called()
        attempts = self.attempts()
        self.assertEqual(len(attempts), 2)  # same signature, run again
        self.assertEqual({a["selection"]["mode"] for a in attempts}, {"linked"})
        self.assertEqual(attempts[1]["retry_of"], first["id"])
        self.assertEqual(self.ran(attempts[1]), self.ran(first))
        # Without --retry the decision is recomputed from the new state: the full suite.
        with mock.patch.object(tasks, "_last_repo_task", return_value=True):
            self.fixture.cli("implement", "sel", "T01", "server", "--new-verification")
        self.assertIn("full", {a["selection"]["mode"] for a in self.attempts()})

    def test_incoherent_saved_selection_is_recomputed_and_says_why(self):
        suite = selective()
        links = [link("tests.test_a"), link("tests.test_b")]
        store = mock.Mock()
        operation = {"steps": {"selection": {"default": {"mode": "linked", "files": ["tests/test_a.py"],
                                                           "guard": ["tests/test_guard*.py"]}}}}
        computed = {"mode": "linked", "files": ["tests/test_a.py", "tests/test_b.py"],
                    "guard": ["tests/test_guard*.py"], "reason": None}
        decision = tasks._decide_selection(store, operation, "ns", suite, links, retry=False, full_suite=False,
                                           compute=lambda: computed)
        self.assertEqual(decision["files"], computed["files"])
        self.assertIn("not coherent", decision["recomputed"])
        again = tasks._decide_selection(store, operation, "ns", suite, links, retry=False, full_suite=False,
                                        compute=lambda: self.fail("saved decision must be reused"))
        self.assertEqual(again, decision)

    def test_guard_matching_nothing_runs_the_full_suite_with_the_reason(self):
        self.propose()
        original = self.fixture.handler

        def agent(role, inputs, cwd):
            result = original(role, inputs, cwd)
            result["files"] = [entry for entry in result["files"] if "guard" not in entry["path"]]
            return result
        self.fixture.handler = agent
        self.plan_and_implement("T01")
        (attempt,) = self.attempts()
        self.assertEqual(attempt["selection"], {"mode": "full",
                                                "reason": "guard pattern matched nothing: tests/test_guard*.py"})
        self.assertEqual(self.ran(attempt), ["tests.test_a"])

    def test_siblings_pending_on_each_other_both_run_selectively(self):
        # Documented behavior: while neither sibling is implemented each sees the other as pending.
        proposal = SimpleNamespace(tasks={("T01", "server"): {}, ("T02", "server"): {}})
        repository = SimpleNamespace(name="server")
        with mock.patch.object(tasks, "task_status", return_value=("planned", None)):
            self.assertFalse(tasks._last_repo_task(None, proposal, repository, "T01"))
            self.assertFalse(tasks._last_repo_task(None, proposal, repository, "T02"))

    def test_linked_test_missing_from_junit_is_named(self):
        self.propose()
        original = self.fixture.handler

        def agent(role, inputs, cwd):
            result = original(role, inputs, cwd)
            for entry in result["files"]:
                if entry["path"] == "gen.py":
                    entry["content"] = entry["content"].replace("name='test_ok'", "name='test_other'")
            return result
        self.fixture.handler = agent
        self.fixture.cli("plan", "sel", "T01", "server", "--file", self.plans["T01"], "--close")
        blocked = self.fixture.cli("implement", "sel", "T01", "server", exit=3)
        self.assertIn("selected test missing in JUnit: tests.test_a::test_ok", blocked["error"])


    # A finding recorded while the implement agent works moves HEAD but must not void its request.
    def test_findings_recorded_while_the_agent_works_keep_the_open_code_request(self):
        fixture = self.fixture
        self.propose()
        fixture.cli("plan", "sel", "T01", "server", "--file", self.plans["T01"], "--close")
        original = fixture.handler
        recorded = []

        def agent(role, inputs, cwd):
            result = original(role, inputs, cwd)
            if role == "implement" and inputs.get("action") != "assess_plan" and not recorded:
                # The agent edits the checkout directly and a finding is recorded in the meantime.
                for item in result["files"]:
                    target = cwd / item["path"]
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(item["content"])
                head = git.resolve(cwd, "HEAD")
                recorded.append(fixture.cli("finding", "sel", "T01", "server", "--summary", "Seen while implementing",
                                            "--evidence", "service.py")["finding"])
                self.assertNotEqual(git.resolve(cwd, "HEAD"), head)
            return result
        fixture.handler = agent
        done = fixture.cli("implement", "sel", "T01", "server")
        self.assertEqual(done["state"], "implemented")
        self.assertEqual(len(recorded), 1)

    def test_other_commits_since_the_request_still_count_as_unreviewed_changes(self):
        fixture = self.fixture
        self.propose()
        fixture.cli("plan", "sel", "T01", "server", "--file", self.plans["T01"], "--close")
        original = fixture.handler
        moved = []

        def agent(role, inputs, cwd):
            result = original(role, inputs, cwd)
            if role == "implement" and inputs.get("action") != "assess_plan" and not moved:
                for item in result["files"]:
                    target = cwd / item["path"]
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(item["content"])
                (cwd / "tests").mkdir(exist_ok=True)
                (cwd / "tests" / "test_guard1.py").write_text("")
                (cwd / "unrelated.txt").write_text("manual\n")
                git.commit(cwd, ["unrelated.txt"], "manual commit while the agent worked")
                moved.append(True)
            return result
        fixture.handler = agent
        blocked = fixture.cli("implement", "sel", "T01", "server", exit=3)
        self.assertIn("Review local changes in the task checkout", blocked["error"])


class GlobMatchTests(TestCase):
    """The guard matcher must behave like `sh` on every supported Python (no `glob.translate`)."""

    def test_star_question_and_classes_stay_inside_one_segment(self):
        self.assertTrue(suites.glob_match("tests/test_*openapi*.py", "tests/test_ai_openapi.py"))
        self.assertTrue(suites.glob_match("tests/test_?em.py", "tests/test_dem.py"))
        self.assertTrue(suites.glob_match("tests/test_[dh]*.py", "tests/test_health.py"))
        self.assertFalse(suites.glob_match("tests/test_[!d]*.py", "tests/test_dem.py"))
        self.assertFalse(suites.glob_match("tests/*.py", "tests/sub/test_x.py"))
        self.assertFalse(suites.glob_match("tests/test_*.py", "tests/test_x.py/extra"))

    def test_dotfiles_need_an_explicit_dot_and_the_whole_name_must_match(self):
        self.assertFalse(suites.glob_match("tests/*", "tests/.hidden.py"))
        self.assertTrue(suites.glob_match("tests/.*.py", "tests/.hidden.py"))
        self.assertFalse(suites.glob_match("tests/test_*.py", "tests/test_x.pyc"))
        self.assertFalse(suites.glob_match("*.py", "tests/test_x.py"))
        self.assertFalse(suites.glob_match("tests/test_dem.py", "tests/Test_dem.py"))

    def test_resolve_guard_uses_the_portable_matcher(self):
        tree = ["tests/test_ai_openapi.py", "tests/test_auth_contract.py", "tests/test_dem.py", "tests/conftest.py"]
        files, reason = suites.resolve_guard(tree, ["tests/test_*openapi*.py", "tests/test_*contract*.py", "tests/test_dem.py"])
        self.assertIsNone(reason)
        self.assertEqual(files, ["tests/test_ai_openapi.py", "tests/test_auth_contract.py", "tests/test_dem.py"])
        self.assertIn("matched nothing", suites.resolve_guard(tree, ["tests/test_*security*.py"])[1])

    def test_no_api_newer_than_python_3_11_is_imported(self):
        self.assertFalse(hasattr(sys.modules["dsdd.suite_runner.suites"], "translate"))


if __name__ == "__main__":
    run_tests()
