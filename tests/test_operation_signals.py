"""Real-process tests: a terminated or killed operation never stays unaccounted for."""
from pathlib import Path
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from dsdd import git, ops
from dsdd.storage import Store

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[0] / "src"


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class OperationSignalTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.repo = self.home / "repo"
        self.repo.mkdir()
        git.run(self.repo, "init", "-b", "main")
        git.run(self.repo, "config", "user.name", "Fixture")
        git.run(self.repo, "config", "user.email", "fixture@example.test")
        (self.repo / "suite.py").write_text(
            "import os, pathlib, sys, time\n"
            "pathlib.Path(sys.argv[1]).write_text(str(os.getpid()))\n"
            "time.sleep(300)\n")
        self.sha = git.commit(self.repo, ["suite.py"], "fixture")
        self.state = self.home / "state"
        self.marker = self.home / "suite.pid"
        self.store = Store(self.state)
        self.pids = []

    def tearDown(self):
        for pid in self.pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def launch(self):
        env = dict(os.environ, PYTHONPATH=str(SOURCE), DSDD_STATE_DIR=str(self.state))
        process = subprocess.Popen([sys.executable, str(HERE / "operation_worker.py"), str(self.repo),
                                    str(self.state), self.sha, str(self.marker)], env=env,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.reap, process)
        deadline = time.monotonic() + 20
        while not self.marker.exists() or not self.marker.read_text():
            if process.poll() is not None:
                self.fail("worker exited early: " + "".join(process.communicate()))
            self.assertLess(time.monotonic(), deadline, "suite never started")
            time.sleep(0.05)
        suite_pid = int(self.marker.read_text())
        self.pids.append(suite_pid)
        return process, suite_pid

    @staticmethod
    def reap(process):
        if process.poll() is None:
            process.kill()
        process.communicate()

    def record(self):
        records = [json.loads(path.read_text()) for path in (self.state / "operations").glob("*.json")]
        self.assertEqual(len(records), 1)
        return records[0]

    def attempts(self):
        return [attempt for path in (self.state / "attempts").rglob("index.json")
                for attempt in json.loads(path.read_text())]

    def wait_gone(self, pid):
        deadline = time.monotonic() + 10
        while alive(pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(alive(pid), "suite process survived")

    def assert_clean_interruption(self, process, suite_pid, signum):
        process.send_signal(signum)
        out, err = process.communicate(timeout=30)
        self.assertEqual(process.returncode, 3, out + err)
        self.wait_gone(suite_pid)
        record = self.record()
        self.assertEqual(record["state"], "interrupted")
        self.assertNotIn("result", record)
        self.assertEqual([attempt["state"] for attempt in self.attempts()], ["interrupted"])
        self.assertEqual(self.store.lock_state(f"operation/{record['id']}"), "free")
        trees = [tree.path for tree in git.worktrees(self.repo)]
        self.assertEqual([path.resolve() for path in trees], [self.repo])
        leftovers = list((self.state / "worktrees").glob("checkout-*"))
        self.assertEqual(leftovers, [])
        self.assertNotIn("Traceback", err)

    def test_sigterm_interrupts_suite_attempt_and_removes_worktree(self):
        process, pid = self.launch()
        self.assert_clean_interruption(process, pid, signal.SIGTERM)

    def test_sighup_interrupts_suite_attempt_and_removes_worktree(self):
        process, pid = self.launch()
        self.assert_clean_interruption(process, pid, signal.SIGHUP)

    def test_sigkill_leaves_a_detectable_and_removable_orphan(self):
        process, pid = self.launch()
        record = self.record()
        self.assertEqual(self.store.lock_state(f"operation/{record['id']}"), "held")
        self.assertFalse(self.store.orphaned(record))
        process.kill()
        process.wait()
        # The kernel released the flock with the process.
        record = self.record()
        self.assertEqual(record["state"], "running")
        self.assertTrue(self.store.orphaned(record, age_fallback=False))
        self.assertEqual([op["state"] for op in self.store.operations(self.repo)], ["interrupted"])
        plan = ops.prune(self.store, self.repo.resolve())
        self.assertEqual([item["id"] for item in plan["candidates"]], [record["id"]])
        self.assertTrue((self.state / "operations" / f"{record['id']}.json").exists())
        done = ops.prune(self.store, self.repo.resolve(), apply=True)
        self.assertEqual([item["id"] for item in done["archived"]], [record["id"]])
        self.assertFalse((self.state / "operations" / f"{record['id']}.json").exists())
        archived = list((self.state / "operations-archive").glob(f"*-running/{record['id']}.json"))
        self.assertEqual(len(archived), 1)
        ops.restore(self.store, self.repo.resolve(), record["id"])
        self.assertTrue((self.state / "operations" / f"{record['id']}.json").exists())


if __name__ == "__main__":
    unittest.main()
