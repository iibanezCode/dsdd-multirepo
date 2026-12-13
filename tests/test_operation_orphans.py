from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import json
import unittest

from dsdd import cli, ops, snapshot_derived
from dsdd.errors import Blocked, Invalid
from dsdd.storage import ORPHAN_AGE_MINUTES, Store, now
from snapshot_schema_support import validate

SCHEMA = json.loads((Path(__file__).resolve().parents[1] / "reference" / "snapshot-schema.json").read_text())


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.store = Store(self.root / "state")
        self.parser = cli._parser()

    def make(self, argv, *, state="blocked", **fields):
        args = self.parser.parse_args(["--root", str(self.root), "--json", *argv])
        operation = self.store.start(args.command, ["--root", str(self.root), "--json", *argv], Path("/tmp"),
                                     self.root, task=cli._operation_task(args), supersede_key=cli._supersede_key(args))
        record = self.store.operation(operation)
        record.update(state=state, **fields)
        self.store.save_operation(record)
        return operation

    def state(self, operation):
        return self.store.operation(operation)["state"]

    def supersede(self, new, argv):
        args = self.parser.parse_args(["--root", str(self.root), "--json", *argv])
        cli._supersede(self.store, self.parser, self.root, new, cli._supersede_key(args))

    def main(self, *argv):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--root", str(self.root), "--state-dir", str(self.store.path), "--json", *argv])
        text = out.getvalue()
        return code, json.loads(text) if text.strip().startswith("{") else text + err.getvalue()

    def age(self, operation, minutes):
        record = self.store.operation(operation)
        record["updated"] = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
        self.store.write(f"operations/{operation}.json", record)

    def lock_file(self, operation):
        """Create the lock file and release it: the state a dead process leaves."""
        with self.store.lock(f"operation/{operation}", wait=False):
            pass


class OrphanDetectionTests(Base):
    def test_free_lock_is_orphaned_held_lock_is_alive_missing_file_is_alive(self):
        op = self.make(["deliver", "r1", "--propose", "a"], state="running")
        record = self.store.operation(op)
        self.assertEqual(self.store.lock_state(f"operation/{op}"), "absent")
        self.assertFalse(self.store.orphaned(record))
        self.assertFalse((self.store.path / "locks").exists())  # probing never creates anything
        self.lock_file(op)
        self.assertEqual(self.store.lock_state(f"operation/{op}"), "free")
        self.assertTrue(self.store.orphaned(record))
        with self.store.lock(f"operation/{op}", wait=False):
            self.assertEqual(self.store.lock_state(f"operation/{op}"), "held")
            self.assertFalse(self.store.orphaned(record))
        self.assertTrue(self.store.orphaned(record))

    def test_only_running_records_can_be_orphans(self):
        op = self.make(["deliver", "r1", "--propose", "a"], state="blocked")
        self.lock_file(op)
        self.assertFalse(self.store.orphaned(self.store.operation(op)))

    def test_age_fallback_only_applies_without_a_lock_file(self):
        stale = self.make(["deliver", "r1", "--propose", "a"], state="running")
        self.age(stale, ORPHAN_AGE_MINUTES + 5)
        self.assertTrue(self.store.orphaned(self.store.operation(stale)))
        self.assertFalse(self.store.orphaned(self.store.operation(stale), age_fallback=False))
        young = self.make(["deliver", "r2", "--propose", "a"], state="running")
        self.age(young, ORPHAN_AGE_MINUTES - 5)
        self.assertFalse(self.store.orphaned(self.store.operation(young)))
        held = self.make(["deliver", "r3", "--propose", "a"], state="running")
        self.age(held, ORPHAN_AGE_MINUTES + 5)
        with self.store.lock(f"operation/{held}", wait=False):
            self.assertFalse(self.store.orphaned(self.store.operation(held)))

    def test_status_and_snapshot_show_an_orphan_as_interrupted_without_writing(self):
        orphan = self.make(["plan", "alpha", "T01", "server"], state="running")
        self.lock_file(orphan)
        alive = self.make(["plan", "alpha", "T02", "server"], state="running")
        before = {path.name: path.read_bytes() for path in (self.store.path / "operations").glob("*.json")}
        self.assertEqual({op["id"]: op["state"] for op in self.store.operations(self.root)},
                         {orphan: "interrupted", alive: "running"})
        result = {"generated_at": now(), "operations": []}
        with self.store.lock(f"operation/{alive}", wait=False):
            snapshot_derived._operations(SimpleNamespace(root=self.root), self.store, result, {}, lambda *a: None)
        kinds = {op["id"]: (op["state"], op["kind"]) for op in result["operations"]}
        self.assertEqual(kinds, {orphan: ("running", "interrupted"), alive: ("running", "running")})
        validate(result["operations"], SCHEMA["properties"]["operations"], SCHEMA)
        after = {path.name: path.read_bytes() for path in (self.store.path / "operations").glob("*.json")}
        self.assertEqual(before, after)


class SupersedeKeyTests(Base):
    def test_start_stores_the_key_and_old_records_without_it_still_match(self):
        op = self.make(["deliver", "r1", "--propose", "a"])
        self.assertEqual(self.store.operation(op)["supersede_key"], "deliver/r1")
        self.assertEqual(self.store.operation(self.make(["plan", "a", "T01", "s"]))["task"], "a/T01/s")
        legacy = self.make(["deliver", "r1", "--propose", "a"])
        record = self.store.operation(legacy)
        record.pop("supersede_key")
        record["task"] = None
        self.store.write(f"operations/{legacy}.json", record)
        new = self.make(["deliver", "r1", "--propose", "a"], state="running")
        self.supersede(new, ["deliver", "r1", "--propose", "a"])
        self.assertEqual((self.state(op), self.state(legacy)), ("superseded", "superseded"))

    def test_deliveries_of_different_releases_do_not_replace_each_other(self):
        first = self.make(["deliver", "r1", "--propose", "a"])
        other = self.make(["deliver", "r2", "--propose", "a"])
        new = self.make(["deliver", "r1", "--propose", "a", "--retry"], state="running")
        self.supersede(new, ["deliver", "r1", "--propose", "a"])
        self.assertEqual(self.state(first), "superseded")
        self.assertEqual(self.state(other), "blocked")

    def test_review_does_not_retire_a_propose_of_the_same_ref(self):
        propose = self.make(["propose", "ref-1"])
        review = self.make(["review", "ref-1"])
        other = self.make(["propose", "ref-2"])
        new = self.make(["review", "ref-1", "--reason", "x"], state="running")
        self.supersede(new, ["review", "ref-1"])
        self.assertEqual(self.state(review), "superseded")
        self.assertEqual(self.state(propose), "blocked")
        self.assertEqual(self.state(other), "blocked")
        newer = self.make(["propose", "ref-1"], state="running")
        self.supersede(newer, ["propose", "ref-1"])
        self.assertEqual(self.state(propose), "superseded")

    def test_specs_are_keyed_by_module_and_inventory_has_no_key(self):
        one = self.make(["specs", "AUTH"])
        two = self.make(["specs", "BILL"])
        new = self.make(["specs", "AUTH", "--close"], state="running")
        self.supersede(new, ["specs", "AUTH"])
        self.assertEqual((self.state(one), self.state(two)), ("superseded", "blocked"))
        self.assertIsNone(cli._supersede_key(self.parser.parse_args(["specs"])))

    def test_task_commands_keep_replacing_each_other(self):
        plan = self.make(["plan", "a", "T01", "s"])
        new = self.make(["implement", "a", "T01", "s"], state="running")
        self.supersede(new, ["implement", "a", "T01", "s"])
        self.assertEqual(self.state(plan), "superseded")

    def test_waiting_operation_with_a_live_skill_request_is_not_replaced(self):
        live = self.make(["plan", "a", "T01", "s"], state="waiting-role", pending_role={"id": "x"})
        stale = self.make(["plan", "a", "T01", "s"], state="waiting-role", pending_role={"id": "y"})
        self.age(stale, 31)
        new = self.make(["plan", "a", "T01", "s"], state="running")
        self.supersede(new, ["plan", "a", "T01", "s"])
        self.assertEqual(self.state(live), "waiting-role")
        self.assertEqual(self.state(stale), "superseded")

    def test_orphaned_running_operation_is_replaced_but_a_live_one_is_not(self):
        dead = self.make(["deliver", "r1", "--propose", "a"], state="running")
        self.lock_file(dead)
        live = self.make(["deliver", "r1", "--propose", "a"], state="running")
        new = self.make(["deliver", "r1", "--propose", "a"], state="running")
        with self.store.lock(f"operation/{live}", wait=False):
            self.supersede(new, ["deliver", "r1", "--propose", "a"])
        self.assertEqual((self.state(dead), self.state(live)), ("superseded", "running"))

    def test_unparseable_args_without_keys_are_left_alone(self):
        old = self.make(["deliver", "r1", "--propose", "a"])
        record = self.store.operation(old)
        record.update(args=["--no-such-flag"], supersede_key=None, task=None)
        self.store.write(f"operations/{old}.json", record)
        new = self.make(["deliver", "r1", "--propose", "a"], state="running")
        self.supersede(new, ["deliver", "r1", "--propose", "a"])
        self.assertEqual(self.state(old), "blocked")

    def test_resume_of_a_replaced_operation_names_its_replacement(self):
        old = self.make(["deliver", "r1", "--propose", "a"])
        new = self.make(["deliver", "r1", "--propose", "a"], state="running")
        self.supersede(new, ["deliver", "r1", "--propose", "a"])
        code, out = self.main("resume", old)
        self.assertEqual(code, 3)
        self.assertIn(new, out["error"])
        manual = self.make(["propose", "p"])
        ops.cancel(self.store, self.root, manual)
        code, out = self.main("resume", manual)
        self.assertIn("cancelled manually", out["error"])


class ExceptionTests(Base):
    def run_op(self, dispatch, *argv, patches=()):
        product = SimpleNamespace(root=self.root)
        with patch.object(cli.workspace, "discover", return_value=product), \
                patch.object(cli.workspace, "require_external_state"), \
                patch.object(cli, "_dispatch", dispatch):
            return self.main(*(argv or ("implement", "alpha", "T01", "server")))

    def records(self):
        return [json.loads(p.read_text()) for p in (self.store.path / "operations").glob("*.json")]

    def test_unexpected_exception_marks_the_operation_blocked_with_traceback(self):
        def boom(*args):
            raise RuntimeError("kaboom")
        code, out = self.run_op(boom)
        self.assertEqual(code, 4)
        self.assertIn("kaboom", out["error"])
        [record] = self.records()
        self.assertEqual(record["state"], "blocked")
        self.assertIn("kaboom", record["blocker"])
        self.assertIn("RuntimeError", record["traceback"])
        self.assertEqual(out["operation"], record["id"])

    def test_unserializable_result_does_not_leave_the_record_running(self):
        code, out = self.run_op(lambda *args: {"state": "ok", "value": object()})
        self.assertEqual(code, 4)
        [record] = self.records()
        self.assertEqual(record["state"], "blocked")
        self.assertNotIn("result", record)

    def test_failing_final_save_falls_back_to_a_minimal_blocked_record(self):
        real = Store.save_operation
        calls = []

        def flaky(store, record):
            calls.append(record["state"])
            if record["state"] == "complete":
                raise OSError("disk full")
            return real(store, record)
        with patch.object(Store, "save_operation", flaky):
            code, out = self.run_op(lambda *args: {"state": "ok"})
        self.assertEqual(code, 4)
        self.assertEqual(calls, ["running", "complete", "blocked"])
        [record] = self.records()
        self.assertEqual(record["state"], "blocked")
        self.assertNotIn("result", record)

    def test_exception_while_superseding_does_not_leave_a_running_record(self):
        with patch.object(cli, "_supersede", side_effect=RuntimeError("scan failed")):
            code, out = self.run_op(lambda *args: {"state": "ok"})
        self.assertEqual(code, 4)
        [record] = self.records()
        self.assertEqual(record["state"], "blocked")
        self.assertIn("scan failed", record["traceback"])

    def test_keyboard_interrupt_is_interrupted_not_complete(self):
        def stop(*args):
            raise KeyboardInterrupt
        code, out = self.run_op(stop)
        self.assertEqual(code, 3)
        [record] = self.records()
        self.assertEqual(record["state"], "interrupted")


class OpsCommandTests(Base):
    def setUp(self):
        super().setUp()
        self.product = SimpleNamespace(root=self.root)

    def listed(self):
        return {row["id"]: row for row in ops.run(self.product, self.store)["operations"]}

    def archive(self):
        return sorted(p.relative_to(self.store.path).as_posix()
                      for p in (self.store.path / "operations-archive").glob("*/*.json"))

    def test_list_shows_unfinished_operations_with_orphans_as_interrupted(self):
        blocked = self.make(["deliver", "r1", "--propose", "a"], blocker="Check the matrix\nmore")
        orphan = self.make(["propose", "p"], state="running")
        self.lock_file(orphan)
        done = self.make(["review", "p"], state="complete")
        self.make(["plan", "a", "T01", "s"], state="superseded")
        rows = self.listed()
        self.assertEqual(set(rows), {blocked, orphan})
        self.assertEqual(rows[orphan]["kind"], "interrupted")
        self.assertTrue(rows[orphan]["orphaned"])
        self.assertEqual(rows[blocked]["reason"], "Check the matrix")
        self.assertEqual(rows[blocked]["key"], "deliver/r1")
        self.assertNotIn(done, rows)

    def test_prune_dry_run_changes_nothing_and_apply_archives_only_dead_work(self):
        blocked = self.make(["deliver", "r1", "--propose", "a"])
        waiting = self.make(["plan", "a", "T01", "s"], state="waiting-role", pending_role={"id": "x"})
        orphan = self.make(["propose", "p"], state="running")
        self.lock_file(orphan)
        live = self.make(["review", "p"], state="running")
        no_lock = self.make(["specs", "AUTH"], state="running")
        self.age(no_lock, ORPHAN_AGE_MINUTES + 10)
        complete = self.make(["propose", "q"], state="complete", result={"state": "ok"})
        foreign = self.make(["propose", "z"])
        record = self.store.operation(foreign)
        record["product"] = "/elsewhere"
        self.store.write(f"operations/{foreign}.json", record)
        before = sorted(p.name for p in (self.store.path / "operations").glob("*.json"))
        with self.store.lock(f"operation/{live}", wait=False):
            plan = ops.run(self.product, self.store, prune_flag=True)
            self.assertTrue(plan["dry_run"])
            self.assertEqual({item["id"] for item in plan["candidates"]}, {blocked, orphan})
            reasons = {item["id"]: item["reason"] for item in plan["skipped"]}
            self.assertIn("--force", reasons[waiting])
            self.assertIn("live or unverifiable", reasons[live])
            self.assertIn("live or unverifiable", reasons[no_lock])  # no lock file: never touched
            self.assertEqual(sorted(p.name for p in (self.store.path / "operations").glob("*.json")), before)
            self.assertEqual(self.archive(), [])
            applied = ops.run(self.product, self.store, prune_flag=True, yes=True)
        self.assertFalse(applied["dry_run"])
        day = datetime.now().date().isoformat()
        self.assertEqual(self.archive(), sorted([f"operations-archive/{day}-blocked/{blocked}.json",
                                                 f"operations-archive/{day}-running/{orphan}.json"]))
        remaining = {p.stem for p in (self.store.path / "operations").glob("*.json")}
        self.assertEqual(remaining, {waiting, live, no_lock, complete, foreign})
        self.assertEqual(self.state(complete), "complete")

    def test_prune_dry_run_only_hints_when_there_is_something_to_archive(self):
        empty = ops.run(self.product, self.store, prune_flag=True)
        self.assertEqual(empty["candidates"], [])
        self.assertNotIn("hint", empty)
        self.make(["deliver", "r1", "--propose", "a"])
        self.assertIn("hint", ops.run(self.product, self.store, prune_flag=True))

    def test_force_archives_operations_with_a_skill_request(self):
        waiting = self.make(["plan", "a", "T01", "s"], state="waiting-role", pending_role={"id": "x"})
        result = ops.run(self.product, self.store, prune_flag=True, yes=True, force=True)
        self.assertEqual([item["id"] for item in result["archived"]], [waiting])

    def test_restore_moves_the_record_back_unchanged(self):
        blocked = self.make(["deliver", "r1", "--propose", "a"], blocker="x")
        original = (self.store.path / "operations" / f"{blocked}.json").read_bytes()
        ops.run(self.product, self.store, prune_flag=True, yes=True)
        self.assertFalse((self.store.path / "operations" / f"{blocked}.json").exists())
        self.assertEqual(ops.run(self.product, self.store, restore_id=blocked)["restored"], blocked)
        self.assertEqual((self.store.path / "operations" / f"{blocked}.json").read_bytes(), original)
        self.assertEqual(self.archive(), [])
        with self.assertRaises(Invalid):
            ops.run(self.product, self.store, restore_id=blocked)

    def test_restore_refuses_another_product_and_existing_records(self):
        blocked = self.make(["deliver", "r1", "--propose", "a"])
        ops.run(self.product, self.store, prune_flag=True, yes=True)
        with self.assertRaises(Invalid):
            ops.run(SimpleNamespace(root=self.root / "other"), self.store, restore_id=blocked)
        self.store.write(f"operations/{blocked}.json", {"id": blocked})
        with self.assertRaises(Blocked):
            ops.run(self.product, self.store, restore_id=blocked)

    def test_cancel_marks_superseded_by_manual_and_refuses_live_work(self):
        blocked = self.make(["deliver", "r1", "--propose", "a"])
        live = self.make(["review", "p"], state="running")
        waiting = self.make(["plan", "a", "T01", "s"], state="waiting-role", pending_role={"id": "x"})
        self.assertEqual(ops.run(self.product, self.store, cancel_id=blocked), {"cancelled": blocked})
        record = self.store.operation(blocked)
        self.assertEqual((record["state"], record["superseded_by"]), ("superseded", "manual"))
        with self.store.lock(f"operation/{live}", wait=False), self.assertRaises(Blocked):
            ops.run(self.product, self.store, cancel_id=live)
        with self.assertRaises(Blocked):
            ops.run(self.product, self.store, cancel_id=waiting)
        ops.run(self.product, self.store, cancel_id=waiting, force=True)
        self.assertEqual(self.state(waiting), "superseded")
        with self.assertRaises(Invalid):
            ops.run(self.product, self.store, cancel_id="0" * 16)

    def test_flags_are_validated(self):
        with self.assertRaises(Invalid):
            ops.run(self.product, self.store, yes=True)
        with self.assertRaises(Invalid):
            ops.run(self.product, self.store, prune_flag=True, cancel_id="0" * 16)

    def test_ops_command_does_not_create_an_operation_or_the_registry_lock(self):
        self.make(["deliver", "r1", "--propose", "a"])
        before = sorted(p.name for p in (self.store.path / "operations").glob("*.json"))
        with patch.object(cli.workspace, "discover", return_value=self.product), \
                patch.object(cli.workspace, "require_external_state"):
            code, out = self.main("ops")
            self.assertEqual(code, 0)
            self.assertEqual(len(out["operations"]), 1)
            code, out = self.main("ops", "--prune")
            self.assertTrue(out["dry_run"])
        self.assertEqual(sorted(p.name for p in (self.store.path / "operations").glob("*.json")), before)
        self.assertFalse((self.store.path / "locks").exists())


if __name__ == "__main__":
    unittest.main()
