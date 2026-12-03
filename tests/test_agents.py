from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from dsdd import agents
from dsdd.errors import Blocked, Invalid
from dsdd.storage import Store


COMPLETE = {"status": "complete", "summary": "Verified", "files": [], "questions": [], "findings": []}


class SkillExchangeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(self.root / "state")
        self.operation = self.store.operation(self.store.start("plan", [], self.root, self.root))

    def test_request_has_selective_metadata_and_pinned_artifact(self):
        with self.assertRaises(agents.ReviewRequired) as waiting:
            agents.invoke(self.store, self.operation, "plan-verifier", {"sha": "abc"}, self.root,
                          artifacts={"draft.md": "Selected evidence in the artifact"})
        request = waiting.exception.request
        metadata = json.loads(Path(request["path"]).read_bytes())
        self.assertNotIn("Selected evidence", json.dumps(metadata))
        snapshot = Path(metadata["artifacts"]["draft.md"]["path"])
        self.assertEqual(snapshot.read_text(), "Selected evidence in the artifact")
        result = self.root / "result.json"
        result.write_text(json.dumps({"request": request["id"], **COMPLETE}))
        agents.submit(self.store, self.operation, result)
        self.assertEqual(agents.invoke(self.store, self.operation, "plan-verifier", {"sha": "abc"}, self.root,
                                       artifacts={"draft.md": "Selected evidence in the artifact"}), COMPLETE)
        with self.assertRaises(agents.ReviewRequired) as changed:
            agents.invoke(self.store, self.operation, "plan-verifier", {"sha": "new"}, self.root,
                          artifacts={"draft.md": "Selected evidence in the artifact"})
        self.assertNotEqual(request["id"], changed.exception.request["id"])
        with self.assertRaisesRegex(Invalid, "outstanding request"):
            agents.submit(self.store, self.operation, result)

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

    def test_request_reuses_response_only_for_same_applicable_inputs(self):
        with self.assertRaises(agents.ReviewRequired) as waiting:
            agents.invoke(self.store, self.operation, "implement", {"revision": "one", "scope": "same"},
                          self.root, fingerprint_inputs={"scope": "same"})
        result = self.root / "result.json"
        result.write_text(json.dumps({"request": waiting.exception.request["id"], **COMPLETE}))
        agents.submit(self.store, self.operation, result)
        response = agents.invoke(self.store, self.operation, "implement", {"revision": "two", "scope": "same"},
                                 self.root, fingerprint_inputs={"scope": "same"})
        self.assertEqual(response, COMPLETE)
        with self.assertRaises(agents.ReviewRequired):
            agents.invoke(self.store, self.operation, "implement", {"revision": "two", "scope": "changed"},
                          self.root, fingerprint_inputs={"scope": "changed"})
