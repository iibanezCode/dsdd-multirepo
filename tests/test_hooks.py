from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import os
import subprocess
import sys
import unittest

from dsdd import hooks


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
- **Verification:** API: Automated
"""


class HookTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.root = self.home / "product"
        self.root.mkdir()
        (self.root / "product.yaml").write_text("schema: 1\nproduct: fixture\ndocs: docs\nactor: Owner\nrepos: []\n")
        self.cache = self.home / "cache"
        self.enterContext(patch.dict(os.environ, {"DSDD_HOOK_STATE": str(self.cache)}, clear=False))

    def test_protected_paths_block_only_harness_owned_files(self):
        protected = {
            "product.yaml": "manifest",
            "specs/_map.yaml": "product map",
            "specs/_points.yaml": "catalog points",
            "propose/first/propose.yaml": "agreement",
            "propose/first/spec-deltas/CORE.md": "spec deltas",
            "release/initial/release.yaml": "release record",
            "docs/plans/first/T01/plan.yaml": "task record",
            "docs/plans/first/T01/plan.md": "task record",
            "docs/plans/first/T01/findings.yaml": "finding",
            "contracts.lock": "lock",
        }
        for name in protected:
            message = hooks.check_edit(self.root, self.root / name)
            self.assertIsNotNone(message, name)
            self.assertIn(name, message)
        self.assertIsNone(hooks.check_edit(self.root, self.root / "specs/CORE.md"))
        self.assertIsNone(hooks.check_edit(self.root, self.root / "docs/notes.md"))
        self.assertIsNone(hooks.check_edit(self.root, self.home / "elsewhere" / "product.yaml"))

    def test_spec_diagnostics_are_reported_once_per_change(self):
        spec = self.root / "specs" / "CORE.md"
        spec.parent.mkdir()
        spec.write_text(SPEC.replace("- **Type:** Success\n", ""))
        first = hooks.edit_diagnostics(self.root, spec)
        self.assertTrue(first)
        self.assertEqual(hooks.edit_diagnostics(self.root, spec), [])
        spec.write_text(SPEC.replace("- **Type:** Success\n", "").replace("- **Then** the response includes ready\n", ""))
        changed = hooks.edit_diagnostics(self.root, spec)
        self.assertTrue(changed)
        self.assertNotEqual(changed, first)
        spec.write_text(SPEC)
        self.assertEqual(hooks.edit_diagnostics(self.root, spec), [])
        spec.write_text(SPEC.replace("- **Type:** Success\n", ""))
        self.assertTrue(hooks.edit_diagnostics(self.root, spec, session="first"))
        self.assertEqual(hooks.edit_diagnostics(self.root, spec, session="first"), [])
        self.assertTrue(hooks.edit_diagnostics(self.root, spec, session="second"))

    def test_delta_diagnostics_use_delta_grammar(self):
        delta = self.root / "propose" / "first" / "spec-deltas" / "CORE.md"
        delta.parent.mkdir(parents=True)
        delta.write_text("# CORE\n\n### CORE-001 · Changed\n- **Delta:** change\n- **Delta:** change\n")
        self.assertTrue(hooks.edit_diagnostics(self.root, delta))

    def test_session_notice_identifies_product_without_loading_git(self):
        notice = hooks.session_notice(self.root)
        self.assertIn("fixture", notice)
        self.assertIn("workflow.py status", notice)
        self.assertNotIn("fetch", notice.lower())

    def test_claude_event_denies_protected_edit_and_reports_diagnostics(self):
        denied = hooks.claude_event({
            "hook_event_name": "PreToolUse", "cwd": str(self.root),
            "tool_name": "Edit", "tool_input": {"file_path": str(self.root / "product.yaml")},
        })
        output = denied["hookSpecificOutput"]
        self.assertEqual(output["permissionDecision"], "deny")
        self.assertIn("manifest", output["permissionDecisionReason"])
        allowed = hooks.claude_event({
            "hook_event_name": "PreToolUse", "cwd": str(self.root),
            "tool_name": "Write", "tool_input": {"file_path": str(self.root / "service.py")},
        })
        self.assertEqual(allowed, {})
        spec = self.root / "specs" / "CORE.md"
        spec.parent.mkdir()
        spec.write_text("# CORE\n\n## 4. Functional requirements\n\n"
                        "### CORE-R01 · Requirement\n- **Delta:** new\n- **Statement:** Value.\n\n"
                        "#### CORE-001 · Bad\n- **Delta:** new\n")
        checked = hooks.claude_event({
            "hook_event_name": "PostToolUse", "cwd": str(self.root),
            "tool_name": "Edit", "tool_input": {"file_path": str(spec)},
        })
        self.assertIn("additionalContext", checked["hookSpecificOutput"])

    def test_claude_session_event_returns_light_context(self):
        response = hooks.claude_event({"hook_event_name": "SessionStart", "cwd": str(self.root)})
        self.assertIn("fixture", response["hookSpecificOutput"]["additionalContext"])

    def test_claude_installer_preserves_existing_hooks_and_is_idempotent(self):
        settings = self.home / "settings.json"
        settings.write_text(json.dumps({"hooks": {"PreToolUse": [
            {"matcher": "Bash", "hooks": [{"type": "command", "command": "existing hook"}]}
        ]}}))
        command = "python hook.py claude"
        self.assertTrue(hooks.install_claude(settings, command))
        data = json.loads(settings.read_text())
        self.assertEqual(data["hooks"]["PreToolUse"][0]["hooks"][0]["command"], "existing hook")
        self.assertTrue(any(item.get("command") == command
                            for group in data["hooks"]["PreToolUse"] for item in group["hooks"]))
        self.assertFalse(hooks.install_claude(settings, command))
        self.assertEqual(sum(1 for group in data["hooks"]["PreToolUse"] for item in group["hooks"]
                             if item.get("command") == command), 1)

    def test_installer_never_touches_an_unrequested_environment(self):
        script = Path(__file__).resolve().parents[1] / "scripts" / "install_hooks.py"
        missing = subprocess.run([sys.executable, str(script)], capture_output=True, text=True)
        self.assertNotEqual(missing.returncode, 0)
        result = subprocess.run([sys.executable, str(script), "--opencode-root", str(self.root), "--json"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNone(json.loads(result.stdout)["claude"])
        self.assertTrue((self.root / ".opencode" / "plugins" / "dsdd-hooks.js").is_file())

    def test_opencode_installer_does_not_overwrite(self):
        template = self.home / "plugin.js"
        template.write_text("export const DsddHooks = async () => ({})\n")
        installed = hooks.install_opencode(self.root, template)
        self.assertEqual(installed, self.root / ".opencode" / "plugins" / "dsdd-hooks.js")
        installed.write_text("custom")
        self.assertIsNone(hooks.install_opencode(self.root, template))
        self.assertEqual(installed.read_text(), "custom")


if __name__ == "__main__":
    unittest.main()
