from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock
import unittest

from dsdd import git
from dsdd.errors import Blocked, Invalid


class GitCacheTests(unittest.TestCase):
    def setUp(self):
        git.clear_cache()
        self.addCleanup(git.clear_cache)
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.repo = self.make("repo")
        self.sha = git.resolve(self.repo, "HEAD")

    def make(self, name):
        repo = self.home / name
        repo.mkdir()
        git.run(repo, "init", "-b", "main")
        git.run(repo, "config", "user.name", "Fixture")
        git.run(repo, "config", "user.email", "fixture@example.test")
        (repo / "docs").mkdir()
        (repo / "docs" / "a.txt").write_text(f"content of {name}")
        (repo / "script.sh").write_text("#!/bin/sh\n")
        (repo / "script.sh").chmod(0o755)
        git.run(repo, "add", "-A")
        git.run(repo, "commit", "-m", "base")
        return repo

    def counted(self):
        return mock.patch.object(git, "run", wraps=git.run)

    def test_full_sha_reads_are_memoized(self):
        git.blob(self.repo, self.sha, "docs/a.txt")
        git.files(self.repo, self.sha, "docs")
        with self.counted() as run:
            self.assertEqual(git.blob(self.repo, self.sha, "docs/a.txt"), b"content of repo")
            self.assertEqual(git.files(self.repo, self.sha, "docs"), ["docs/a.txt"])
            self.assertEqual(git.resolve(self.repo, self.sha), self.sha)
        run.assert_not_called()

    def test_files_returns_a_copy(self):
        first = git.files(self.repo, self.sha, "docs")
        first.append("poison")
        self.assertEqual(git.files(self.repo, self.sha, "docs"), ["docs/a.txt"])

    def test_different_folders_are_different_entries(self):
        self.assertEqual(git.files(self.repo, self.sha, "docs"), ["docs/a.txt"])
        self.assertEqual(git.files(self.repo, self.sha, "script.sh"), ["script.sh"])

    def test_refs_and_branch_names_are_never_cached(self):
        git.resolve(self.repo, "main")
        git.resolve(self.repo, "HEAD")
        with self.counted() as run:
            git.resolve(self.repo, "main")
            git.resolve(self.repo, "HEAD")
        self.assertEqual(run.call_count, 2)
        (self.repo / "docs" / "a.txt").write_text("moved")
        git.run(self.repo, "commit", "-am", "second")
        self.assertNotEqual(git.resolve(self.repo, "main"), self.sha)

    def test_abbreviated_sha_is_not_cached_by_resolve(self):
        short = self.sha[:12]
        git.resolve(self.repo, short)
        with self.counted() as run:
            self.assertEqual(git.resolve(self.repo, short), self.sha)
        self.assertEqual(run.call_count, 1)

    def test_blob_rejects_abbreviated_sha(self):
        with self.assertRaises(Invalid):
            git.blob(self.repo, self.sha[:12], "docs/a.txt")
        with self.assertRaises(Invalid):
            git.blob(self.repo, self.sha.upper(), "docs/a.txt")

    def test_absent_files_and_errors_are_not_cached(self):
        self.assertIsNone(git.blob(self.repo, self.sha, "docs/missing.txt"))
        with self.counted() as run:
            self.assertIsNone(git.blob(self.repo, self.sha, "docs/missing.txt"))
        self.assertTrue(any(call.args[1] == "ls-tree" for call in run.call_args_list))
        missing = "0" * 40
        for _ in range(2):
            with self.assertRaises(Blocked):
                git.resolve(self.repo, missing)
        self.assertIsNone(git.resolve(self.repo, missing, required=False))
        with self.counted() as run:
            self.assertIsNone(git.resolve(self.repo, missing, required=False))
        run.assert_called_once()

    def test_another_repository_with_the_same_path_name_does_not_share_entries(self):
        other = self.make("other")
        other_sha = git.resolve(other, "HEAD")
        self.assertNotEqual(other_sha, self.sha)
        git.blob(self.repo, self.sha, "docs/a.txt")
        self.assertEqual(git.blob(other, other_sha, "docs/a.txt"), b"content of other")
        # A SHA that exists only in one repository must still fail in the other.
        with self.assertRaises(Blocked):
            git.blob(other, self.sha, "docs/a.txt")

    def test_clear_cache_forces_new_reads(self):
        git.blob(self.repo, self.sha, "docs/a.txt")
        git.clear_cache()
        with self.counted() as run:
            git.blob(self.repo, self.sha, "docs/a.txt")
        self.assertGreaterEqual(run.call_count, 3)

    def test_blob_still_checks_type_and_mode(self):
        self.assertEqual(git.blob(self.repo, self.sha, "script.sh"), b"#!/bin/sh\n")
        for _ in range(2):
            with self.assertRaises(Invalid):
                git.blob(self.repo, self.sha, "docs")  # a tree, not a regular file
        (self.repo / "link").symlink_to("script.sh")
        git.run(self.repo, "add", "link")
        git.run(self.repo, "commit", "-m", "link")
        linked = git.resolve(self.repo, "HEAD")
        for _ in range(2):
            with self.assertRaises(Invalid):
                git.blob(self.repo, linked, "link")

    def test_blob_content_is_shared_by_object_id(self):
        (self.repo / "copy.txt").write_text("content of repo")
        git.run(self.repo, "add", "copy.txt")
        git.run(self.repo, "commit", "-m", "copy")
        second = git.resolve(self.repo, "HEAD")
        git.blob(self.repo, self.sha, "docs/a.txt")
        git.resolve(self.repo, second)
        with self.counted() as run:
            self.assertEqual(git.blob(self.repo, second, "copy.txt"), b"content of repo")
        self.assertFalse(any(call.args[1] == "cat-file" for call in run.call_args_list))
