from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock
import subprocess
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

    def test_absence_is_cached_only_for_an_existing_full_sha_commit(self):
        self.assertIsNone(git.blob(self.repo, self.sha, "docs/missing.txt"))
        self.assertIsNone(git.blob(self.repo, self.sha, "nowhere/missing.txt"))
        with self.counted() as run:
            self.assertIsNone(git.blob(self.repo, self.sha, "docs/missing.txt"))
            self.assertIsNone(git.blob(self.repo, self.sha, "docs/other-missing.txt"))
        run.assert_not_called()
        missing = "1" * 40
        for _ in range(2):
            with self.assertRaises(Blocked):
                git.blob(self.repo, missing, "docs/a.txt")
        with self.assertRaises(Invalid):
            git.blob(self.repo, self.sha[:12], "docs/missing.txt")

    def test_errors_and_missing_commits_are_not_cached(self):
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
        self.assertGreaterEqual(run.call_count, 3)  # resolve, listing, object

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


class GitBatchTests(unittest.TestCase):
    def setUp(self):
        git.clear_cache()
        self.addCleanup(git.clear_cache)
        self.repo = Path(self.enterContext(TemporaryDirectory())) / "repo"
        self.repo.mkdir()
        git.run(self.repo, "init", "-b", "main")
        git.run(self.repo, "config", "user.name", "Fixture")
        git.run(self.repo, "config", "user.email", "fixture@example.test")
        (self.repo / "specs").mkdir()
        (self.repo / "specs" / "sub").mkdir()
        (self.repo / "specs" / "sub" / "deep.md").write_text("deep")
        (self.repo / "specs" / "A.md").write_text("alpha")
        (self.repo / "specs" / "B.md").write_text("alpha")
        (self.repo / "specs" / "run.md").write_text("exec")
        (self.repo / "specs" / "run.md").chmod(0o755)
        (self.repo / "specs" / "link.md").symlink_to("A.md")
        (self.repo / "top.txt").write_text("top")
        git.run(self.repo, "add", "-A")
        git.run(self.repo, "commit", "-m", "base")
        self.sha = git.resolve(self.repo, "HEAD")

    def counted(self):
        return mock.patch.object(git, "run", wraps=git.run)

    def test_batch_matches_individual_reads(self):
        names = ["specs/A.md", "specs/B.md", "specs/run.md", "specs/absent.md", "top.txt"]
        batch = git.blobs(self.repo, self.sha, names)
        git.clear_cache()
        self.assertEqual(batch, {name: git.blob(self.repo, self.sha, name) for name in names})
        self.assertEqual(batch["specs/A.md"], b"alpha")
        self.assertIsNone(batch["specs/absent.md"])

    def test_batch_reads_uncached_objects_in_one_process_and_dedupes_oids(self):
        with self.counted() as run:
            git.blobs(self.repo, self.sha, ["specs/A.md", "specs/B.md", "specs/run.md", "top.txt"])
        reads = [call for call in run.call_args_list if call.args[1] == "cat-file"]
        self.assertEqual(len(reads), 1)
        self.assertEqual(reads[0].args[2], "--batch")
        with self.counted() as run:
            git.blobs(self.repo, self.sha, ["specs/A.md", "top.txt"])
        run.assert_not_called()

    def test_batch_handles_binary_and_empty_content(self):
        (self.repo / "bin.dat").write_bytes(b"\x00\n\xff\r\n")
        (self.repo / "empty.txt").write_bytes(b"")
        git.run(self.repo, "add", "-A")
        git.run(self.repo, "commit", "-m", "more")
        sha = git.resolve(self.repo, "HEAD")
        self.assertEqual(git.blobs(self.repo, sha, ["bin.dat", "empty.txt"]),
                         {"bin.dat": b"\x00\n\xff\r\n", "empty.txt": b""})

    def test_batch_rejects_non_regular_entries_like_blob(self):
        for name in ("specs/link.md", "specs/sub"):
            with self.assertRaises(Invalid):
                git.blobs(self.repo, self.sha, ["specs/A.md", name])
            with self.assertRaises(Invalid):
                git.blob(self.repo, self.sha, name)
        with self.assertRaises(Invalid):
            git.blobs(self.repo, self.sha[:12], ["specs/A.md"])
        with self.assertRaises(Blocked):
            git.blobs(self.repo, "2" * 40, ["specs/A.md"])

    def test_children_lists_direct_non_tree_entries_from_one_listing(self):
        with self.counted() as run:
            names = git.children(self.repo, self.sha, "specs")
            git.blob(self.repo, self.sha, "specs/A.md")
        self.assertEqual(sorted(names), ["specs/A.md", "specs/B.md", "specs/link.md", "specs/run.md"])
        self.assertEqual(sum(call.args[1] == "ls-tree" for call in run.call_args_list), 1)
        self.assertEqual(git.children(self.repo, self.sha, "nowhere"), [])
        with self.assertRaises(Invalid):
            git.children(self.repo, self.sha[:12], "specs")

    def test_root_level_names_use_the_root_listing(self):
        self.assertEqual(git.blob(self.repo, self.sha, "top.txt"), b"top")
        self.assertIsNone(git.blob(self.repo, self.sha, "nope.txt"))
        self.assertIsNone(git.blob(self.repo, self.sha, "top.txt/inside"))

    def test_repositories_do_not_share_listings_or_clear_cache_resets(self):
        other = self.repo.parent / "other"
        other.mkdir()
        git.run(other, "init", "-b", "main")
        git.run(other, "config", "user.name", "Fixture")
        git.run(other, "config", "user.email", "fixture@example.test")
        (other / "specs").mkdir()
        (other / "specs" / "A.md").write_text("other")
        git.run(other, "add", "-A")
        git.run(other, "commit", "-m", "x")
        other_sha = git.resolve(other, "HEAD")
        git.blobs(self.repo, self.sha, ["specs/A.md"])
        self.assertEqual(git.blobs(other, other_sha, ["specs/A.md"]), {"specs/A.md": b"other"})
        with self.assertRaises(Blocked):
            git.blobs(other, self.sha, ["specs/A.md"])
        git.clear_cache()
        with self.counted() as run:
            git.blobs(self.repo, self.sha, ["specs/A.md"])
        self.assertTrue(any(call.args[1] == "cat-file" for call in run.call_args_list))

    def test_batch_leaves_no_child_process_even_on_failure(self):
        started = []
        real = subprocess.Popen

        def spy(*args, **kwargs):
            process = real(*args, **kwargs)
            started.append(process)
            return process

        with mock.patch.object(subprocess, "Popen", spy):
            git.blobs(self.repo, self.sha, ["specs/A.md", "top.txt"])
            with mock.patch.object(git, "_FULL_SHA", git._FULL_SHA):
                with self.assertRaises(Blocked):
                    # an object that vanishes between listing and reading
                    git._cache[git._key(self.repo, "listing", self.sha, "ghost")] = {
                        "ghost/x": (b"100644", b"blob", "3" * 40)}
                    git.blobs(self.repo, self.sha, ["ghost/x"])
        self.assertTrue(started)
        self.assertTrue(all(process.poll() is not None for process in started))

    def test_recursive_listing_seeds_reads_below_the_folder(self):
        names = git.files(self.repo, self.sha, "specs")
        self.assertEqual(sorted(names), ["specs/A.md", "specs/B.md", "specs/link.md", "specs/run.md", "specs/sub/deep.md"])
        with self.counted() as run:
            self.assertEqual(git.blob(self.repo, self.sha, "specs/sub/deep.md"), b"deep")
            self.assertEqual(git.blobs(self.repo, self.sha, ["specs/A.md", "specs/absent.md"]),
                             {"specs/A.md": b"alpha", "specs/absent.md": None})
            self.assertEqual(sorted(git.children(self.repo, self.sha, "specs")),
                             ["specs/A.md", "specs/B.md", "specs/link.md", "specs/run.md"])
        self.assertFalse(any(call.args[1] == "ls-tree" for call in run.call_args_list))
        for name in ("specs/link.md", "specs/sub"):
            with self.assertRaises(Invalid):
                git.blob(self.repo, self.sha, name)

    def test_files_on_a_single_file_or_missing_folder_does_not_seed_wrong_listings(self):
        self.assertEqual(git.files(self.repo, self.sha, "top.txt"), ["top.txt"])
        self.assertEqual(git.files(self.repo, self.sha, "nowhere"), [])
        self.assertEqual(git.blob(self.repo, self.sha, "specs/A.md"), b"alpha")
        self.assertIsNone(git.blob(self.repo, self.sha, "nowhere/x"))


class RefSnapshotTests(unittest.TestCase):
    def setUp(self):
        git.clear_cache()
        self.addCleanup(git.clear_cache)
        self.repo = Path(self.enterContext(TemporaryDirectory())) / "repo"
        self.repo.mkdir()
        git.run(self.repo, "init", "-b", "main")
        git.run(self.repo, "config", "user.name", "Fixture")
        git.run(self.repo, "config", "user.email", "fixture@example.test")
        (self.repo / "f.txt").write_text("one")
        git.run(self.repo, "add", "-A")
        git.run(self.repo, "commit", "-m", "one")
        self.first = git.resolve(self.repo, "HEAD")
        git.run(self.repo, "update-ref", "refs/dsdd/findings/p/t/r/a", self.first)
        git.run(self.repo, "update-ref", "refs/dsdd/findings/p/t/r/b", self.first)
        git.run(self.repo, "tag", "-a", "-m", "tag", "v1", self.first)

    def counted(self):
        return mock.patch.object(git, "run", wraps=git.run)

    def test_branch_lookups_use_one_for_each_ref_inside_the_scope_only(self):
        with git.ref_snapshot():
            with self.counted() as run:
                self.assertEqual(git.resolve(self.repo, "refs/heads/main"), self.first)
                self.assertEqual(git.resolve(self.repo, "refs/heads/main"), self.first)
                self.assertIsNone(git.resolve(self.repo, "refs/heads/nope", required=False))
                with self.assertRaises(Blocked):
                    git.resolve(self.repo, "refs/heads/nope")
            self.assertEqual([call.args[1] for call in run.call_args_list], ["for-each-ref"])
        with self.counted() as run:
            git.resolve(self.repo, "refs/heads/main")
        self.assertEqual([call.args[1] for call in run.call_args_list], ["rev-parse"])

    def test_snapshot_is_not_reused_by_a_later_scope(self):
        with git.ref_snapshot():
            self.assertEqual(git.resolve(self.repo, "refs/heads/main"), self.first)
        (self.repo / "f.txt").write_text("two")
        git.run(self.repo, "commit", "-am", "two")
        second = git.run(self.repo, "rev-parse", "HEAD").stdout.decode().strip()
        with git.ref_snapshot():
            self.assertEqual(git.resolve(self.repo, "refs/heads/main"), second)

    def test_names_outside_the_safe_form_and_non_commits_go_to_git(self):
        with git.ref_snapshot():
            with self.counted() as run:
                self.assertEqual(git.resolve(self.repo, "main"), self.first)
                self.assertEqual(git.resolve(self.repo, "HEAD"), self.first)
                self.assertEqual(git.resolve(self.repo, "refs/tags/v1"), self.first)  # annotated tag, peeled by git
            self.assertEqual(sum(call.args[1] == "rev-parse" for call in run.call_args_list), 3)

    def test_refs_by_prefix_match_git_and_abbreviated_sha_still_invalid(self):
        direct = git.refs(self.repo, "refs/dsdd/findings/p/t/r/")
        with git.ref_snapshot():
            self.assertEqual(git.refs(self.repo, "refs/dsdd/findings/p/t/r/"), direct)
            self.assertEqual(git.refs(self.repo, "refs/dsdd/findings/p/t/zzz/"), {})
            with self.assertRaises(Invalid):
                git.blob(self.repo, self.first[:10], "f.txt")
        self.assertEqual(set(direct), {"refs/dsdd/findings/p/t/r/a", "refs/dsdd/findings/p/t/r/b"})

    def test_snapshots_are_per_repository_and_cleared(self):
        other = self.repo.parent / "other"
        other.mkdir()
        git.run(other, "init", "-b", "main")
        with git.ref_snapshot():
            self.assertEqual(git.resolve(self.repo, "refs/heads/main"), self.first)
            self.assertIsNone(git.resolve(other, "refs/heads/main", required=False))
            git.clear_cache()
            with self.counted() as run:
                git.resolve(self.repo, "refs/heads/main")
            self.assertEqual([call.args[1] for call in run.call_args_list], ["for-each-ref"])

    def test_last_commit_seeds_resolution_without_accepting_garbage(self):
        found = git.last_commit(self.repo, "refs/heads/main", "f.txt")
        self.assertEqual(found, self.first)
        with self.counted() as run:
            self.assertEqual(git.resolve(self.repo, found), self.first)
        run.assert_not_called()
        self.assertEqual(git.last_commit(self.repo, "refs/heads/main", "absent.txt"), "")
