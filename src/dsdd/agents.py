"""Checkpoints exchanged by the skills and the deterministic workflow."""

from pathlib import Path
import json

from .errors import Blocked, Invalid
from .storage import Store, atomic, digest, identifier, inside

ROLES = {
    "repo-analyst",
    "spec-drafter",
    "spec-verifier",
    "propose",
    "propose-review",
    "plan-drafter",
    "plan-verifier",
    "implement",
}


class ReviewRequired(Blocked):
    def __init__(self, request: dict):
        self.request = request
        super().__init__(f"Awaiting {request['role']} for request {request['id']}")


def _result(value) -> dict:
    keys = {"status", "summary", "files", "questions", "findings"}
    if not isinstance(value, dict) or set(value) - keys - {"review"}:
        raise Invalid("Invalid skill result fields")
    if not keys <= set(value):
        raise Invalid("Invalid skill result fields")
    if value["status"] not in ("complete", "questions", "blocked") or not isinstance(value["summary"], str):
        raise Invalid("Invalid skill result status or summary")
    if "review" in value:
        review = value["review"]
        fields = {"examined", "evidence", "conclusion"}
        if not isinstance(review, dict) or not fields <= set(review) or set(review) - fields - {"data_changes"}:
            raise Invalid("Invalid skill review fields")
        for group in ("examined", "evidence", "data_changes"):
            if group in review and (not isinstance(review[group], list)
                                    or not all(isinstance(item, str) for item in review[group])):
                raise Invalid(f"Invalid skill review {group}")
        if not review["examined"] or not review["evidence"] or not isinstance(review["conclusion"], str):
            raise Invalid("A skill review needs examined sources, evidence, and a conclusion")
        review["conclusion"] = review["conclusion"].strip()
        if not review["conclusion"]:
            raise Invalid("A skill review needs a conclusion")
    for group, fields in (("files", {"path", "content"}),
                          ("questions", {"id", "question", "evidence", "recommendation"})):
        if not isinstance(value[group], list) or any(
            not isinstance(item, dict) or set(item) != fields
            or not all(isinstance(field, str) for field in item.values()) for item in value[group]
        ):
            raise Invalid(f"Invalid skill result {group}")
    if not isinstance(value["findings"], list) or not all(isinstance(item, str) for item in value["findings"]):
        raise Invalid("Invalid skill result findings")
    if value["status"] == "questions" and not value["questions"]:
        raise Invalid("Questions result needs a question")
    return value


def invoke(store: Store, operation: dict, role: str, inputs: dict, cwd: Path, *,
           step_key=None, artifacts: dict[str, str] | None = None, fingerprint_inputs: dict | None = None) -> dict:
    if role not in ROLES:
        raise Invalid(f"Unknown skill role: {role}")
    step_key = step_key or role
    artifacts = artifacts or {}
    checksums = {identifier(name, "artifact name"): digest(content.encode()) for name, content in artifacts.items()}
    fingerprint = digest([role, step_key, inputs if fingerprint_inputs is None else fingerprint_inputs, checksums])
    answers = operation["answers"].get(fingerprint, {})
    request_id = digest([operation["id"], fingerprint, answers])[:24]
    prior = operation["steps"].get(step_key)
    if prior and prior.get("request") == request_id:
        operation.pop("pending_role", None)
        return prior["result"]
    folder = f"requests/{operation['id']}/{request_id}"
    target = inside(store.path, f"{folder}/request.json")
    request = {"id": request_id, "role": role, "path": str(target), "step": step_key, "fingerprint": fingerprint}
    if not target.is_file():
        for name, content in artifacts.items():
            atomic(inside(store.path, f"{folder}/{name}"), content.encode())
        store.write(f"{folder}/request.json", {
            "request": request_id, "role": role, "inputs": inputs, "worktree": str(cwd),
            "answers": answers,
            "artifacts": {name: {"path": str(inside(store.path, f"{folder}/{name}")), "sha256": checksum}
                          for name, checksum in checksums.items()},
        })
    operation["pending_role"] = request
    store.save_operation(operation)
    raise ReviewRequired(request)


def submit(store: Store, operation: dict, file: Path):
    pending = operation.get("pending_role")
    if not pending:
        raise Invalid("This operation has no outstanding skill request")
    try:
        payload = json.loads(file.read_bytes())
    except (ValueError, UnicodeError) as error:
        raise Invalid(f"Invalid skill result JSON: {file}") from error
    if not isinstance(payload, dict) or payload.get("request") != pending["id"]:
        raise Invalid("The skill result does not match the outstanding request")
    metadata = json.loads(Path(pending["path"]).read_bytes())
    for name, artifact in metadata["artifacts"].items():
        if digest(Path(artifact["path"]).read_bytes()) != artifact["sha256"]:
            raise Invalid(f"Skill source artifact changed before review completion: {name}")
    outcome = _result({key: value for key, value in payload.items() if key != "request"})
    operation["steps"][pending["step"]] = {
        "request": pending["id"], "fingerprint": pending["fingerprint"], "result": outcome,
    }
    operation.pop("pending_role")
    store.save_operation(operation)


def completed(response: dict, operation: dict, role: str, *, step_key=None) -> dict:
    if response["status"] == "questions":
        question = response["questions"][0]
        key = step_key or role
        operation["pending"] = {**question, "role": key,
                                "fingerprint": operation["steps"][key]["fingerprint"]}
        raise Blocked(f"{question['question']}\n{question['evidence']}\nRecommendation: {question['recommendation']}")
    if response["status"] != "complete" or (role.endswith("verifier") and response["findings"]):
        raise Blocked("\n".join([response["summary"], *response["findings"]]))
    return response
