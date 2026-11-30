from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import subprocess
import unittest

from dsdd import agents
from dsdd.errors import Blocked
from dsdd.storage import Store


COMPLETE = {"status": "complete", "summary": "Verified", "files": [], "questions": [], "findings": []}


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(self.root / "state")
        self.operation = self.store.operation(self.store.start("plan", [], self.root, self.root))
        self.enterContext(patch("dsdd.agents.shutil.which", return_value="/fixture/provider"))

    def test_codex_structure_model_effort_logs_and_cache(self):
        def fake(args, **kwargs):
            self.assertIn("read-only", args)
            self.assertIn("test-model", args)
            self.assertIn('model_reasoning_effort="high"', args)
            self.assertIn("inputs", json.loads(kwargs["input"]))
            Path(args[args.index("-o") + 1]).write_text(json.dumps(COMPLETE))
            return subprocess.CompletedProcess(args, 0,
                '{"type":"turn.completed","usage":{"input_tokens":20,"output_tokens":5}}\n', "")

        config = agents.settings({"codex": {"model": "baseline", "roles": {
            "plan-verifier": {"model": "test-model", "effort": "high"},
        }}}, "codex", "plan-verifier")
        with patch("dsdd.agents.subprocess.run", side_effect=fake) as runner:
            for _ in range(2):
                result = agents.invoke(self.store, self.operation, config, "plan-verifier", {"sha": "abc"}, self.root)
                self.assertEqual(result, COMPLETE)
        self.assertEqual(runner.call_count, 1)
        self.assertEqual(self.operation["calls"][0]["usage"]["input_tokens"], 20)

    def test_claude_invalid_result_does_not_checkpoint_success(self):
        def fake(args, **kwargs):
            self.assertIn("--json-schema", args)
            self.assertIn("plan", args)
            self.assertNotIn("--model", args)
            return subprocess.CompletedProcess(args, 0, '{"structured_output":{"status":"complete"}}', "")

        config = agents.settings({}, "claude", "spec-verifier")
        with patch("dsdd.agents.subprocess.run", side_effect=fake), self.assertRaisesRegex(Blocked, "invalid"):
            agents.invoke(self.store, self.operation, config, "spec-verifier", {}, self.root)
        self.assertNotIn("spec-verifier", self.operation["steps"])
        self.assertTrue(Path(self.operation["calls"][0]["log"]).is_file())

    def test_question_keeps_stable_identity_for_resume(self):
        response = dict(COMPLETE, status="questions", questions=[
            {"id": "contract", "question": "Which contract?", "evidence": "Two versions",
             "recommendation": "Use the frozen version"}
        ])
        self.operation["steps"]["plan-verifier"] = {"fingerprint": "stable", "result": response}
        with self.assertRaisesRegex(Blocked, "Which contract"):
            agents.completed(response, self.operation, "plan-verifier")
        self.assertEqual(self.operation["pending"]["id"], "contract")
        self.assertEqual(self.operation["pending"]["fingerprint"], "stable")
