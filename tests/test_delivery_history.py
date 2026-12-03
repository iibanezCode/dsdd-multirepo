from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dsdd import git
from dsdd.deliver import _candidate_plans
from dsdd.errors import Blocked
from dsdd.storage import yaml_bytes
from dsdd.workspace import Product, Repo


class DeliveryHistoryTests(unittest.TestCase):
    def excluded_work(self, root):
        for name in ("docs", "code"):
            path = root / name
            path.mkdir()
            git.run(path, "init", "-b", "main")
            git.run(path, "config", "user.name", "Fixture")
            git.run(path, "config", "user.email", "fixture@example.test")
            (path / "base.txt").write_text("base\n")
            git.commit(path, ["base.txt"], "base")
        docs = Repo("docs", root / "docs", "refs/heads/main", "docs", ())
        code = Repo("code", root / "code", "refs/heads/main", "python", ("API",))
        product = Product(docs.path, "fixture", docs, {"docs": docs, "code": code}, "Owner")
        before = product.heads()
        path = code.path
        for index in (1, 2):
            (path / f"excluded{index}.py").write_text(f"secret{index} = True\n")
            git.commit(path, [f"excluded{index}.py"], f"implement {index}")
        tested = git.resolve(path, "HEAD")
        plan_path = path / "docs/plans/excluded/T01/plan.yaml"
        plan_path.parent.mkdir(parents=True)
        plan_path.write_bytes(yaml_bytes({"state": "implemented", "base": before["code"], "tested": tested}))
        record = git.commit(path, [str(plan_path.relative_to(path))], "record")
        git.run(path, "update-ref", f"refs/dsdd/provenance/excluded/T01/code/{record}", record)
        git.run(path, "checkout", "-b", "clean", before["code"])
        return product, before, tested

    def candidate(self, product):
        return {"docs": git.resolve(product.docs.path, "HEAD"),
                "code": git.resolve(product.resolve_repo("code").path, "clean")}

    def test_transported_excluded_work_without_its_provenance_is_blocked(self):
        for rewrite in (False, True):
            with self.subTest(rewrite=rewrite):
                root = Path(self.enterContext(TemporaryDirectory()))
                product, before, tested = self.excluded_work(root)
                path = product.resolve_repo("code").path
                self.assertEqual(_candidate_plans(product, [], self.candidate(product)), [])
                if rewrite:
                    diff = git.run(path, "diff", before["code"], tested).stdout
                    git.run(path, "apply", "--index", data=diff)
                    git.commit(path, ["excluded1.py", "excluded2.py"], "rewrite excluded work")
                else:
                    git.run(path, "cherry-pick", tested)
                candidate = self.candidate(product)
                with self.assertRaisesRegex(Blocked, "transported excluded"):
                    _candidate_plans(product, [], candidate)
                prior = {("excluded", "code"): [candidate["code"]]}
                self.assertEqual(_candidate_plans(product, [], candidate, prior), [])

    def test_excluded_work_without_its_plan_blocks_for_insufficient_provenance(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        for name in ("docs", "code"):
            path = root / name
            path.mkdir()
            git.run(path, "init", "-b", "main")
            git.run(path, "config", "user.name", "Fixture")
            git.run(path, "config", "user.email", "fixture@example.test")
            git.run(path, "commit", "--allow-empty", "-m", "base")
        docs = Repo("docs", root / "docs", "refs/heads/main", "docs", ())
        code = Repo("code", root / "code", "refs/heads/main", "python", ("API",))
        product = Product(docs.path, "fixture", docs, {"docs": docs, "code": code}, "Owner")
        with git.isolated(code.path, code.head(), root / "worktrees") as side:
            (side / "orphan.py").write_text("orphan = True\n")
            orphan = git.commit(side, ["orphan.py"], "excluded code without its plan")
        git.run(code.path, "update-ref", f"refs/dsdd/provenance/excluded/T01/code/{orphan}", orphan)
        with self.assertRaisesRegex(Blocked, "insufficient provenance"):
            _candidate_plans(product, [], product.heads())

    def test_removed_plan_remains_visible_in_history(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        for name in ("docs", "code"):
            path = root / name
            path.mkdir()
            git.run(path, "init", "-b", "main")
            git.run(path, "config", "user.name", "Fixture")
            git.run(path, "config", "user.email", "fixture@example.test")
            git.run(path, "commit", "--allow-empty", "-m", "base")
        docs = Repo("docs", root / "docs", "refs/heads/main", "docs", ())
        code = Repo("code", root / "code", "refs/heads/main", "python", ("API",))
        product = Product(docs.path, "fixture", docs, {"docs": docs, "code": code}, "Owner")
        before = product.heads()
        path = code.path / "docs/plans/excluded/T01/plan.yaml"
        path.parent.mkdir(parents=True)
        path.write_bytes(yaml_bytes({"state": "implemented"}))
        (code.path / "feature.py").write_text("enabled = True\n")
        implemented = git.commit(code.path, [str(path.relative_to(code.path)), "feature.py"], "implement task")
        git.run(code.path, "revert", "--no-edit", implemented)
        reverted = product.heads()
        with self.assertRaisesRegex(Blocked, "history contains excluded"):
            _candidate_plans(product, [], reverted)
        git.run(code.path, "revert", "--no-edit", "HEAD")
        path.unlink()
        git.commit(code.path, [str(path.relative_to(code.path))], "remove plan")
        candidate = product.heads()
        self.assertEqual(_candidate_plans(product, [], before), [])
        with self.assertRaisesRegex(Blocked, "history contains excluded"):
            _candidate_plans(product, [], candidate)
        prior = {("excluded", "code"): [candidate["code"]]}
        self.assertEqual(_candidate_plans(product, [], candidate, prior), [])
        (code.path / "later.py").write_text("later = True\n")
        later_code = git.commit(code.path, ["later.py"], "new work")
        path.write_bytes(yaml_bytes({"state": "implemented", "tested": later_code}))
        git.commit(code.path, [str(path.relative_to(code.path))], "new implementation record")
        with self.assertRaisesRegex(Blocked, "history contains excluded"):
            _candidate_plans(product, [], product.heads(), prior)
