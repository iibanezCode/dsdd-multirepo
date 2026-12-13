import json
import multiprocessing
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import mock

from dsdd import deliver, git, proposals, releases, snapshot, storage
from dsdd.errors import Invalid
from dsdd.publish import read_mapping
from dsdd.storage import Store, yaml_bytes


def legacy_delivered(product, head):
    selected = set()
    for name in git.files(product.root, head, "release"):
        if name.startswith("release/") and name.endswith("/release.yaml") and name.count("/") == 2:
            record = read_mapping(product.root, head, name, {})
            if record.get("state") == "delivered":
                selected.update(record.get("proposals", {}))
    return selected


def release(state, refs, stamp, *, size=400, sha="b" * 40):
    return {"state": state, "proposals": {ref: {"revision": "a" * 40} for ref in refs},
            "candidates": {"server": sha}, "matrix": [{"case": f"C-{i:03d}", "mode": "automated"} for i in range(size)],
            "published_at": stamp}


def make_docs(root: Path, records: dict[str, object]) -> SimpleNamespace:
    docs = root / "docs"
    docs.mkdir()
    git.run(docs, "init", "-b", "main")
    git.run(docs, "config", "user.name", "Fixture")
    git.run(docs, "config", "user.email", "fixture@example.test")
    git.run(docs, "commit", "--allow-empty", "-m", "base")
    names = []
    for name, value in records.items():
        path = docs / "release" / name / "release.yaml"
        path.parent.mkdir(parents=True)
        path.write_bytes(value if isinstance(value, bytes) else yaml_bytes(value))
        names.append(f"release/{name}/release.yaml")
    if names:
        git.commit(docs, names, "releases")
    return SimpleNamespace(root=docs, docs=SimpleNamespace(head=lambda: git.resolve(docs, "HEAD")))


def parse_counter():
    real = storage.yaml_data
    calls = []
    def counted(source, name):
        calls.append(name)
        return real(source, name)
    return mock.patch.object(storage, "yaml_data", counted), calls


class Base(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / "state"
        patch = mock.patch.dict(os.environ, {"DSDD_STATE_DIR": str(self.state)})
        patch.start()
        self.addCleanup(patch.stop)
        self.store = Store()

    def cache_files(self):
        return sorted((self.state / "release-index").rglob("*.json")) if self.state.exists() else []


class ReleaseIndexTests(Base):
    def product(self, **extra):
        records = {"v1": release("delivered", ["alpha"], "2026-12-01T10:00:00+00:00", sha="d" * 40),
                   "v2": release("delivered", ["beta", "gamma"], "2026-12-05T10:00:00+00:00"),
                   "v3": release("preview", ["delta"], "2026-12-06T10:00:00+00:00"),
                   "v4": release("blocked", ["eps"], "2026-12-07T10:00:00+00:00"), **extra}
        return make_docs(self.root, records)

    def test_delivered_matches_path_without_index_cold_and_warm(self):
        product = self.product()
        head = product.docs.head()
        expected = legacy_delivered(product, head)
        self.assertEqual(expected, {"alpha", "beta", "gamma"})
        self.assertEqual(proposals.delivered(product, head), expected)
        self.assertEqual(len(self.cache_files()), 4)
        patch, calls = parse_counter()
        with patch:
            self.assertEqual(proposals.delivered(product, head), expected)
        self.assertEqual(calls, [])

    def test_warm_status_does_not_parse_matrices_or_touch_the_repo(self):
        product = self.product()
        head = product.docs.head()
        before = git.text(git.run(product.root, "status", "--porcelain", "--ignored"))
        patch, calls = parse_counter()
        with patch:
            proposals.delivered(product, head)
            cold = len(calls)
            proposals.delivered(product, head)
            proposals.delivered(product, head)
        self.assertEqual(cold, 4)
        self.assertEqual(len(calls), 4)
        self.assertEqual(before, git.text(git.run(product.root, "status", "--porcelain", "--ignored")))

    def test_records_expose_projection_and_published_at_matches_old_path(self):
        product = self.product()
        head = product.docs.head()
        for _ in range(2):
            records = releases.release_records(product, head, read=read_mapping)
            self.assertEqual([r["path"] for r in records], [f"release/v{i}/release.yaml" for i in range(1, 5)])
            self.assertEqual(records[1]["proposals"], ["beta", "gamma"])
            self.assertEqual(records[1]["candidates"], {"server": "b" * 40})
            self.assertEqual(records[0]["candidates"], {"server": "d" * 40})
            self.assertNotIn("matrix", records[0])
            old = [read_mapping(product.root, head, r["path"]) for r in records]
            self.assertEqual([r["published_at"] for r in records], [r["published_at"] for r in old])
            best = lambda items: max((r for r in items if r.get("state") == "delivered"), key=lambda r: r["published_at"])["published_at"]
            self.assertEqual(best(records), best(old))

    def test_impact_picks_last_delivered_release_from_records(self):
        product = self.product()
        product.resolve_repo = lambda name: SimpleNamespace(path=self.root / "missing")
        head = product.docs.head()
        seen = []
        with mock.patch.object(deliver.git, "resolve", side_effect=lambda path, ref, required=True: seen.append(ref)):
            for _ in range(2):
                deliver._impact(product, head, {"server": "c" * 40}, SimpleNamespace(items={}), [])
        self.assertIn("b" * 40, seen)
        self.assertNotIn("d" * 40, seen)

    def test_corrupt_blob_is_not_cached_and_keeps_failing(self):
        product = self.product(zbad=b"broken: [unterminated\n")
        head = product.docs.head()
        for _ in range(2):
            with self.assertRaises(Invalid) as caught:
                proposals.delivered(product, head)
            self.assertEqual(caught.exception.release_path, "release/zbad/release.yaml")
        self.assertEqual(len(self.cache_files()), 4)  # the valid ones only
        for _ in range(2):
            self.assertRaises(Invalid, releases.release_records, product, head, read=read_mapping, strict=True)

    def test_invalid_shape_is_not_cached_and_snapshot_reports_it(self):
        product = self.product(zodd={"proposals": {"zeta": {}}})
        head = product.docs.head()
        for _ in range(2):
            with self.assertRaises(Invalid):
                releases.release_records(product, head, read=read_mapping, strict=True)
        self.assertEqual(len(self.cache_files()), 4)
        # non-strict readers behave as before: the record is returned, never cached
        self.assertEqual(proposals.delivered(product, head), {"alpha", "beta", "gamma"})
        self.assertEqual(len(self.cache_files()), 4)
        product.docs.name = "docs"
        scope = SimpleNamespace(name="fixture", root=product.root, docs=product.docs, actor="Owner",
                                repos={"docs": product.docs})
        with mock.patch.object(snapshot, "_harness", return_value={"version": "0", "commit": None, "local_changes": False, "dirty_hash": None}):
            for _ in range(2):
                data = snapshot.run(scope, consistency=False)
                error = data["components"]["proposals"]["errors"][0]
                self.assertEqual((error["code"], error["scope"]), ("release-unreadable", "release/zodd"))

    def test_failed_cache_writes_are_silent(self):
        product = self.product()
        head = product.docs.head()
        expected = legacy_delivered(product, head)
        (self.root / "file").write_text("not a directory")
        for state in (self.root / "file", self.root / "file" / "nested"):
            with mock.patch.dict(os.environ, {"DSDD_STATE_DIR": str(state)}):
                self.assertEqual(proposals.delivered(product, head), expected)
        readonly = self.root / "ro"
        readonly.mkdir(mode=0o500)
        with mock.patch.dict(os.environ, {"DSDD_STATE_DIR": str(readonly / "sub")}):
            self.assertEqual(proposals.delivered(product, head), expected)
        readonly.chmod(0o700)
        with mock.patch.object(storage, "atomic", side_effect=OSError("disk full")):
            self.assertEqual(proposals.delivered(product, head), expected)

    def test_unreadable_cache_entries_are_rebuilt(self):
        product = self.product()
        head = product.docs.head()
        proposals.delivered(product, head)
        files = self.cache_files()
        files[0].write_text("{not json")
        files[1].write_text(json.dumps({"v": 1, "blob": "0" * 40, "record": {"state": "delivered"}}))
        files[2].write_text(json.dumps({"v": 1, "blob": files[2].stem, "record": {"proposals": "oops"}}))
        patch, calls = parse_counter()
        with patch:
            self.assertEqual(proposals.delivered(product, head), {"alpha", "beta", "gamma"})
        self.assertEqual(len(calls), 3)
        self.assertEqual(json.loads(files[0].read_text())["v"], 1)

    def test_switch_disables_the_cache(self):
        product = self.product()
        head = product.docs.head()
        with mock.patch.object(releases, "ENABLED", False):
            self.assertEqual(proposals.delivered(product, head), {"alpha", "beta", "gamma"})
        with mock.patch.dict(os.environ, {"DSDD_RELEASE_INDEX": "0"}):
            self.assertEqual(proposals.delivered(product, head), {"alpha", "beta", "gamma"})
        self.assertEqual(self.cache_files(), [])

    def test_fake_root_and_mocked_git_fall_back_without_cache(self):
        product = SimpleNamespace(root=Path("/tmp/snapshot-fixture"))
        with mock.patch.object(git, "files", return_value=["release/r/release.yaml", "release/r/x.yaml"]):
            records = releases.release_records(product, "a" * 40, read=lambda *a: {"state": "delivered", "proposals": {"p": 1}})
        self.assertEqual(records, [{"path": "release/r/release.yaml", "state": "delivered", "proposals": ["p"]}])
        self.assertEqual(self.cache_files(), [])

    def test_no_releases(self):
        product = make_docs(self.root, {})
        self.assertEqual(proposals.delivered(product, product.docs.head()), set())

    def test_prepare_style_consumers_share_one_listing_and_parse(self):
        product = self.product()
        records = releases.release_records(product, product.docs.head(), read=read_mapping)
        self.assertEqual(releases.delivered(records), {"alpha", "beta", "gamma"})
        self.assertEqual(releases.previous_candidates(records),
                         {("alpha", "server"): ["d" * 40], ("beta", "server"): ["b" * 40], ("gamma", "server"): ["b" * 40]})


def _worker(args):
    root, head, state = args
    os.environ["DSDD_STATE_DIR"] = state
    from dsdd import proposals as p
    for _ in range(5):
        assert p.delivered(SimpleNamespace(root=Path(root)), head) == {"alpha", "beta", "gamma"}


class ConcurrencyTests(Base):
    def test_concurrent_processes_do_not_corrupt_the_cache(self):
        product = make_docs(self.root, {"v1": release("delivered", ["alpha"], "2026-12-01T10:00:00+00:00", size=2000),
                                        "v2": release("delivered", ["beta", "gamma"], "2026-12-05T10:00:00+00:00", size=2000)})
        head = product.docs.head()
        context = multiprocessing.get_context("spawn")
        with context.Pool(4) as pool:
            pool.map(_worker, [(str(product.root), head, str(self.state))] * 8)
        files = self.cache_files()
        self.assertEqual(len(files), 2)
        for path in files:
            self.assertEqual(json.loads(path.read_text())["blob"], path.stem)
        self.assertEqual(list((self.state / "release-index").rglob("tmp*")), [])
        patch, calls = parse_counter()
        with patch:
            self.assertEqual(proposals.delivered(product, head), {"alpha", "beta", "gamma"})
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
