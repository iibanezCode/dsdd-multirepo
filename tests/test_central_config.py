from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from dsdd import git, onboarding, queries, version, workspace
from dsdd.errors import Invalid
from dsdd.storage import Store, yaml_bytes
from dsdd.suite_runner import suites


class CentralConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.docs, self.code = self.root / "docs", self.root / "code"
        for path in (self.docs, self.code):
            path.mkdir()
            git.run(path, "init", "-b", "main")
            git.run(path, "config", "user.name", "Fixture")
            git.run(path, "config", "user.email", "fixture@example.test")
            git.run(path, "commit", "--allow-empty", "-m", "initial")
        self.store = Store(self.root / "state")
        self.definition = {"command": ["python", "test.py"], "junit": ["report.xml"]}
        self.data = {"schema": 1, "product": "fixture", "docs": "docs", "actor": "Owner",
                     "repos": [{"name": "docs", "path": ".", "integration": "main", "stack": "docs"},
                               {"name": "code", "path": "../code", "integration": "main", "stack": "python",
                                "platform": "API", "suites": {"default": self.definition}}]}
        self.draft = self.root / "manifest.yaml"
        self.draft.write_bytes(yaml_bytes(self.data))

    def test_setup_preserves_existing_checkout_and_uses_committed_suites(self):
        (self.code / "AGENTS.md").write_text("existing instructions")
        (self.code / "local.txt").write_text("staged")
        git.run(self.code, "add", "local.txt")
        git.run(self.code, "switch", "-c", "other")
        before = git.run(self.code, "status", "--porcelain=v1").stdout
        onboarding.setup(self.docs, self.draft, self.store, True)
        self.assertEqual(git.head_ref(self.code), "refs/heads/other")
        self.assertEqual(git.run(self.code, "status", "--porcelain=v1").stdout, before)
        self.assertEqual((self.code / "AGENTS.md").read_text(), "existing instructions")
        product = workspace.load(self.docs)
        sha = product.docs.head()
        edited = dict(self.data)
        edited["repos"] = [dict(entry) for entry in self.data["repos"]]
        edited["repos"][1]["suites"] = {}
        (self.docs / "product.yaml").write_bytes(yaml_bytes(edited))
        self.assertIn(("code", "default"), suites.configured(product, sha))
        (self.docs / "product.yaml").write_text("invalid: [")
        discovered = workspace.discover(self.root, self.store, explicit=self.docs)
        self.assertEqual(discovered.actor, "Owner")
        self.assertIn(("code", "default"), suites.configured(discovered, sha))

    def test_setup_records_informational_harness_version(self):
        with patch.object(version, "current", return_value={"version": "0.1.0", "local_changes": False}):
            onboarding.setup(self.docs, self.draft, self.store, True)
        product = workspace.load(self.docs)
        self.assertEqual(product.harness, {"version": "0.1.0", "local_changes": False})
        status = queries.status(product, self.store, None, None, None)
        self.assertEqual(status["harness"]["recorded"], product.harness)
        self.assertEqual(status["harness"]["executed"]["version"], version.VERSION)
        self.assertFalse(status["harness"]["version_changed"])

    def test_manifest_without_harness_stays_readable_and_is_informational(self):
        data = dict(self.data)
        (self.docs / "product.yaml").write_bytes(yaml_bytes(data))
        git.run(self.docs, "add", "product.yaml")
        git.run(self.docs, "commit", "-m", "manifest without harness")
        product = workspace.load(self.docs)
        self.assertIsNone(product.harness)
        status = queries.status(product, self.store, None, None, None)
        self.assertIsNone(status["harness"]["recorded"])
        self.assertNotIn("version_changed", status["harness"])
        self.data.pop("harness", None)
        self.draft.write_bytes(yaml_bytes(self.data))
        with patch.object(version, "current", return_value={"version": "9.9.9", "local_changes": True}):
            preview = onboarding.preview_update(self.docs, self.draft, self.store)
        self.assertEqual(preview["after"]["harness"], {"version": "9.9.9", "local_changes": True})

    def test_invalid_definition_does_not_modify_repositories(self):
        self.definition["regression"] = "false"
        self.draft.write_bytes(yaml_bytes(self.data))
        heads = [git.resolve(path, "HEAD") for path in (self.docs, self.code)]
        with self.assertRaisesRegex(Invalid, "regression"):
            onboarding.setup(self.docs, self.draft, self.store, True)
        self.assertEqual(heads, [git.resolve(path, "HEAD") for path in (self.docs, self.code)])
        self.assertFalse((self.docs / "product.yaml").exists())

    def test_actor_update_requires_exact_specs_commit(self):
        onboarding.setup(self.docs, self.draft, self.store, True)
        parent = git.resolve(self.docs, "HEAD")
        self.data["actor"] = "New owner"
        self.draft.write_bytes(yaml_bytes(self.data))
        token = onboarding.preview_update(self.docs, self.draft)["update_token"]
        from dsdd.errors import Blocked
        with self.assertRaisesRegex(Blocked, "current specs SHA"):
            onboarding.setup(self.docs, self.draft, self.store, True, update=True, expected="outdated", update_token=token)
        with self.assertRaisesRegex(Blocked, "exact manifest"):
            onboarding.setup(self.docs, self.draft, self.store, True, update=True, expected=parent, update_token="old")
        result = onboarding.setup(self.docs, self.draft, self.store, True, update=True, expected=parent, update_token=token)
        self.assertNotEqual(result["commit"], parent)
        self.assertEqual(workspace.load(self.docs).actor, "New owner")

    def test_manifest_confirmation_expires_after_concurrent_specs_commit(self):
        onboarding.setup(self.docs, self.draft, self.store, True)
        self.data["actor"] = "New owner"
        self.draft.write_bytes(yaml_bytes(self.data))
        preview = onboarding.preview_update(self.docs, self.draft, self.store)
        proposal = self.docs / "propose" / "new" / "propose.yaml"
        proposal.parent.mkdir(parents=True)
        proposal.write_text("state: frozen\n")
        advanced = git.commit(self.docs, ["propose/new/propose.yaml"], "concurrent proposal")
        from dsdd.errors import Blocked
        with self.assertRaisesRegex(Blocked, "current specs SHA"):
            onboarding.setup(self.docs, self.draft, self.store, True, update=True,
                             expected=preview["specs_sha"], update_token=preview["update_token"])
        self.assertEqual(git.resolve(self.docs, "HEAD"), advanced)
        self.assertEqual(workspace.discover(self.root, self.store, explicit=self.docs).actor, "Owner")

    def test_branch_update_blocks_open_operation_and_preserves_checkout(self):
        onboarding.setup(self.docs, self.draft, self.store, True)
        parent = git.resolve(self.docs, "HEAD")
        git.run(self.code, "branch", "alternate")
        self.data["repos"][1]["integration"] = "alternate"
        self.draft.write_bytes(yaml_bytes(self.data))
        token = onboarding.preview_update(self.docs, self.draft)["update_token"]
        operation = self.store.start("implement", ["implement", "sample", "T01", "code"], self.root, self.docs)
        from dsdd.errors import Blocked
        with self.assertRaisesRegex(Blocked, "operations"):
            onboarding.setup(self.docs, self.draft, self.store, True, update=True, expected=parent, update_token=token)
        record = self.store.operation(operation)
        record["state"] = "complete"
        self.store.save_operation(record)
        onboarding.setup(self.docs, self.draft, self.store, True, update=True, expected=parent, update_token=token)
        self.assertEqual(git.head_ref(self.code), "refs/heads/main")
        self.assertEqual(workspace.load(self.docs).repos["code"].branch, "refs/heads/alternate")

    def test_setup_preserves_unrelated_specs_index_and_tree(self):
        (self.docs / "notes.txt").write_text("staged")
        git.run(self.docs, "add", "notes.txt")
        (self.docs / "notes.txt").write_text("working")
        onboarding.setup(self.docs, self.draft, self.store, True)
        self.assertEqual((self.docs / "notes.txt").read_text(), "working")
        self.assertEqual(git.text(git.run(self.docs, "show", ":notes.txt")), "staged")
        head_files = git.files(self.docs, git.resolve(self.docs, "HEAD"))
        self.assertNotIn("notes.txt", head_files)

    def test_setup_blocks_dirty_target_manifest_without_overwriting(self):
        target = self.docs / "product.yaml"
        target.write_bytes(self.draft.read_bytes())
        git.run(self.docs, "add", "product.yaml")
        before = target.read_bytes()
        from dsdd.errors import Blocked
        with self.assertRaisesRegex(Blocked, "manifest"):
            onboarding.setup(self.docs, self.draft, self.store, True)
        self.assertEqual(target.read_bytes(), before)
        self.assertIsNone(git.blob(self.docs, git.resolve(self.docs, "HEAD"), "product.yaml"))
        self.assertEqual(git.run(self.docs, "show", ":product.yaml").stdout, before)

    def test_add_and_relocate_repo_without_touching_code_checkouts(self):
        onboarding.setup(self.docs, self.draft, self.store, True)
        added = self.root / "extra"
        added.mkdir()
        git.run(added, "init", "-b", "main")
        git.run(added, "config", "user.name", "Fixture")
        git.run(added, "config", "user.email", "fixture@example.test")
        git.run(added, "commit", "--allow-empty", "-m", "initial")
        self.data["repos"].append({"name": "extra", "path": "../extra", "integration": "main",
                                   "stack": "python", "platform": "UI"})
        self.draft.write_bytes(yaml_bytes(self.data))
        preview = onboarding.preview_update(self.docs, self.draft, self.store)
        onboarding.setup(self.docs, self.draft, self.store, True, update=True,
                         expected=preview["specs_sha"], update_token=preview["update_token"])
        extra_head = git.resolve(added, "HEAD")
        moved = self.root / "relocated"
        git.run(added, "worktree", "add", "--detach", str(moved), extra_head)
        self.data["repos"][2]["path"] = "../relocated"
        self.draft.write_bytes(yaml_bytes(self.data))
        preview = onboarding.preview_update(self.docs, self.draft, self.store)
        onboarding.setup(self.docs, self.draft, self.store, True, update=True,
                         expected=preview["specs_sha"], update_token=preview["update_token"])
        self.assertEqual(git.resolve(added, "HEAD"), extra_head)
        self.assertEqual(git.resolve(moved, "HEAD"), extra_head)
        self.assertEqual(workspace.discover(self.root, self.store, explicit=self.docs).repos["extra"].path, moved.resolve())

    def test_setup_recovers_after_interruption_before_specs_commit(self):
        before = git.resolve(self.docs, "HEAD")
        (self.docs / "notes.txt").write_text("preserve")
        with patch("dsdd.publish.git.commit", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                onboarding.setup(self.docs, self.draft, self.store, True)
        self.assertEqual(git.resolve(self.docs, "HEAD"), before)
        self.assertEqual((self.docs / "notes.txt").read_text(), "preserve")
        self.assertIsNone(git.blob(self.docs, before, "product.yaml"))
        onboarding.setup(self.docs, self.draft, self.store, True)
        self.assertIsNotNone(git.blob(self.docs, git.resolve(self.docs, "HEAD"), "product.yaml"))
        self.assertEqual((self.docs / "notes.txt").read_text(), "preserve")

    def test_setup_recovers_after_interruption_before_specs_publication(self):
        before = git.resolve(self.docs, "HEAD")
        (self.docs / "notes.txt").write_text("preserve")
        with patch("dsdd.publish.git.publish", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                onboarding.setup(self.docs, self.draft, self.store, True)
        self.assertEqual(git.resolve(self.docs, "HEAD"), before)
        self.assertEqual((self.docs / "notes.txt").read_text(), "preserve")
        onboarding.setup(self.docs, self.draft, self.store, True)
        self.assertIsNotNone(git.blob(self.docs, git.resolve(self.docs, "HEAD"), "product.yaml"))
        self.assertEqual((self.docs / "notes.txt").read_text(), "preserve")

    def test_setup_recognizes_publication_after_interruption(self):
        with patch("dsdd.workspace.remember", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                onboarding.setup(self.docs, self.draft, self.store, True)
        published = git.resolve(self.docs, "HEAD")
        onboarding.setup(self.docs, self.draft, self.store, True)
        self.assertEqual(git.resolve(self.docs, "HEAD"), published)
        self.assertEqual(workspace.discover(self.root, self.store, explicit=self.docs).name, "fixture")
