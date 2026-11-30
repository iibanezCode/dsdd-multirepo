from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import sys
import unittest

from dsdd import git, workspace
from dsdd.cli import main
from dsdd.show import main as show
from dsdd.storage import Store, yaml_bytes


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
                {"name": name, "path": path, "integration": "main", "stack": "python", "platforms": platforms}
                for name, path, platforms in [("docs", ".", []), ("server", "../server", ["API"]),
                                               ("client", "../client", ["Device"])]
            ],
        })
        self.calls = []
        self.handler = self.agent

    def input(self, filename, data):
        path = self.home / filename
        path.write_bytes(data.encode() if isinstance(data, str) else yaml_bytes(data))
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
        if role == "implement":
            expected = ({"service.py": SERVICE, "run_tests.py": JUNIT,
                         "dsdd.yaml": yaml_bytes(SUITES).decode()} if inputs["repo"] == "server"
                        else {"client.py": "def shows_ready():\n    return True\n"})
            files = [{"path": name, "content": content} for name, content in expected.items()]
        return {"status": "complete", "summary": "Fixture result", "files": files, "questions": [], "findings": []}

    def approval(self, repo):
        return self.cli("integrate", "first", "T01", repo, exit=3)["approval"]

    def test_empty_product_to_delivery_with_external_manual_verification(self):
        self.cli("setup", "--manifest", self.manifest, "--confirm")
        self.assertEqual((self.docs / "CLAUDE.md").readlink(), Path("AGENTS.md"))
        first = git.resolve(self.docs, "HEAD")
        self.cli("setup", "--manifest", self.manifest, "--confirm")
        self.assertEqual(git.resolve(self.docs, "HEAD"), first)

        agreement = self.input("agreement.yaml", {
            "title": "First delivery", "objective": "Give the service an observable ready status",
            "new_modules": {"CORE": "Core"},
            "tasks": [{"id": "T01", "title": "Create the runner and status", "repos": ["server", "client"], "cases": ["CORE-001"]}],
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

        worktree = None
        for repo, names in (("server", ["service.py", "run_tests.py", "dsdd.yaml"]), ("client", ["client.py"])):
            plan = self.input(f"{repo}-plan.yaml", {
                "phases": [{"id": "skeleton", "goal": "Establish behavior and a runner", "paths": names}],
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
        self.cli("integrate", "first", "T01", "client", "--approve", self.approval("client"))
        self.assertTrue(git.clean(self.server))
        self.assertEqual((self.server / "integration-touch").read_text(), "parallel work")

        before = git.resolve(self.docs, "HEAD")
        preview = self.cli("deliver", "initial", "--propose", "first", "--preview")
        self.assertIsNone(preview["suites"][0]["attempt"])
        self.assertEqual(git.resolve(self.docs, "HEAD"), before)
        blocked = self.cli("deliver", "initial", "--propose", "first", exit=3)
        self.assertEqual(blocked["blockers"], ["CORE-001/device: pending"])
        self.assertTrue(Path(blocked["issues"]).is_file())
        manual = self.input("manual.yaml", {"manual": [
            {"point": "CORE-001/device", "result": "passed", "instance": "External demonstration device"},
        ]})
        delivered = self.cli("deliver", "initial", "--propose", "first", "--manual", manual)
        self.assertEqual(delivered["state"], "delivered")
        self.assertEqual(delivered["suites"][0]["attempt"], blocked["suites"][0]["attempt"])
        self.assertTrue((self.docs / "release" / "initial" / "release.yaml").is_file())
        self.assertIn("service.py:1", (self.docs / "specs" / "CORE.md").read_text())
        self.assertEqual(self.show("CORE-001")[0]["module"], "CORE")
        self.assertEqual(self.cli("resume", delivered["operation"])["commit"], delivered["commit"])
        self.assertEqual([role for role, _ in self.calls], ["plan-verifier", "implement"] * 2)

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
        self.assertEqual(self.cli("status")["modules"]["OTHER"]["state"], "draft")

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
            "tasks": [{"id": "T01", "title": "Check status", "repos": ["server", "client"], "cases": ["CORE-NEW-checked"]}],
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
        })
        self.cli("plan", "first", "T01", "server", "--file", plan, "--close")
        finding = self.cli("finding", "first", "T01", "server", "--summary", "Existing name",
                           "--evidence", "legacy.py defines status", "--blocking")["finding"]
        result = self.cli("status", "--proposal", "first")
        self.assertTrue(result["tasks"][0]["blockers"])
        self.assertFalse(result["tasks"][1]["blockers"])
        agreement["tasks"][0]["cases"] = ["CORE-002"]
        agreement["points"][0]["case"] = "CORE-002"
        agreement["decisions"] = [{"finding": finding["id"], "decision": "deferred",
                                   "reason": "The existing name remains valid in this scope"}]
        self.input("proposal.yaml", agreement)
        revised = self.cli("propose", "review", "first", "--file", agreement_file, "--reason", "Review finding")
        self.assertNotEqual(first["revision"], revised["revision"])
        result = self.cli("status", "--proposal", "first")
        self.assertFalse(result["tasks"][0]["blockers"])
        self.assertEqual(result["findings"][0]["id"], finding["id"])
        self.assertEqual(self.calls[0][0], "spec-verifier")

    def test_two_proposals_share_one_regression_attempt(self):
        suite_file = self.input("suite.yaml", SUITES)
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
        self.cli("setup", "--manifest", self.manifest, "--confirm", "--suite", f"server={suite_file}")

        def agent(role, inputs, cwd):
            result = self.agent(role, inputs, cwd)
            if role == "implement":
                ref = inputs["proposal"]
                result["files"] = [{"path": f"case_{ref}.py", "content": "works = True\n"}]
            return result

        for ref, module in (("alpha", "ALPHA"), ("beta", "BETA")):
            agreement = self.input(f"{ref}.yaml", {
                "title": f"Deliver {ref}", "objective": "Verify independent behaviors",
                "new_modules": {module: ref},
                "tasks": [{"id": "T01", "title": ref, "repos": ["server"], "cases": [f"{module}-001"]}],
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
                "evidence": [{"requirement": f"{module}-R01", "path": f"case_{ref}.py", "line": 1}],
            })
            self.cli("plan", ref, "T01", "server", "--file", plan, "--close")
            with patch.object(self, "handler", agent):
                self.cli("implement", ref, "T01", "server")
        for ref in ("alpha", "beta"):
            request = self.cli("integrate", ref, "T01", "server", exit=3)
            self.cli("integrate", ref, "T01", "server", "--approve", request["approval"])
        released = self.cli("deliver", "shared", "--propose", "alpha", "--propose", "beta")
        self.assertEqual(len(released["suites"]), 1)
        attempt = released["suites"][0]["attempt"]
        self.assertEqual([entry["attempts"] for entry in released["matrix"]], [[attempt], [attempt]])
