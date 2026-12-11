from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import subprocess
import sys
import unittest

from dsdd import deliver, git, proposals, workspace
from dsdd.cli import main
from dsdd.show import main as show
from dsdd.storage import Store, yaml_bytes, yaml_data
from dsdd.tasks import state_at


SPEC = """# CORE — Core

## 4. Functional requirements

### CORE-R01 · Return a status
- **Delta:** new
- **Statement:** A service responds with "ready".

#### CORE-001 · A caller receives ready
- **Delta:** new
- **Type:** Success
- **Priority:** High
- **Given** a deployed service
- **When** a caller reads its status
- **Then** the response includes ready
- **Verification:** API: Automated · Device: Manual
"""

SERVICE = """def status():
    return "ready"
"""

JUNIT = """from pathlib import Path
from service import status
assert status() == "ready"
Path("report.xml").write_text('<testsuite><testcase classname="Service" name="test_CORE_001"/></testsuite>')
"""

SUITES = {"schema": 1, "suites": {"default": {
    "command": [sys.executable, "run_tests.py"], "junit": ["report.xml"],
}}}


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.docs = self.home / "docs"
        self.server = self.home / "server"
        self.client = self.home / "client"
        self.state = self.home / "state"
        for path in (self.docs, self.server, self.client):
            path.mkdir()
            git.run(path, "init", "--initial-branch=main")
            git.run(path, "config", "user.name", "Fixture")
            git.run(path, "config", "user.email", "fixture@example.test")
        self.manifest = self.input("product.yaml", {
            "schema": 1, "product": "fixture", "docs": "docs", "actor": "Release owner",
            "repos": [
                {"name": name, "path": path, "integration": "main", "stack": "python", **({"platform": platforms[0]} if platforms else {}), **({"suites": SUITES["suites"]} if name == "server" else {})}
                for name, path, platforms in [("docs", ".", []), ("server", "../server", ["API"]),
                                               ("client", "../client", ["Device"])]
            ],
        })
        self.calls = []
        self.handler = self.agent

    def input(self, filename, data):
        path = self.home / filename
        path.write_bytes(data.encode() if isinstance(data, str) else yaml_bytes(data))
        if isinstance(data, dict) and isinstance(data.get("phases"), list) and path.suffix == ".yaml":
            markdown = "# Fixture plan\n\nFixture audit and regression.\n"
            markdown += "".join(f"\n## Phase {phase['id']}\n{phase.get('goal', 'Work')}.\n"
                                for phase in data["phases"])
            path.with_suffix(".md").write_text(markdown)
        return path

    def cli(self, *args, exit=0):
        command = list(map(str, args))
        for _ in range(10):
            out = StringIO()
            err = StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = main(["--root", str(self.docs), "--state-dir", str(self.state), "--json", *command])
            result = json.loads(out.getvalue())
            if result.get("state") != "waiting-role":
                self.assertEqual(code, exit, out.getvalue() + err.getvalue())
                return result
            request = json.loads(Path(result["request"]["path"]).read_text())
            response = self.handler(request["role"], request["inputs"], Path(request["worktree"]))
            output = self.home / "skill-result.json"
            output.write_text(json.dumps({"request": request["request"], **response}))
            command = ["resume", result["operation"], "--result", str(output)]
        self.fail(f"Workflow did not settle: {args}")

    def show(self, *args):
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(show(["--root", str(self.docs), "--json", *args]), 0)
        return json.loads(output.getvalue())

    def agent(self, role, inputs, cwd):
        self.calls.append((role, str(cwd)))
        files = []
        if role == "implement" and inputs.get("action") != "assess_plan":
            expected = ({"service.py": SERVICE, "run_tests.py": JUNIT} if inputs["repo"] == "server"
                        else {"client.py": "def shows_ready():\n    return True\n"})
            files = [{"path": name, "content": content} for name, content in expected.items()]
        result = {"status": "complete", "summary": "Fixture result", "files": files, "questions": [], "findings": []}
        if role == "plan-verifier" or (role == "implement" and inputs.get("action") == "assess_plan"):
            result["review"] = {
                "examined": ["plan phases", "proposal review", "pinned code"],
                "evidence": ["Inspected the persisted-data candidates in the request"],
                "conclusion": "No undeclared persisted-data changes.",
                "data_changes": [],
            }
        return result

    def approval(self, repo):
        return self.cli("integrate", "first", "T01", repo, exit=3)["approval"]

    def test_empty_product_to_delivery_with_external_manual_verification(self):
        manifest = yaml_data(self.manifest.read_bytes(), "fixture")
        manifest["repos"][2]["suites"] = {"default": {"command": [sys.executable, "verify_client.py"],
                                                       "junit": ["client-report.xml"]}}
        self.manifest.write_bytes(yaml_bytes(manifest))
        original_handler = self.handler
        def task_agent(role, inputs, cwd):
            result = original_handler(role, inputs, cwd)
            if role == "implement" and inputs.get("action") != "assess_plan" and inputs["repo"] == "client":
                result["files"].append({"path": "verify_client.py", "content":
                    "from pathlib import Path\nfrom client import shows_ready\nassert shows_ready()\n"
                    "Path('client-report.xml').write_text('<testsuite><testcase classname=\"Client\" name=\"test_part\"/></testsuite>')\n"})
            return result
        self.handler = task_agent
        self.cli("setup", "--manifest", self.manifest, "--confirm")
        first = git.resolve(self.docs, "HEAD")
        self.cli("setup", "--manifest", self.manifest, "--confirm")
        self.assertEqual(git.resolve(self.docs, "HEAD"), first)

        agreement = self.input("agreement.yaml", {
            "title": "First delivery", "objective": "Give the service an observable ready status",
            "new_spec_modules": {"CORE": "Core"},
            "tasks": [{"id": "T01", "title": "Create the runner and status", "repo": "server", "cases": ["CORE-001"]},
                      {"id": "T01", "title": "Create the client", "repo": "client", "cases": ["CORE-001"]}],
            "points": [
                {"case": "CORE-001", "id": "api", "mode": "automated", "platform": "API",
                 "steps": "Request status", "expected": "Returns ready", "participants": ["server"],
                 "tests": [{"repo": "server", "suite": "default", "classname": "Service", "name": "test_CORE_001"}]},
                {"case": "CORE-001", "id": "device", "mode": "manual", "platform": "Device",
                 "steps": "Open the deployed client", "expected": "Shows ready", "participants": ["client"]},
            ],
        })
        delta = self.input("delta_CORE.md", SPEC.replace("## 4. Functional requirements", "## CORE"))
        self.cli("propose", "first", "--file", agreement, "--delta", delta)
        self.cli("propose", "first", "--freeze")
        status = self.cli("status", "--next")
        self.assertEqual(status["recommended"]["command"], "workflow.py plan first T01 server")
        self.assertEqual(self.show("CORE-001", "--proposal", "first")[0]["change"], "new")
        self.assertEqual(self.calls, [])
        self.cli("validate")
        original_manifest = (self.docs / "product.yaml").read_bytes()
        changed = yaml_data(original_manifest, "product.yaml")
        changed["repos"][1]["suites"] = {}
        (self.docs / "product.yaml").write_bytes(yaml_bytes(changed))
        self.assertTrue(self.cli("validate")["valid"])
        git.commit(self.docs, ["product.yaml"], "temporarily remove suite")
        invalid = self.cli("validate", exit=2)
        self.assertTrue(any("CORE-001/api" in entry["message"] and "server/default" in entry["message"]
                            for entry in invalid["diagnostics"]))
        (self.docs / "product.yaml").write_bytes(original_manifest)
        git.commit(self.docs, ["product.yaml"], "restore suite")
        self.assertTrue(self.cli("validate")["valid"])

        worktree = None
        for repo, names in (("server", ["service.py", "run_tests.py"]), ("client", ["client.py", "verify_client.py"])):
            plan = self.input(f"{repo}-plan.yaml", {
                "phases": [{"id": "skeleton", "goal": "Establish behavior and a runner", "paths": names}],
                "verification_parts": [{"case": "CORE-001", "description": "Verify the task contribution",
                                        "mode": "automated",
                                        "tests": ([{"repo": "server", "suite": "default", "classname": "Service",
                                                    "name": "test_CORE_001"}] if repo == "server" else
                                                  [{"repo": "client", "suite": "default", "classname": "Client",
                                                    "name": "test_part"}])}],
                "evidence": [{"requirement": "CORE-R01", "path": names[0], "line": 1,
                              "symbol": "status" if repo == "server" else "shows_ready"}],
            })
            closed = self.cli("plan", "first", "T01", repo, "--file", plan, "--close")
            self.assertEqual(closed["state"], "planned")
            worktree = worktree or closed["worktree"]
            self.cli("implement", "first", "T01", repo)

        product = workspace.discover(Path(worktree), Store(self.state))
        self.assertEqual(product.name, "fixture")
        self.assertNotEqual(self.calls[0][1], self.calls[1][1])
        approval = self.approval("server")
        (self.server / "integration-touch").write_text("parallel work")
        git.commit(self.server, ["integration-touch"], "chore: concurrent integration")
        self.cli("integrate", "first", "T01", "server", "--approve", approval, exit=3)
        self.cli("integrate", "first", "T01", "server", "--approve", self.approval("server"))
        automatic = self.cli("integrate", "first", "T01", "client", "--auto")
        self.assertEqual(automatic["state"], "integrated")
        self.cli("integrate", "first", "T01", "client", "--auto", "--approve", "x", exit=2)
        self.assertTrue(git.clean(self.server))
        self.assertEqual((self.server / "integration-touch").read_text(), "parallel work")

        before = git.resolve(self.docs, "HEAD")
        preview = self.cli("deliver", "initial", "--propose", "first", "--preview")
        self.assertIsNone(preview["suites"][0]["attempt"])
        self.assertEqual(git.resolve(self.docs, "HEAD"), before)
        blocked = self.cli("deliver", "initial", "--propose", "first", "--confirm", preview["confirmation_token"], exit=3)
        self.assertEqual(blocked["blockers"], ["CORE-001/device: pending"])
        self.assertTrue(Path(blocked["issues"]).is_file())
        (self.docs / "notes.md").write_text("Unrelated note\n")
        git.commit(self.docs, ["notes.md"], "docs: unrelated update")
        same = self.cli("deliver", "initial", "--propose", "first", "--preview")
        self.assertEqual(same["confirmation_token"], preview["confirmation_token"])
        self.assertFalse(same["confirmation_required"])
        manual = self.input("manual.yaml", {"manual": [
            {"point": "CORE-001/device", "result": "passed", "instance": "External demonstration device"},
        ]})
        manifest = yaml_data((self.docs / "product.yaml").read_bytes(), "product.yaml")
        manifest["repos"][1]["suites"]["default"]["environment"] = ["DSDD_FIXTURE_FLAG"]
        (self.docs / "product.yaml").write_bytes(yaml_bytes(manifest))
        git.commit(self.docs, ["product.yaml"], "change suite definition")
        updated_preview = self.cli("deliver", "initial", "--propose", "first", "--preview")
        self.assertNotEqual(updated_preview["confirmation_token"], preview["confirmation_token"])
        self.assertTrue(updated_preview["confirmation_required"])
        self.assertIsNotNone(updated_preview["selection_change"])
        persisted = json.loads((self.state / "delivery" / f"{product.key}-initial"
                                / "selection.json").read_text())
        self.assertEqual(persisted["confirmed"], preview["selection"])
        self.assertEqual(persisted["presented"], updated_preview["selection"])
        stale = self.cli("deliver", "initial", "--propose", "first", "--manual", manual,
                         "--confirm", preview["confirmation_token"], exit=3)
        self.assertIn("does not match", stale["error"])
        self.assertEqual(json.loads((self.state / "delivery" / f"{product.key}-initial"
                                     / "selection.json").read_text())["confirmed"], preview["selection"])
        unconfirmed = self.cli("deliver", "initial", "--propose", "first", "--manual", manual, exit=3)
        self.assertTrue(any("requires explicit confirmation" in item for item in unconfirmed["blockers"]))
        self.assertEqual(unconfirmed["selection_change"]["after"], updated_preview["selection"])
        resumed = self.cli("resume", unconfirmed["operation"], exit=3)
        self.assertTrue(any("requires explicit confirmation" in item for item in resumed["blockers"]))
        original_stage = deliver._stage
        advanced = []
        def advance_during_close(*args, **kwargs):
            if not advanced:
                advanced.append(True)
                manifest = yaml_data((self.docs / "product.yaml").read_bytes(), "product.yaml")
                manifest["repos"][1]["suites"]["default"]["environment"].append("DSDD_OTHER_FLAG")
                (self.docs / "product.yaml").write_bytes(yaml_bytes(manifest))
                git.commit(self.docs, ["product.yaml"], "change suite during close")
            return original_stage(*args, **kwargs)
        with patch.object(deliver, "_stage", advance_during_close):
            changed = self.cli("deliver", "initial", "--propose", "first", "--manual", manual,
                               "--confirm", updated_preview["confirmation_token"], exit=3)
        self.assertTrue(any("requires explicit confirmation" in item for item in changed["blockers"]))
        self.assertIsNotNone(changed["selection_change"])
        final_preview = self.cli("deliver", "initial", "--propose", "first", "--preview")
        ready = self.cli("deliver", "initial", "--propose", "first", "--manual", manual,
                         "--confirm", final_preview["confirmation_token"], exit=3)
        self.assertTrue(ready["closure_confirmation_required"])
        self.assertFalse((self.docs / "release" / "initial" / "release.yaml").exists())
        wrong = self.cli("deliver", "initial", "--propose", "first", "--confirm-close", "invalid", exit=3)
        self.assertIn("does not match", wrong["error"])
        matrix_path = self.docs / ready["editable_matrix"]
        edited_matrix = yaml_data(matrix_path.read_bytes(), "matrix")
        manual_row = next(point for row in edited_matrix["rows"] for point in row["points"]
                          if point["key"] == "CORE-001/device")
        manual_row["manual"] = {"result": "omitted", "reason": "Fixture decision"}
        matrix_path.write_bytes(yaml_bytes(edited_matrix))
        changed_results = self.cli("deliver", "initial", "--propose", "first", exit=3)
        self.assertEqual(yaml_data(matrix_path.read_bytes(), "matrix"), edited_matrix)
        self.assertNotEqual(ready["closure_confirmation_token"], changed_results["closure_confirmation_token"])
        stale = self.cli("deliver", "initial", "--propose", "first",
                         "--confirm-close", ready["closure_confirmation_token"], exit=3)
        self.assertIn("does not match", stale["error"])
        self.assertFalse((self.docs / "release" / "initial" / "release.yaml").exists())
        delivered = self.cli("deliver", "initial", "--propose", "first",
                             "--confirm-close", changed_results["closure_confirmation_token"])
        self.assertEqual(delivered["matrix"][1]["status"], "omitted")
        self.assertEqual(delivered["state"], "delivered")
        self.assertEqual(yaml_data(matrix_path.read_bytes(), "matrix"), edited_matrix)
        self.assertIsNotNone(git.blob(self.docs, git.resolve(self.docs, "HEAD"), delivered["archived_results"]))
        self.assertNotEqual(next(x for x in delivered["suites"] if x["repo"] == "server")["attempt"],
                            next(x for x in blocked["suites"] if x["repo"] == "server")["attempt"])
        self.assertTrue((self.docs / "release" / "initial" / "release.yaml").is_file())
        self.assertIn("service.py:1", (self.docs / "specs" / "CORE.md").read_text())
        self.assertEqual(self.show("CORE-001")[0]["spec_module"], "CORE")
        self.assertEqual(self.cli("resume", delivered["operation"])["commit"], delivered["commit"])
        self.assertEqual([role for role, _ in self.calls], ["plan-verifier", "implement", "implement"] * 2)

    def test_existing_partial_catalog_and_finding_review(self):
        self.cli("setup", "--manifest", self.manifest, "--confirm")
        (self.server / "legacy.py").write_text(SERVICE)
        pinned = git.commit(self.server, ["legacy.py"], "feat: establish existing behavior")
        content = SPEC.replace("- **Delta:** new\n", "").replace("API: Automated · Device: Manual", "API: Manual")
        content = content.replace("- **Statement:** A service responds with \"ready\".\n",
                                  f"- **Statement:** A service responds with \"ready\".\n"
                                  f"- **Evidence** (internal): server@{pinned} legacy.py:1 · status\n")
        spec = self.input("CORE.md", content)
        points = self.input("existing-points.yaml", {"points": [
            {"case": "CORE-001", "id": "availability", "mode": "manual", "platform": "API",
             "participants": ["server"], "steps": "Read status", "expected": "Ready"},
        ]})
        self.cli("specs", "CORE", "--file", spec, "--points", points, "--close")
        partial = self.input("OTHER.md", "# OTHER — Unfinished\n")
        self.cli("specs", "OTHER", "--file", partial)
        self.assertEqual(self.cli("status")["spec_modules"]["OTHER"]["state"], "draft")

        draft = self.input("delta_CORE.md", """# Increase coverage
## CORE
#### CORE-NEW-checked · Status can be checked
- **Delta:** new
- **Requirement:** CORE-R01
- **Type:** Success
- **Given** a deployed service
- **When** a caller checks availability
- **Then** the service responds ready
- **Verification:** API: Manual
""")
        agreement = {
            "title": "Check availability", "objective": "Add the second status observation",
            "tasks": [{"id": "T01", "title": "Check status", "repo": "server", "cases": ["CORE-NEW-checked"]},
                      {"id": "T01", "title": "Check client", "repo": "client", "cases": ["CORE-NEW-checked"]}],
            "points": [{"case": "CORE-NEW-checked", "id": "availability", "mode": "manual", "platform": "API",
                        "participants": ["server"], "steps": "Check status", "expected": "Ready"}],
        }
        agreement_file = self.input("proposal.yaml", agreement)
        first = self.cli("propose", "first", "--file", agreement_file, "--delta", draft, "--freeze")
        self.assertEqual(first["changes"], ["CORE-002"])
        second = self.cli("propose", "second", "--file", agreement_file, "--delta", draft, "--freeze")
        self.assertEqual(second["changes"], ["CORE-003"])
        plan = self.input("server-plan.yaml", {
            "phases": [{"id": "observation", "goal": "Check the output", "paths": ["legacy.py"]}],
            "verification_parts": [{"case": "CORE-002", "description": "Check the observation",
                                    "mode": "automated", "tests": [{"repo": "server", "suite": "default",
                                                                      "classname": "Service", "name": "test_part"}]}],
        })
        self.cli("plan", "first", "T01", "server", "--file", plan, "--close")
        finding = self.cli("finding", "first", "T01", "server", "--summary", "Existing name",
                           "--evidence", "legacy.py defines status", "--blocking")["finding"]
        result = self.cli("status", "--proposal", "first")
        self.assertTrue(result["tasks"][0]["blockers"])
        self.assertFalse(result["tasks"][1]["blockers"])
        agreement["tasks"][0]["cases"] = ["CORE-002"]
        agreement["tasks"][1]["cases"] = ["CORE-002"]
        agreement["points"][0]["case"] = "CORE-002"
        agreement["decisions"] = [{"finding": finding["id"], "decision": "deferred",
                                   "reason": "The existing name remains valid in this scope"}]
        self.input("proposal.yaml", agreement)
        revised = self.cli("propose", "review", "first", "--file", agreement_file, "--reason", "Review finding")
        self.assertNotEqual(first["revision"], revised["revision"])
        result = self.cli("status", "--proposal", "first")
        self.assertTrue(result["tasks"][0]["blockers"])
        self.assertEqual(result["findings"][0]["id"], finding["id"])
        self.assertEqual(self.calls[0][0], "spec-verifier")

    def test_two_proposals_share_one_regression_attempt(self):
        (self.server / "run_tests.py").write_text("""from pathlib import Path
from xml.etree import ElementTree as ET
root = ET.Element("testsuite")
for script in sorted(Path(".").glob("case_*.py")):
    result = {}
    exec(script.read_text(), result)
    assert result["works"]
    ET.SubElement(root, "testcase", classname="Service", name=script.stem)
ET.ElementTree(root).write("report.xml")
""")
        git.commit(self.server, ["run_tests.py"], "test: add runner")
        self.cli("setup", "--manifest", self.manifest, "--confirm")

        def agent(role, inputs, cwd):
            result = self.agent(role, inputs, cwd)
            if role == "implement" and inputs.get("action") != "assess_plan":
                ref = inputs["proposal"]
                result["files"] = [{"path": f"case_{ref}.py", "content": "works = True\n"}]
            return result

        for ref, module in (("alpha", "ALPHA"), ("beta", "BETA")):
            agreement = self.input(f"{ref}.yaml", {
                "title": f"Deliver {ref}", "objective": "Verify independent behaviors",
                "new_spec_modules": {module: ref},
                "tasks": [{"id": "T01", "title": ref, "repo": "server", "cases": [f"{module}-001"]}],
                "points": [{"case": f"{module}-001", "id": "check", "mode": "automated", "platform": "API",
                            "participants": ["server"], "steps": "Run the case", "expected": "It passes",
                            "tests": [{"repo": "server", "suite": "default", "classname": "Service",
                                       "name": f"case_{ref}"}]}],
            })
            delta = self.input(f"delta_{module}.md", SPEC.replace("CORE", module)
                               .replace("## 4. Functional requirements", f"## {module}")
                               .replace("API: Automated · Device: Manual", "API: Automated"))
            self.cli("propose", ref, "--file", agreement, "--delta", delta, "--freeze")
            plan = self.input(f"{ref}-plan.yaml", {
                "phases": [{"id": "verify", "goal": "Add the independent case", "paths": [f"case_{ref}.py"]}],
                "verification_parts": [{"case": f"{module}-001", "description": "Check the case", "mode": "automated",
                                        "tests": [{"repo": "server", "suite": "default", "classname": "Service",
                                                   "name": f"case_{ref}"}]}],
                "evidence": [{"requirement": f"{module}-R01", "path": f"case_{ref}.py", "line": 1}],
            })
            self.cli("plan", ref, "T01", "server", "--file", plan, "--close")
            with patch.object(self, "handler", agent):
                self.cli("implement", ref, "T01", "server")
        for ref in ("alpha", "beta"):
            request = self.cli("integrate", ref, "T01", "server", exit=3)
            self.cli("integrate", ref, "T01", "server", "--approve", request["approval"])
        preview = self.cli("deliver", "shared", "--propose", "alpha", "--propose", "beta", "--preview")
        ready = self.cli("deliver", "shared", "--propose", "alpha", "--propose", "beta",
                         "--confirm", preview["confirmation_token"], exit=3)
        released = self.cli("deliver", "shared", "--propose", "alpha", "--propose", "beta",
                            "--confirm-close", ready["closure_confirmation_token"])
        self.assertEqual(len(released["suites"]), 1)
        attempt = released["suites"][0]["attempt"]
        self.assertEqual([entry["attempts"] for entry in released["matrix"]], [[attempt], [attempt]])

    def test_plan_verifier_must_review_persisted_data(self):
        self.cli("setup", "--manifest", self.manifest, "--confirm")
        link = {"repo": "server", "suite": "default", "classname": "Service", "name": "test_CORE_001"}
        data = {"title": "Data review", "objective": "Check persisted data",
                "new_spec_modules": {"CORE": "Core"},
                "tasks": [{"id": "T01", "repo": "server", "title": "Work", "cases": ["CORE-001"]}],
                "points": [{"case": "CORE-001", "id": "api", "mode": "automated", "platform": "API",
                            "participants": ["server"], "steps": "Check", "expected": "Ready", "tests": [link]}]}
        agreement = self.input("data-review.yaml", data)
        delta = self.input("delta_CORE.md", SPEC.replace("API: Automated · Device: Manual", "API: Automated"))
        self.cli("propose", "data-review", "--file", agreement, "--delta", delta, "--freeze")
        plan = self.input("data-plan.yaml", {
            "phases": [{"id": "work", "goal": "Implement", "paths": ["service.py", "run_tests.py"]}],
            "verification_parts": [{"case": "CORE-001", "description": "Work", "mode": "automated",
                                    "tests": [link]}]})

        def verifier(review):
            def agent(role, inputs, cwd):
                result = self.agent(role, inputs, cwd)
                if role == "plan-verifier":
                    if review is None:
                        result.pop("review")
                    else:
                        result["review"] = review
                return result
            return agent

        examined = {"examined": ["plan", "proposal review", "pinned code"],
                    "evidence": ["Compared the phase paths with the request candidates"],
                    "conclusion": "Persisted-data coverage was reviewed."}
        with patch.object(self, "handler", verifier(None)):
            missing = self.cli("plan", "data-review", "T01", "server", "--file", plan, "--close", exit=3)
            self.assertIn("must record", missing["error"])
        with patch.object(self, "handler", verifier({**examined, "data_changes": ["service.py"]})):
            undeclared = self.cli("plan", "data-review", "T01", "server", "--file", plan, "--close", exit=3)
            self.assertIn("undeclared persisted-data", undeclared["error"])
        with patch.object(self, "handler", verifier({**examined, "data_changes": []})):
            planned = self.cli("plan", "data-review", "T01", "server", "--file", plan, "--close")
        self.assertEqual(planned["state"], "planned")

    def test_dependency_can_develop_before_ordered_integration(self):
        self.cli("setup", "--manifest", self.manifest, "--confirm")
        agreement = self.input("dependent.yaml", {
            "title": "Split case", "objective": "Deliver a case in two tasks", "new_spec_modules": {"CORE": "Core"},
            "tasks": [{"id": "T01", "repo": "server", "title": "First", "cases": ["CORE-001"]},
                      {"id": "T02", "repo": "server", "title": "Second", "cases": ["CORE-001"],
                       "depends_on": ["T01"]}],
            "points": [{"case": "CORE-001", "id": "api", "mode": "automated", "platform": "API",
                        "participants": ["server"], "steps": "Check", "expected": "Ready",
                        "tests": [{"repo": "server", "suite": "default", "classname": "Service",
                                   "name": "test_full"}]}],
        })
        delta = self.input("delta_CORE.md", SPEC.replace("## 4. Functional requirements", "## CORE")
                           .replace("API: Automated · Device: Manual", "API: Automated"))
        self.cli("propose", "split", "--file", agreement, "--delta", delta, "--freeze")
        def make_plan(task, paths):
            link = {"repo": "server", "suite": "default", "classname": "Service",
                    "name": "test_part" if task == "T01" else "test_extra"}
            return self.input(f"{task}.yaml", {"phases": [{"id": "work", "goal": "Implement", "paths": paths}],
                              "evidence": ([{"requirement": "CORE-R01", "path": "service.py", "line": 1}]
                                           if task == "T01" else []),
                              "verification_parts": [{"case": "CORE-001", "description": task,
                                                      "mode": "automated", "tests": [link]}]})
        first = make_plan("T01", ["service.py", "run_tests.py"])
        second = make_plan("T02", ["extra.py"])
        self.cli("plan", "split", "T02", "server", "--file", second, "--close", exit=3)
        first_plan = self.cli("plan", "split", "T01", "server", "--file", first, "--close")
        def agent(role, inputs, cwd):
            result = self.agent(role, inputs, cwd)
            if role == "implement" and inputs.get("action") != "assess_plan":
                if inputs["task"] == "T01":
                    runner = '''from pathlib import Path
extra = Path("extra.py").is_file()
full = "" if extra else "<failure/>"
other = '<testcase classname="Service" name="test_extra"/>' if extra else ""
Path("report.xml").write_text('<testsuite><testcase classname="Service" name="test_part"/><testcase classname="Service" name="test_full">' + full + '</testcase>' + other + '</testsuite>')
'''
                    result["files"] = [{"path": "service.py", "content": SERVICE},
                                       {"path": "run_tests.py", "content": runner}]
                else:
                    result["files"] = [{"path": "extra.py", "content": "extra = True\n"}]
            return result
        with patch.object(self, "handler", agent):
            self.cli("implement", "split", "T01", "server")
            first_attempts = list((self.state / "attempts").glob("**/index.json"))
            results = [test for path in first_attempts for attempt in json.loads(path.read_text())
                       for test in attempt["tests"]]
            self.assertTrue(any(test["name"] == "test_full" and test["status"] == "failed" for test in results))
            self.cli("plan", "split", "T02", "server", "--file", second, "--close")
            self.cli("implement", "split", "T02", "server")
        self.cli("integrate", "split", "T02", "server", exit=3)
        first_tree = Path(first_plan["worktree"])
        original = git.resolve(first_tree, "HEAD")
        integration_before = git.resolve(self.server, "HEAD")
        git.run(first_tree, "merge", "--ff-only", "dsdd/split/T02")
        not_approved = self.cli("integrate", "split", "T01", "server", exit=3)
        self.assertIn("unapproved task history", not_approved["error"])
        self.assertEqual(git.resolve(self.server, "HEAD"), integration_before)
        git.run(first_tree, "reset", "--hard", original)
        git.run(self.server, "merge", "--no-ff", "--no-edit", "dsdd/split/T01")
        status = self.cli("status", "--proposal", "split", "--task", "T01", "--repo", "server")
        self.assertEqual(status["tasks"][0]["state"], "implemented")
        blocked = self.cli("integrate", "split", "T02", "server", exit=3)
        self.assertIn("must be integrated", blocked["error"])
        approval = self.cli("integrate", "split", "T01", "server", exit=3)["approval"]
        self.cli("integrate", "split", "T01", "server", "--approve", approval)
        self.cli("deliver", "split-release", "--propose", "split", "--preview", exit=3)
        approval = self.cli("integrate", "split", "T02", "server", exit=3)["approval"]
        self.cli("integrate", "split", "T02", "server", "--approve", approval)
        preview = self.cli("deliver", "split-release", "--propose", "split", "--preview")
        ready = self.cli("deliver", "split-release", "--propose", "split", "--confirm", preview["confirmation_token"], exit=3)
        delivered = self.cli("deliver", "split-release", "--propose", "split", "--confirm-close", ready["closure_confirmation_token"])
        self.assertEqual(delivered["matrix"][0]["status"], "passed")

    def test_new_product_shared_contract_and_finding_review(self):
        manifest = yaml_data(self.manifest.read_bytes(), "manifest")
        manifest["repos"][2]["suites"] = SUITES["suites"]
        self.manifest.write_bytes(yaml_bytes(manifest))
        self.cli("setup", "--manifest", self.manifest, "--confirm")
        contract = self.docs / "contracts" / "health.txt"
        contract.parent.mkdir()
        contract.write_text("ready\n")
        git.commit(self.docs, ["contracts/health.txt"], "define shared contract")
        links = [{"repo": repo, "suite": "default", "classname": "Contract", "name": "test_shared"}
                 for repo in ("server", "client")]
        agreement_data = {"title": "Shared readiness", "objective": "Deliver a shared contract",
                          "new_spec_modules": {"CORE": "Core"},
                          "tasks": [{"id": "T01", "repo": repo, "title": repo, "cases": ["CORE-001"]}
                                    for repo in ("server", "client")],
                          "contracts": {"health": {"path": "health.txt"}},
                          "points": [{"case": "CORE-001", "id": "shared", "mode": "automated", "platform": "API",
                                      "participants": ["server", "client"], "contract": "health", "tests": links,
                                      "steps": "Check contract", "expected": "Ready"}]}
        agreement = self.input("shared.yaml", agreement_data)
        delta = self.input("delta_CORE.md", SPEC.replace("## 4. Functional requirements", "## CORE")
                           .replace("API: Automated · Device: Manual", "API: Automated"))
        self.cli("propose", "shared-contract", "--file", agreement, "--delta", delta, "--freeze")
        for repo, link in zip(("server", "client"), links):
            plan = self.input(f"{repo}-shared-plan.yaml", {
                "phases": [{"id": "work", "goal": "Implement contract", "paths": ["run_tests.py", f"{repo}.py"]}],
                "verification_parts": [{"case": "CORE-001", "description": "Check local contract behavior",
                                        "mode": "automated", "tests": [link]}],
                "evidence": [{"requirement": "CORE-R01", "path": f"{repo}.py", "line": 1}]})
            self.cli("plan", "shared-contract", "T01", repo, "--file", plan, "--close")
        finding = self.cli("finding", "shared-contract", "T01", "server", "--summary", "Contract detail",
                           "--evidence", "Shared status is ready", "--blocking")["finding"]
        agreement_data["decisions"] = [{"finding": finding["id"], "decision": "deferred", "reason": "No scope change"}]
        self.input("shared.yaml", agreement_data)
        self.cli("propose", "review", "shared-contract", "--file", agreement, "--reason", "Review finding")
        deferred = self.cli("implement", "shared-contract", "T01", "server", exit=3)
        self.assertIn(finding["id"], deferred["error"])
        agreement_data["decisions"][0].update(decision="resolved", reason="Contract detail resolved")
        self.input("shared.yaml", agreement_data)
        self.cli("propose", "review", "shared-contract", "--file", agreement, "--reason", "Resolve finding")
        altered_lock = {}
        def agent(role, inputs, cwd):
            result = self.agent(role, inputs, cwd)
            if role == "implement" and inputs.get("action") != "assess_plan":
                repo = inputs["repo"]
                if repo == "server" and not altered_lock:
                    lock = cwd / "contracts.lock"
                    altered_lock.update(path=lock, original=lock.read_bytes())
                    lock.write_text("local user changes\n")
                code = 'def check(value):\n    return value == "ready"\n'
                runner = f'''from pathlib import Path
from {repo} import check
contract = Path("contracts/health.txt").read_text().strip()
assert check(contract)
Path("report.xml").write_text('<testsuite><testcase classname="Contract" name="test_shared"/></testsuite>')
'''
                result["files"] = [{"path": "run_tests.py", "content": runner},
                                   {"path": f"{repo}.py", "content": code}]
            return result
        for repo in ("server", "client"):
            with patch.object(self, "handler", agent):
                if repo == "server":
                    blocked = self.cli("implement", "shared-contract", "T01", repo, exit=3)
                    self.assertIn("Synchronized contract has local changes", blocked["error"])
                    self.assertEqual(altered_lock["path"].read_text(), "local user changes\n")
                    altered_lock["path"].write_bytes(altered_lock["original"])
                    self.cli("resume", blocked["operation"])
                else:
                    self.cli("implement", "shared-contract", "T01", repo)
            approval = self.cli("integrate", "shared-contract", "T01", repo, exit=3)["approval"]
            if repo == "server":
                revised = yaml_data((self.docs / "product.yaml").read_bytes(), "product.yaml")
                revised["actor"] = "New owner"
                update = self.input("updated-manifest.yaml", revised)
                presented = self.cli("setup", "--manifest", update, "--preview-update")
                self.cli("setup", "--manifest", update, "--update", "--expected", presented["specs_sha"],
                         "--update-token", presented["update_token"], "--confirm")
                self.cli("integrate", "shared-contract", "T01", repo, "--approve", approval, exit=3)
                approval = self.cli("integrate", "shared-contract", "T01", repo, exit=3)["approval"]
            self.cli("integrate", "shared-contract", "T01", repo, "--approve", approval)
            path = self.server if repo == "server" else self.client
            with git.isolated(path, git.resolve(path, "HEAD"), self.home / "contract-checkouts") as checkout:
                (checkout / "contracts" / "health.txt").write_text("incompatible\n")
                incompatible = subprocess.run([sys.executable, "run_tests.py"], cwd=checkout, capture_output=True)
                self.assertNotEqual(incompatible.returncode, 0)
        preview = self.cli("deliver", "contract-release", "--propose", "shared-contract", "--preview")
        ready = self.cli("deliver", "contract-release", "--propose", "shared-contract",
                         "--confirm", preview["confirmation_token"], exit=3)
        result = self.cli("deliver", "contract-release", "--propose", "shared-contract",
                          "--confirm-close", ready["closure_confirmation_token"])
        self.assertEqual(result["state"], "delivered")
        self.assertEqual(len(result["suites"]), 2)
        self.assertEqual(result["matrix"][0]["status"], "passed")

    def test_implementation_records_started_work_before_the_agent_runs(self):
        self.cli("setup", "--manifest", self.manifest, "--confirm")
        agreement = self.input("started.yaml", {"title": "Started", "objective": "Record started work",
            "new_spec_modules": {"CORE": "Core"},
            "tasks": [{"id": "T01", "repo": "server", "title": "Code", "cases": ["CORE-001"]}],
            "points": [{"case": "CORE-001", "id": "api", "mode": "automated", "platform": "API",
                        "participants": ["server"], "steps": "Check", "expected": "Ready",
                        "tests": [{"repo": "server", "suite": "default", "classname": "Service",
                                   "name": "test_CORE_001"}]}]})
        delta = self.input("delta_CORE.md", SPEC.replace("## 4. Functional requirements", "## CORE")
                           .replace("API: Automated · Device: Manual", "API: Automated"))
        self.cli("propose", "started", "--file", agreement, "--delta", delta, "--freeze")
        plan = self.input("started-plan.yaml", {
            "phases": [{"id": "work", "goal": "Implement", "paths": ["service.py", "run_tests.py"]}],
            "evidence": [{"requirement": "CORE-R01", "path": "service.py", "line": 1}],
            "verification_parts": [{"case": "CORE-001", "description": "Check", "mode": "automated",
                                    "tests": [{"repo": "server", "suite": "default", "classname": "Service",
                                               "name": "test_CORE_001"}]}]})
        self.cli("plan", "started", "T01", "server", "--file", plan, "--close")
        observed = []
        def agent(role, inputs, cwd):
            if role == "implement" and inputs.get("action") != "assess_plan":
                path = Path(cwd) / "docs/plans/started/T01/plan.yaml"
                observed.append((inputs["plan"]["state"], yaml_data(path.read_bytes(), str(path))["state"]))
                result = self.agent(role, inputs, cwd)
                result["findings"] = ["Stop before writing code"]
                return result
            return self.agent(role, inputs, cwd)
        with patch.object(self, "handler", agent):
            blocked = self.cli("implement", "started", "T01", "server", exit=3)
        self.assertIn("Resolve implementation findings", blocked["error"])
        self.assertEqual(observed, [("implementing", "implementing")])
        product = workspace.discover(self.docs, Store(self.state), explicit=self.docs)
        proposal = proposals.frozen(product, "started")
        record = state_at(proposal, product.repos["server"], "T01",
                          git.resolve(self.server, proposals.task_ref("started", "T01")))
        self.assertEqual(record["state"], "implementing")

    def test_implementation_pins_configuration_and_new_verification_adopts_changes(self):
        self.cli("setup", "--manifest", self.manifest, "--confirm")
        agreement = self.input("pinned.yaml", {"title": "Pinned", "objective": "Pin configuration",
            "new_spec_modules": {"CORE": "Core"},
            "tasks": [{"id": "T01", "repo": "server", "title": "Code", "cases": ["CORE-001"]}],
            "points": [{"case": "CORE-001", "id": "api", "mode": "automated", "platform": "API",
                        "participants": ["server"], "steps": "Check", "expected": "Ready",
                        "tests": [{"repo": "server", "suite": "default", "classname": "Service",
                                   "name": "test_CORE_001"}]}]})
        delta = self.input("delta_CORE.md", SPEC.replace("## 4. Functional requirements", "## CORE")
                           .replace("API: Automated · Device: Manual", "API: Automated"))
        self.cli("propose", "pinned", "--file", agreement, "--delta", delta, "--freeze")
        plan = self.input("pinned-plan.yaml", {"phases": [{"id": "work", "goal": "Implement", "paths": ["service.py", "run_tests.py"]}],
            "evidence": [{"requirement": "CORE-R01", "path": "service.py", "line": 1}],
            "verification_parts": [{"case": "CORE-001", "description": "Check", "mode": "automated",
                                    "tests": [{"repo": "server", "suite": "default", "classname": "Service",
                                               "name": "test_CORE_001"}]}]})
        self.cli("plan", "pinned", "T01", "server", "--file", plan, "--close")
        original = (self.docs / "product.yaml").read_bytes()
        pinned_sha = git.resolve(self.docs, "HEAD")
        def agent(role, inputs, cwd):
            result = self.agent(role, inputs, cwd)
            if role == "implement" and inputs.get("action") != "assess_plan":
                modified = yaml_data(original, "product.yaml")
                modified["repos"][1]["suites"]["default"]["command"] = [sys.executable, "-c", "raise SystemExit(2)"]
                (self.docs / "product.yaml").write_bytes(yaml_bytes(modified))
                git.commit(self.docs, ["product.yaml"], "change suite during implementation")
            return result
        with patch.object(self, "handler", agent):
            implemented = self.cli("implement", "pinned", "T01", "server")
        product = workspace.discover(self.docs, Store(self.state), explicit=self.docs)
        proposal = proposals.frozen(product, "pinned")
        record = state_at(proposal, product.repos["server"], "T01", implemented["commit"])
        self.assertEqual(record["local_attempts"][0]["specs_sha"], pinned_sha)
        old_attempt = record["local_attempts"][0]["attempt"]
        failed = self.cli("implement", "pinned", "T01", "server", "--new-verification", exit=3)
        self.assertIn("Local verification", failed["error"])
        (self.docs / "product.yaml").write_bytes(original)
        git.commit(self.docs, ["product.yaml"], "restore suite")
        checked = self.cli("implement", "pinned", "T01", "server", "--new-verification")
        record = state_at(proposal, product.repos["server"], "T01", checked["commit"])
        self.assertEqual(record["local_attempts"][0]["attempt"], old_attempt)
        self.assertEqual(record["local_attempts"][0]["specs_sha"], pinned_sha)
        report = self.state / record["local_attempts"][0]["artifact_dir"] / "junit-0.xml"
        original_report = report.read_bytes()
        report.write_text("<testsuite/>")
        invalid = self.cli("integrate", "pinned", "T01", "server", exit=3)
        self.assertIn("missing, incomplete, or altered", invalid["error"])
        report.write_bytes(original_report)
        git.run(self.server, "merge", "--no-ff", "--no-edit", "dsdd/pinned/T01")
        blocked = self.cli("deliver", "unapproved", "--propose", "pinned", "--preview", exit=3)
        self.assertIn("no applicable integration approval", blocked["error"])
        approval = self.cli("integrate", "pinned", "T01", "server", exit=3)["approval"]
        self.cli("integrate", "pinned", "T01", "server", "--approve", approval)
        report.unlink()
        invalid = self.cli("deliver", "unapproved", "--propose", "pinned", "--preview", exit=3)
        self.assertIn("missing, incomplete, or altered", invalid["error"])
        report.write_bytes(original_report)
        preview = self.cli("deliver", "unapproved", "--propose", "pinned", "--preview")
        self.assertEqual(preview["state"], "preview")
        ready = self.cli("deliver", "unapproved", "--propose", "pinned",
                         "--confirm", preview["confirmation_token"], exit=3)
        original_stage = deliver._stage
        def alter_evidence_after_staging(*args, **kwargs):
            sha = original_stage(*args, **kwargs)
            report.write_text("<testsuite/>")
            return sha
        specs_before = git.resolve(self.docs, "HEAD")
        with patch.object(deliver, "_stage", alter_evidence_after_staging):
            blocked = self.cli("deliver", "unapproved", "--propose", "pinned",
                               "--confirm-close", ready["closure_confirmation_token"], exit=3)
        self.assertIn("missing, incomplete, or altered", blocked["error"])
        self.assertEqual(git.resolve(self.docs, "HEAD"), specs_before)
        report.write_bytes(original_report)
        suite_reports = list((self.state / "attempts" / f"{product.key}-unapproved").glob("*/*/junit-0.xml"))
        self.assertEqual(len(suite_reports), 1)
        delivery_report = suite_reports[0]
        original_delivery_report = delivery_report.read_bytes()
        def alter_delivery_after_staging(*args, **kwargs):
            sha = original_stage(*args, **kwargs)
            delivery_report.write_text("<testsuite/>")
            return sha
        with patch.object(deliver, "_stage", alter_delivery_after_staging):
            blocked = self.cli("deliver", "unapproved", "--propose", "pinned", exit=3)
        self.assertIn("Delivery evidence changed", blocked["error"])
        self.assertEqual(git.resolve(self.docs, "HEAD"), specs_before)
        delivery_report.write_bytes(original_delivery_report)
        manifest = yaml_data((self.docs / "product.yaml").read_bytes(), "product.yaml")
        manifest["actor"] = "New owner"
        updated = self.input("recovery-manifest.yaml", manifest)
        update_preview = self.cli("setup", "--manifest", updated, "--preview-update")
        self.cli("setup", "--manifest", updated, "--update", "--expected", update_preview["specs_sha"],
                 "--update-token", update_preview["update_token"], "--confirm")
        resumed = self.cli("resume", blocked["operation"], exit=3)
        self.assertTrue(any("requires explicit confirmation" in item for item in resumed["blockers"]))
        current = self.cli("deliver", "unapproved", "--propose", "pinned", "--preview")
        ready = self.cli("deliver", "unapproved", "--propose", "pinned", "--confirm", current["confirmation_token"], exit=3)
        result = self.cli("deliver", "unapproved", "--propose", "pinned", "--confirm-close", ready["closure_confirmation_token"])
        self.assertEqual(result["state"], "delivered")
        self.assertEqual(self.cli("resume", result["operation"])["commit"], result["commit"])

    def single_task_delivery(self, ref):
        self.cli("setup", "--manifest", self.manifest, "--confirm")
        link = {"repo": "server", "suite": "default", "classname": "Service", "name": "test_CORE_001"}
        agreement = self.input(f"{ref}.yaml", {
            "title": "Recoverable delivery", "objective": "Publish after an interruption",
            "new_spec_modules": {"CORE": "Core"},
            "tasks": [{"id": "T01", "repo": "server", "title": "Code", "cases": ["CORE-001"]}],
            "points": [{"case": "CORE-001", "id": "api", "mode": "automated", "platform": "API",
                        "participants": ["server"], "steps": "Check", "expected": "Ready", "tests": [link]}]})
        delta = self.input("delta_CORE.md", SPEC.replace("## 4. Functional requirements", "## CORE")
                           .replace("API: Automated · Device: Manual", "API: Automated"))
        self.cli("propose", ref, "--file", agreement, "--delta", delta, "--freeze")
        plan = self.input(f"{ref}-plan.yaml", {
            "phases": [{"id": "work", "goal": "Implement", "paths": ["service.py", "run_tests.py"]}],
            "evidence": [{"requirement": "CORE-R01", "path": "service.py", "line": 1}],
            "verification_parts": [{"case": "CORE-001", "description": "Check", "mode": "automated",
                                    "tests": [link]}]})
        self.cli("plan", ref, "T01", "server", "--file", plan, "--close")
        self.cli("implement", ref, "T01", "server")
        token = self.cli("integrate", ref, "T01", "server", exit=3)["approval"]
        self.cli("integrate", ref, "T01", "server", "--approve", token)
        return self.cli("deliver", f"{ref}-release", "--propose", ref, "--preview")

    def manual_task_delivery(self, ref):
        self.cli("setup", "--manifest", self.manifest, "--confirm")
        link = {"repo": "server", "suite": "default", "classname": "Service", "name": "test_CORE_001"}
        agreement = self.input(f"{ref}.yaml", {
            "title": "Reconciliation delivery", "objective": "Verify matrix generations",
            "new_spec_modules": {"CORE": "Core"},
            "tasks": [{"id": "T01", "repo": "server", "title": "Code", "cases": ["CORE-001"]}],
            "points": [
                {"case": "CORE-001", "id": "api", "mode": "automated", "platform": "API",
                 "participants": ["server"], "steps": "Check", "expected": "Ready", "tests": [link]},
                {"case": "CORE-001", "id": "device", "mode": "manual", "platform": "Device",
                 "participants": ["client"], "steps": "Open client", "expected": "Shows ready"},
                {"case": "CORE-001", "id": "ops", "mode": "manual", "platform": "Device",
                 "participants": ["server"], "steps": "Inspect server", "expected": "Ready"},
            ]})
        delta = self.input("delta_CORE.md", SPEC.replace("## 4. Functional requirements", "## CORE"))
        self.cli("propose", ref, "--file", agreement, "--delta", delta, "--freeze")
        plan = self.input(f"{ref}-plan.yaml", {
            "phases": [{"id": "work", "goal": "Implement", "paths": ["service.py", "run_tests.py"]}],
            "evidence": [{"requirement": "CORE-R01", "path": "service.py", "line": 1}],
            "verification_parts": [{"case": "CORE-001", "description": "Check", "mode": "automated",
                                    "tests": [link]}]})
        self.cli("plan", ref, "T01", "server", "--file", plan, "--close")
        self.cli("implement", ref, "T01", "server")
        token = self.cli("integrate", ref, "T01", "server", exit=3)["approval"]
        self.cli("integrate", ref, "T01", "server", "--approve", token)
        return self.cli("deliver", f"{ref}-release", "--propose", ref, "--preview")

    def test_delivery_resumes_after_interruption_and_concurrent_specs_advance(self):
        preview = self.single_task_delivery("recover")
        before = git.resolve(self.docs, "HEAD")
        ready = self.cli("deliver", "recover-release", "--propose", "recover",
                         "--confirm", preview["confirmation_token"], exit=3)
        original = deliver.git.publish
        interrupted = []
        def interrupt_before_publish(*args, **kwargs):
            if not interrupted:
                interrupted.append(True)
                raise KeyboardInterrupt
            return original(*args, **kwargs)
        with patch.object(deliver.git, "publish", interrupt_before_publish):
            blocked = self.cli("deliver", "recover-release", "--propose", "recover",
                               "--confirm-close", ready["closure_confirmation_token"], exit=3)
        self.assertEqual(blocked["error"], "Operation interrupted")
        self.assertEqual(git.resolve(self.docs, "HEAD"), before)
        (self.docs / "local-note.txt").write_text("uncommitted local work\n")
        (self.docs / "notes.md").write_text("concurrent specs advance\n")
        advanced = git.commit(self.docs, ["notes.md"], "docs: concurrent unrelated update")
        result = self.cli("resume", blocked["operation"])
        self.assertEqual(result["state"], "delivered")
        self.assertEqual(result["configuration_specs_sha"], advanced)
        self.assertEqual((self.docs / "local-note.txt").read_text(), "uncommitted local work\n")
        self.assertTrue((self.docs / "release" / "recover-release" / "release.yaml").is_file())
        published = git.resolve(self.docs, "HEAD")
        self.assertNotEqual(published, advanced)
        self.assertEqual(self.cli("resume", blocked["operation"])["commit"], result["commit"])
        self.assertEqual(git.resolve(self.docs, "HEAD"), published)

    def test_external_matrix_edit_during_automatic_results_blocks_without_loss(self):
        preview = self.single_task_delivery("matrix-race")
        target = self.docs / "release/matrix-race-release/matrix.yaml"
        original = deliver._records
        edited = []
        def edit_after_execution(*args, **kwargs):
            result = original(*args, **kwargs)
            if kwargs.get("run") and not edited:
                subprocess.run([sys.executable, "-c",
                                "import pathlib,sys; p=pathlib.Path(sys.argv[1]); "
                                "p.write_bytes(p.read_bytes()+b'\\n# external edit\\n')",
                                str(target)], check=True)
                edited.append(target.read_bytes())
            return result
        with patch.object(deliver, "_records", side_effect=edit_after_execution):
            result = self.cli("deliver", "matrix-race-release", "--propose", "matrix-race",
                              "--confirm", preview["confirmation_token"], exit=3)
        self.assertIn("Matrix changed", result["error"])
        self.assertEqual(target.read_bytes(), edited[0])
        self.assertFalse((target.parent / "release.yaml").exists())

    def test_candidate_change_generates_matrix_and_invalidates_confirmations(self):
        preview = self.manual_task_delivery("recon")
        ready = self.cli("deliver", "recon-release", "--propose", "recon",
                         "--confirm", preview["confirmation_token"], exit=3)
        old = self.docs / ready["editable_matrix"]
        old_raw = old.read_bytes()
        document = yaml_data(old_raw, "matrix")
        for row in document["rows"]:
            for point in row["points"]:
                if point["mode"] == "manual":
                    point["manual"] = {"result": "passed", "reason": None}
        edited = yaml_bytes(document)
        old.write_bytes(edited)

        # The server candidate changes before the pending manual edits are recorded.
        (self.server / "extra.txt").write_text("extra\n")
        git.commit(self.server, ["extra.txt"], "chore: advance candidate")
        new_preview = self.cli("deliver", "recon-release", "--propose", "recon", "--preview")
        self.assertNotEqual(new_preview["confirmation_token"], preview["confirmation_token"])
        self.assertTrue(new_preview["confirmation_required"])

        stale_selection = self.cli("deliver", "recon-release", "--propose", "recon",
                                   "--confirm", preview["confirmation_token"], exit=3)
        self.assertIn("does not match", stale_selection["error"])
        stale_closure = self.cli("deliver", "recon-release", "--propose", "recon",
                                 "--confirm-close", ready["closure_confirmation_token"], exit=3)
        self.assertIn("does not match", stale_closure["error"])
        combined = self.cli("deliver", "recon-release", "--propose", "recon",
                            "--confirm", new_preview["confirmation_token"],
                            "--confirm-close", ready["closure_confirmation_token"], exit=2)
        self.assertIn("separate action", combined["error"])

        result = self.cli("deliver", "recon-release", "--propose", "recon",
                          "--confirm", new_preview["confirmation_token"], exit=3)
        self.assertEqual(result["state"], "blocked")
        self.assertNotEqual(result["editable_matrix"], ready["editable_matrix"])
        self.assertEqual(old.read_bytes(), edited)
        self.assertEqual({(entry["platform"], entry["point"]): entry["status"]
                          for entry in result["matrix"]},
                         {("API", "api"): "passed", ("Device", "device"): "passed",
                          ("Device", "ops"): "pending"})
        self.assertTrue(result["closure_confirmation_required"])
        state_path = next((self.state / "delivery").glob("*/matrix-inputs.json"))
        state = json.loads(state_path.read_text())
        self.assertEqual(state["active_matrix"], result["editable_matrix"])
        self.assertEqual([entry["path"] for entry in state["retired_matrices"]],
                         [ready["editable_matrix"]])
        manual_path = next((self.state / "manual").glob("*.json"))
        signatures = {entry["point"]: entry["signature"]
                      for entry in json.loads(manual_path.read_text())["manual"]}
        self.assertEqual(set(signatures), {"CORE-001/device", "CORE-001/ops"})

        # Complete the new generation, then edit the retired matrix during close.
        current = self.docs / result["editable_matrix"]
        current_raw = current.read_bytes()
        new_document = yaml_data(current_raw, "matrix")
        for row in new_document["rows"]:
            for point in row["points"]:
                if point["mode"] == "manual":
                    point["manual"] = {"result": "passed", "reason": None}
        completed = yaml_bytes(new_document)
        current.write_bytes(completed)
        closable = self.cli("deliver", "recon-release", "--propose", "recon", exit=3)
        self.assertEqual(closable["blockers"],
                         ["Delivery closure requires explicit confirmation of the presented results"])
        edited_retired = []
        original_stage = deliver._stage
        def edit_retired_near_publication(*args, **kwargs):
            sha = original_stage(*args, **kwargs)
            subprocess.run([sys.executable, "-c",
                            "import pathlib,sys; p=pathlib.Path(sys.argv[1]); "
                            "p.write_bytes(p.read_bytes()+b'\\n# retired late edit\\n')",
                            str(old)], check=True)
            edited_retired.append(old.read_bytes())
            return sha
        with patch.object(deliver, "_stage", side_effect=edit_retired_near_publication):
            blocked = self.cli("deliver", "recon-release", "--propose", "recon",
                               "--confirm-close", closable["closure_confirmation_token"], exit=3)
        self.assertIn("previous matrix changed", blocked["error"])
        self.assertEqual(old.read_bytes(), edited_retired[0])
        self.assertEqual(current.read_bytes(), completed)
        self.assertFalse((current.parent / "release.yaml").exists())

    def test_external_matrix_edit_near_publication_blocks_without_loss(self):
        preview = self.single_task_delivery("near")
        target = self.docs / "release/near-release/matrix.yaml"
        ready = self.cli("deliver", "near-release", "--propose", "near",
                         "--confirm", preview["confirmation_token"], exit=3)
        self.assertTrue(target.is_file())
        edited = []
        original_stage = deliver._stage
        def edit_near_publication(*args, **kwargs):
            sha = original_stage(*args, **kwargs)
            subprocess.run([sys.executable, "-c",
                            "import pathlib,sys; p=pathlib.Path(sys.argv[1]); "
                            "p.write_bytes(p.read_bytes()+b'\\n# near publication\\n')",
                            str(target)], check=True)
            edited.append(target.read_bytes())
            return sha
        with patch.object(deliver, "_stage", side_effect=edit_near_publication):
            blocked = self.cli("deliver", "near-release", "--propose", "near",
                               "--confirm-close", ready["closure_confirmation_token"], exit=3)
        self.assertIn("Matrix changed during delivery", blocked["error"])
        self.assertEqual(target.read_bytes(), edited[0])
        self.assertFalse((target.parent / "release.yaml").exists())

    def test_delivery_recognizes_publication_after_interruption(self):
        preview = self.single_task_delivery("published")
        ready = self.cli("deliver", "published-release", "--propose", "published",
                         "--confirm", preview["confirmation_token"], exit=3)
        original = deliver.git.publish
        interrupted = []
        def interrupt_after_publish(*args, **kwargs):
            result = original(*args, **kwargs)
            if not interrupted:
                interrupted.append(True)
                raise KeyboardInterrupt
            return result
        with patch.object(deliver.git, "publish", interrupt_after_publish):
            blocked = self.cli("deliver", "published-release", "--propose", "published",
                               "--confirm-close", ready["closure_confirmation_token"], exit=3)
        published = git.resolve(self.docs, "HEAD")
        self.assertEqual(blocked["error"], "Operation interrupted")
        self.assertTrue((self.docs / "release" / "published-release" / "release.yaml").is_file())
        resumed = self.cli("resume", blocked["operation"])
        self.assertEqual(resumed["state"], "delivered")
        self.assertEqual(git.resolve(self.docs, "HEAD"), published)
        self.assertEqual(self.cli("resume", blocked["operation"])["state"], "delivered")
        self.assertEqual(git.resolve(self.docs, "HEAD"), published)

    def test_delivery_rejects_a_task_without_its_own_integration_approval(self):
        self.cli("setup", "--manifest", self.manifest, "--confirm")
        link = {"repo": "server", "suite": "default", "classname": "Service", "name": "test_CORE_001"}
        agreement = self.input("approval.yaml", {
            "title": "Approve each task", "objective": "Publish only approved task work",
            "new_spec_modules": {"CORE": "Core"},
            "tasks": [{"id": "T01", "repo": "server", "title": "First", "cases": ["CORE-001"]},
                      {"id": "T02", "repo": "server", "title": "Second", "cases": ["CORE-001"]}],
            "points": [{"case": "CORE-001", "id": "api", "mode": "automated", "platform": "API",
                        "participants": ["server"], "steps": "Check", "expected": "Ready", "tests": [link]}]})
        delta = self.input("delta_CORE.md", SPEC.replace("## 4. Functional requirements", "## CORE")
                           .replace("API: Automated · Device: Manual", "API: Automated"))
        self.cli("propose", "approval", "--file", agreement, "--delta", delta, "--freeze")
        for task in ("T01", "T02"):
            plan = self.input(f"{task}-approval-plan.yaml", {
                "phases": [{"id": "work", "goal": "Implement", "paths": ["service.py", "run_tests.py"]}],
                "verification_parts": [{"case": "CORE-001", "description": "Check", "mode": "automated",
                                        "tests": [link]}]})
            self.cli("plan", "approval", task, "server", "--file", plan, "--close")
            self.cli("implement", "approval", task, "server")
        token = self.cli("integrate", "approval", "T01", "server", exit=3)["approval"]
        self.cli("integrate", "approval", "T01", "server", "--approve", token)
        git.run(self.server, "merge", "--no-ff", "--no-edit", "dsdd/approval/T02")
        blocked = self.cli("deliver", "approval-release", "--propose", "approval", "--preview", exit=3)
        self.assertIn("no applicable integration approval for approval/T02", blocked["error"])
        token = self.cli("integrate", "approval", "T02", "server", exit=3)["approval"]
        self.cli("integrate", "approval", "T02", "server", "--approve", token)
        self.assertEqual(self.cli("deliver", "approval-release", "--propose", "approval",
                                  "--preview")["state"], "preview")

    def test_review_incorporates_new_dependency_and_preserves_task_work(self):
        self.cli("setup", "--manifest", self.manifest, "--confirm")
        link = {"repo": "server", "suite": "default", "classname": "Service", "name": "test_CORE_001"}
        data = {"title": "Review", "objective": "Preserve work", "new_spec_modules": {"CORE": "Core"},
                "tasks": [{"id": "T01", "repo": "server", "title": "Base", "cases": ["CORE-001"]},
                          {"id": "T02", "repo": "server", "title": "Dependent", "cases": ["CORE-001"],
                           "depends_on": ["T01"]}],
                "points": [{"case": "CORE-001", "id": "api", "mode": "automated", "platform": "API",
                            "participants": ["server"], "steps": "Check", "expected": "Ready", "tests": [link]}]}
        agreement = self.input("review.yaml", data)
        delta = self.input("delta_CORE.md", SPEC.replace("## 4. Functional requirements", "## CORE")
                           .replace("API: Automated · Device: Manual", "API: Automated"))
        self.cli("propose", "review-work", "--file", agreement, "--delta", delta, "--freeze")
        def plan(task, phases):
            return self.input(f"{task}-review-plan.yaml", {"phases": phases,
                "verification_parts": [{"case": "CORE-001", "description": task, "mode": "automated", "tests": [link]}]})
        first = plan("T01", [{"id": "base", "goal": "Base", "paths": ["service.py", "run_tests.py"]}])
        second = plan("T02", [{"id": "one", "goal": "Keep work", "paths": ["progress.py"]},
                              {"id": "two", "goal": "Finish", "paths": ["finish.py"]}])
        third = plan("T03", [{"id": "fix", "goal": "Fix", "paths": ["fix.py"]}])
        self.cli("plan", "review-work", "T01", "server", "--file", first, "--close")
        implemented = self.cli("implement", "review-work", "T01", "server")["commit"]
        planned = self.cli("plan", "review-work", "T02", "server", "--file", second, "--close")
        def agent(role, inputs, cwd):
            result = self.agent(role, inputs, cwd)
            if role == "implement" and inputs.get("action") != "assess_plan":
                if inputs["task"] == "T03":
                    result["files"] = [{"path": "fix.py", "content": "fixed = True\n"}]
                elif inputs["phases"] == ["one"]:
                    result["files"] = [{"path": "progress.py", "content": "preserved = True\n"}]
                else:
                    result["files"] = [{"path": "finish.py", "content": "finished = True\n"}]
            return result
        with patch.object(self, "handler", agent):
            discarded = self.cli("implement", "review-work", "T02", "server", "--phase", "one")["commit"]
            finding = self.cli("finding", "review-work", "T02", "server", "--summary", "Dependency fix",
                               "--evidence", "A correction is needed", "--blocking", "--phase", "two")["finding"]
            data["tasks"][1]["depends_on"] = ["T01", "T03"]
            data["tasks"].append({"id": "T03", "repo": "server", "title": "Fix", "cases": ["CORE-001"],
                                  "depends_on": ["T01"]})
            data["decisions"] = [{"finding": finding["id"], "decision": "deferred", "reason": "Fix in T03"}]
            self.input("review.yaml", data)
            self.cli("propose", "review", "review-work", "--file", agreement, "--reason", "Add T03")
            self.cli("plan", "review-work", "T03", "server", "--file", third, "--close")
            self.cli("implement", "review-work", "T03", "server")
            data["decisions"][0].update(decision="resolved", reason="Fix implemented in T03")
            self.input("review.yaml", data)
            self.cli("propose", "review", "review-work", "--file", agreement, "--reason", "Resolve finding")
            self.cli("plan", "review-work", "T02", "server", "--file", second, "--close")
            self.cli("implement", "review-work", "T02", "server")
        worktree = Path(planned["worktree"])
        self.assertFalse((worktree / "progress.py").exists())
        self.assertEqual((worktree / "fix.py").read_text(), "fixed = True\n")
        snapshots = git.refs(self.server, "refs/dsdd/snapshots/review-work/T02/server/")
        self.assertTrue(any(git.ancestor(self.server, discarded, commit) for commit in snapshots.values()))
        self.assertFalse(git.ancestor(
            self.server, discarded, git.resolve(self.server, "refs/heads/dsdd/review-work/T02")))
        self.assertEqual(git.resolve(self.server, "refs/heads/dsdd/review-work/T01"), implemented)

    def test_contract_review_keeps_implemented_tasks_and_requires_adaptation(self):
        manifest = yaml_data(self.manifest.read_bytes(), "manifest")
        manifest["repos"][2]["suites"] = SUITES["suites"]
        self.manifest.write_bytes(yaml_bytes(manifest))
        self.cli("setup", "--manifest", self.manifest, "--confirm")
        contract = self.docs / "contracts" / "health.txt"
        contract.parent.mkdir()
        contract.write_text("ready\n")
        git.commit(self.docs, ["contracts/health.txt"], "initial contract")
        links = [{"repo": repo, "suite": "default", "classname": "Contract", "name": "test_shared"}
                 for repo in ("server", "client")]
        data = {"title": "Contract change", "objective": "Keep the implemented history",
                "new_spec_modules": {"CORE": "Core"},
                "tasks": [{"id": "T01", "repo": repo, "title": repo, "cases": ["CORE-001"]}
                          for repo in ("server", "client")],
                "contracts": {"health": {"path": "health.txt"}},
                "points": [{"case": "CORE-001", "id": "shared", "mode": "automated", "platform": "API",
                            "participants": ["server", "client"], "contract": "health", "tests": links,
                            "steps": "Check contract", "expected": "Ready"}]}
        agreement = self.input("contract-review.yaml", data)
        delta = self.input("delta_CORE.md", SPEC.replace("## 4. Functional requirements", "## CORE")
                           .replace("API: Automated · Device: Manual", "API: Automated"))
        self.cli("propose", "contract-review", "--file", agreement, "--delta", delta, "--freeze")
        def plan(repo, task):
            return self.input(f"{repo}-{task}.yaml", {
                "phases": [{"id": "work", "goal": "Implement", "paths": ["run_tests.py", f"{repo}.py"]}],
                "verification_parts": [{"case": "CORE-001", "description": task, "mode": "automated",
                                        "tests": [next(link for link in links if link["repo"] == repo)]}],
                "evidence": [{"requirement": "CORE-R01", "path": f"{repo}.py", "line": 1}]})
        def agent(role, inputs, cwd):
            result = self.agent(role, inputs, cwd)
            if role == "implement" and inputs.get("action") != "assess_plan":
                expected = "ready" if inputs["task"] == "T01" else "version-two"
                runner = f'''from pathlib import Path
assert Path("contracts/health.txt").read_text().strip() == "{expected}"
Path("report.xml").write_text('<testsuite><testcase classname="Contract" name="test_shared"/></testsuite>')
'''
                result["files"] = [{"path": "run_tests.py", "content": runner},
                                   {"path": f"{inputs['repo']}.py", "content": f'value = "{expected}"\n'}]
            return result
        initial = {}
        with patch.object(self, "handler", agent):
            for repo in ("server", "client"):
                self.cli("plan", "contract-review", "T01", repo, "--file", plan(repo, "T01"), "--close")
                initial[repo] = self.cli("implement", "contract-review", "T01", repo)["commit"]
            contract.write_text("version-two\n")
            git.commit(self.docs, ["contracts/health.txt"], "change contract")
            data["tasks"].extend({"id": "T03", "repo": repo, "title": "Adapt", "cases": ["CORE-001"],
                                  "depends_on": ["T01"], "addresses": ["T01"]}
                                 for repo in ("server", "client"))
            self.input("contract-review.yaml", data)
            self.cli("propose", "review", "contract-review", "--file", agreement, "--reason", "Adapt contract")
            self.cli("deliver", "contract-change", "--propose", "contract-review", "--preview", exit=3)
            for repo in ("server", "client"):
                self.cli("plan", "contract-review", "T03", repo, "--file", plan(repo, "T03"), "--close")
                self.cli("implement", "contract-review", "T03", repo)
                self.cli("integrate", "contract-review", "T03", repo, exit=3)
                token = self.cli("integrate", "contract-review", "T01", repo, exit=3)["approval"]
                self.cli("integrate", "contract-review", "T01", repo, "--approve", token)
                token = self.cli("integrate", "contract-review", "T03", repo, exit=3)["approval"]
                self.cli("integrate", "contract-review", "T03", repo, "--approve", token)
                if repo == "server":
                    self.cli("deliver", "contract-change", "--propose", "contract-review", "--preview", exit=3)
        for repo, path in (("server", self.server), ("client", self.client)):
            self.assertEqual(git.resolve(path, "refs/heads/dsdd/contract-review/T01"), initial[repo])
        preview = self.cli("deliver", "contract-change", "--propose", "contract-review", "--preview")
        self.assertTrue(all(suite["attempt"] is None for suite in preview["suites"]))
        self.assertEqual(preview["matrix"][0]["status"], "pending")
        ready = self.cli("deliver", "contract-change", "--propose", "contract-review",
                         "--confirm", preview["confirmation_token"], exit=3)
        result = self.cli("deliver", "contract-change", "--propose", "contract-review",
                          "--confirm-close", ready["closure_confirmation_token"])
        self.assertEqual(result["state"], "delivered")
        self.assertEqual(len(result["matrix"][0]["attempts"]), 2)
