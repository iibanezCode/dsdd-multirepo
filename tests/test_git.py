from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import os
import subprocess
import sys

from dsdd import git, scope
from dsdd.errors import Blocked


class GitPublicationTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.repo = self.home / "repo"
        self.repo.mkdir()
        git.run(self.repo, "init", "-b", "main")
        git.run(self.repo, "config", "user.name", "Fixture")
        git.run(self.repo, "config", "user.email", "fixture@example.test")
        (self.repo / "changed").write_text("before")
        (self.repo / "separate").write_text("other")
        self.base = git.commit(self.repo, ["changed", "separate"], "chore: base")
        with git.isolated(self.repo, self.base, self.home / "worktrees") as candidate:
            (candidate / "changed").write_text("after")
            self.new = git.commit(candidate, ["changed"], "feat: change one path")

    def test_publication_preserves_non_overlapping_local_changes(self):
        (self.repo / "separate").write_text("other local")
        (self.repo / "untracked").write_text("local")
        git.publish(self.repo, "refs/heads/main", self.base, self.new)
        self.assertEqual((self.repo / "changed").read_text(), "after")
        self.assertEqual((self.repo / "separate").read_text(), "other local")
        self.assertEqual((self.repo / "untracked").read_text(), "local")
        self.assertEqual(git.resolve(self.repo, "HEAD"), self.new)

    def test_overlapping_local_change_leaves_checkout_and_ref_intact(self):
        (self.repo / "changed").write_text("local")
        with self.assertRaises(Blocked):
            git.publish(self.repo, "refs/heads/main", self.base, self.new)
        self.assertEqual((self.repo / "changed").read_text(), "local")
        self.assertEqual(git.resolve(self.repo, "HEAD"), self.base)

    def test_scope_keeps_staged_change_even_when_worktree_matches_head(self):
        (self.repo / "changed").write_text("staged")
        git.run(self.repo, "add", "changed")
        (self.repo / "changed").write_text("before")
        self.assertIn("changed", scope.changed(self.repo))

    def test_verified_ref_is_locked_until_cross_repository_action_finishes(self):
        with git.hold_ref(self.repo, "refs/heads/main", self.base):
            result = git.run(self.repo, "update-ref", "refs/heads/main", self.new, self.base, check=False)
            self.assertNotEqual(result.returncode, 0)
        self.assertEqual(git.resolve(self.repo, "HEAD"), self.base)

    def test_interruption_after_checkout_update_blocks_without_overwriting(self):
        script = '''from pathlib import Path
import os, sys
from dsdd import git
original = git.run
def interrupted(path, *args, **kwargs):
    result = original(path, *args, **kwargs)
    if args[:3] == ("read-tree", "-m", "-u"):
        os._exit(91)
    return result
git.run = interrupted
git.publish(Path(sys.argv[1]), "refs/heads/main", sys.argv[2], sys.argv[3])
'''
        result = subprocess.run([sys.executable, "-c", script, str(self.repo), self.base, self.new],
                                env=os.environ.copy())
        self.assertEqual(result.returncode, 91)
        self.assertEqual(git.resolve(self.repo, "HEAD"), self.base)
        self.assertEqual((self.repo / "changed").read_text(), "after")
        with self.assertRaisesRegex(Blocked, "Interrupted publication requires inspection"):
            git.publish(self.repo, "refs/heads/main", self.base, self.new)
        self.assertEqual((self.repo / "changed").read_text(), "after")

    def test_interruption_after_ref_publication_is_recognized_once(self):
        script = '''from pathlib import Path
import os, sys
from dsdd import git
original = Path.unlink
def interrupted(path, *args, **kwargs):
    if path.parent.name == "dsdd-publication" and path.name.endswith(".json"):
        os._exit(92)
    return original(path, *args, **kwargs)
Path.unlink = interrupted
git.publish(Path(sys.argv[1]), "refs/heads/main", sys.argv[2], sys.argv[3])
'''
        result = subprocess.run([sys.executable, "-c", script, str(self.repo), self.base, self.new],
                                env=os.environ.copy())
        self.assertEqual(result.returncode, 92)
        self.assertEqual(git.resolve(self.repo, "HEAD"), self.new)
        git.publish(self.repo, "refs/heads/main", self.new, self.new)
        self.assertEqual(git.resolve(self.repo, "HEAD"), self.new)
        self.assertEqual((self.repo / "changed").read_text(), "after")
