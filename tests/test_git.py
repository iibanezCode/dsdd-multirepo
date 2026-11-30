from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dsdd import git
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
