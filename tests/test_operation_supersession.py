from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import json
import unittest

from dsdd import cli, snapshot_derived
from dsdd.storage import Store, now


class OperationSupersessionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.store = Store(self.root / "state")
        self.parser = cli._parser()

    def args(self, proposal="alpha", task="T01", repo="server", command="plan"):
        return ["--root", str(self.root), "--json", command, proposal, task, repo]

    def start(self, *, state="running", proposal="alpha", task="T01", repo="server", command="plan"):
        operation = self.store.start(command, self.args(proposal, task, repo, command), Path("/tmp"),
                                     self.root, task=f"{proposal}/{task}/{repo}")
        record = self.store.operation(operation)
        record["state"] = state
        self.store.save_operation(record)
        return operation

    def state(self, operation):
        return self.store.operation(operation)["state"]

    def test_new_operation_supersedes_unfinished_attempts_for_the_same_task(self):
        blocked = self.start(state="blocked")
        waiting = self.start(state="waiting-role", command="implement")
        interrupted = self.start(state="interrupted")
        running = self.start(state="running")
        other_task = self.start(state="blocked", task="T02")
        other_proposal = self.start(state="blocked", proposal="beta")
        new = self.start(state="running")

        cli._supersede(self.store, self.parser, self.root, new, "alpha/T01/server")

        self.assertEqual(self.state(blocked), "superseded")
        self.assertEqual(self.state(waiting), "superseded")
        self.assertEqual(self.state(interrupted), "superseded")
        self.assertEqual(self.state(running), "running")
        self.assertEqual(self.state(other_task), "blocked")
        self.assertEqual(self.state(other_proposal), "blocked")
        self.assertEqual(self.state(new), "running")
        record = self.store.operation(blocked)
        self.assertEqual(record["superseded_by"], new)
        self.assertIn("superseded_at", record)

    def test_records_without_task_fall_back_to_args_and_unparseable_args_are_kept(self):
        legacy = self.start(state="blocked")
        broken = self.start(state="blocked")
        for operation, update in ((legacy, {"task": None}), (broken, {"task": None, "args": ["--bogus"]})):
            record = self.store.operation(operation)
            record.pop("supersede_key", None)
            record.update(update)
            self.store.write(f"operations/{operation}.json", record)
        new = self.start(state="running")
        with redirect_stderr(StringIO()):
            cli._supersede(self.store, self.parser, self.root, new, "alpha/T01/server")
        self.assertEqual(self.state(legacy), "superseded")
        self.assertEqual(self.state(broken), "blocked")

    def test_superseded_operations_are_not_listed(self):
        old = self.start(state="blocked")
        new = self.start(state="running")
        cli._supersede(self.store, self.parser, self.root, new, "alpha/T01/server")
        listed = {operation["id"] for operation in self.store.operations(self.root)}
        self.assertNotIn(old, listed)
        self.assertIn(new, listed)

    def test_malformed_or_invalid_records_do_not_block_supersession(self):
        broken = self.store.path / "operations" / "broken.json"
        broken.parent.mkdir(parents=True, exist_ok=True)
        broken.write_text("{not json", encoding="utf-8")
        foreign = self.store.path / "operations" / "foreign.json"
        foreign.write_text(json.dumps({"id": "foreign", "args": [], "product": "/elsewhere",
                                       "state": "blocked"}), encoding="utf-8")
        old = self.start(state="blocked")
        new = self.start(state="running")
        cli._supersede(self.store, self.parser, self.root, new, "alpha/T01/server")
        self.assertEqual(self.state(old), "superseded")
        self.assertEqual(json.loads(foreign.read_text()), {"id": "foreign", "args": [],
                                                           "product": "/elsewhere", "state": "blocked"})

    def test_starting_an_operation_supersedes_before_dispatch(self):
        old = self.start(state="blocked")
        product = SimpleNamespace(root=self.root)
        out, err = StringIO(), StringIO()
        with patch.object(cli.workspace, "discover", return_value=product), \
                patch.object(cli.workspace, "require_external_state"), \
                patch.object(cli, "_dispatch", return_value={"state": "ok"}):
            with redirect_stdout(out), redirect_stderr(err):
                code = cli.main(["--root", str(self.root), "--state-dir", str(self.store.path),
                                 "--json", "implement", "alpha", "T01", "server"])
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        self.assertEqual(self.state(old), "superseded")

    def test_resume_refuses_a_superseded_operation(self):
        old = self.start(state="blocked")
        new = self.start(state="running")
        cli._supersede(self.store, self.parser, self.root, new, "alpha/T01/server")
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--root", str(self.root), "--state-dir", str(self.store.path),
                             "--json", "resume", old])
        self.assertEqual(code, 3, out.getvalue() + err.getvalue())
        self.assertIn("superseded", json.loads(out.getvalue())["error"])

    def test_snapshot_ignores_superseded_and_uses_the_stored_task_key(self):
        old = self.start(state="blocked")
        replacement = self.start(state="running")
        cli._supersede(self.store, self.parser, self.root, replacement, "alpha/T01/server")
        record = self.store.operation(replacement)
        record["state"] = "complete"
        self.store.save_operation(record)
        latest = self.start(state="blocked", command="implement")
        result = {"generated_at": now(), "operations": []}
        rows = {"alpha/T01/server": {"key": "alpha/T01/server"}}
        snapshot_derived._operations(SimpleNamespace(root=self.root), self.store, result, rows,
                                     lambda *args: None)
        self.assertEqual([operation["id"] for operation in result["operations"]], [latest])
        self.assertEqual(rows["alpha/T01/server"]["operations"], [latest])
        self.assertNotIn(old, [operation["id"] for operation in result["operations"]])


if __name__ == "__main__":
    unittest.main()
