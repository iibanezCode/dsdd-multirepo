"""Non-interactive role adapters and reusable, structured operation results."""

from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import shlex
import sys
import shutil
import subprocess

from .errors import Blocked, Invalid
from .storage import Store, atomic, digest, identifier


SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "status": {"enum": ["complete", "questions", "blocked"]},
        "summary": {"type": "string"},
        "files": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"],
        }},
        "questions": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "id": {"type": "string"}, "question": {"type": "string"},
                "evidence": {"type": "string"}, "recommendation": {"type": "string"},
            },
            "required": ["id", "question", "evidence", "recommendation"],
        }},
        "findings": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["status", "summary", "files", "questions", "findings"],
}

ROLES = {
    "repo-analyst": "Inventory pinned product sources. Report observable behavior, boundaries, and source evidence.",
    "spec-drafter": "Draft the module from pinned code and inventory. Use English Given, When and Then. Return candidate files.",
    "spec-verifier": "Independently verify the draft against the pinned source. Report unsupported behavior, missing evidence, and omissions.",
    "propose": "Draft the requested change, delta and task ownership. Ask about ambiguous behavior.",
    "propose-review": "Interpret findings against the frozen agreement. Report the affected scope and explain the proposed decisions.",
    "plan-drafter": "Prepare a scoped implementation plan with evidence, phase paths, tests, and dependencies.",
    "plan-verifier": "Independently verify the plan against the frozen agreement and pinned code. Check compatibility with existing data.",
    "implement": "Implement the closed plan in the task worktree. Return a summary and any findings. Do not commit or merge.",
}


@dataclass(frozen=True)
class Settings:
    provider: str
    model: str | None
    effort: str | None


def settings(config: dict, provider: str | None, role: str) -> Settings:
    provider = provider or config.get("default") or "codex"
    if provider not in {"codex", "claude"}:
        raise Invalid(f"Unknown agent provider: {provider}")
    value = config.get(provider, {})
    if not isinstance(value, dict) or not isinstance(value.get("roles", {}), dict):
        raise Invalid(f"Invalid provider configuration: {provider}")
    role_settings = value.get("roles", {}).get(role, {})
    if not isinstance(role_settings, dict):
        raise Invalid(f"Invalid role configuration: {role}")
    model = role_settings.get("model", value.get("model"))
    effort = role_settings.get("effort", value.get("effort"))
    if any(v is not None and (not isinstance(v, str) or not v) for v in (model, effort)):
        raise Invalid(f"Invalid model or effort for {provider}/{role}")
    if effort:
        identifier(effort, "reasoning effort")
    return Settings(provider, model, effort)


def _hook_settings():
    command = shlex.join([sys.executable, "-m", "dsdd.agent_hook"])
    pre = [{"matcher": "Edit|Write", "hooks": [{"type": "command", "command": command, "timeout": 5}]}]
    post = [{"hooks": [{"type": "command", "command": command, "timeout": 5}]}]
    return {"PreToolUse": pre, "PostToolUse": post}


def command(config: Settings, role: str, space: Path) -> list[str]:
    writing = role == "implement"
    schema = space / "schema.json"
    if config.provider == "codex":
        args = ["codex", "-a", "never", "exec", "--json", "--skip-git-repo-check",
                "--sandbox", "workspace-write" if writing else "read-only",
                "--output-schema", str(schema), "-o", str(space / "result.json")]
        if writing:
            hook = _hook_settings()["PostToolUse"][0]["hooks"][0]
            args += ["-c", ('hooks.PostToolUse=[{hooks=[{type="command",command='
                             + json.dumps(hook["command"]) + ',timeout=5}]}]')]
        if config.model:
            args += ["--model", config.model]
        if config.effort:
            args += ["-c", f"model_reasoning_effort={json.dumps(config.effort)}"]
        return [*args, "-"]
    args = ["claude", "-p", "--output-format", "json", "--json-schema",
            json.dumps(SCHEMA), "--permission-mode", "acceptEdits" if writing else "plan",
            "--strict-mcp-config", "--no-session-persistence",
            "--tools", "Read,Glob,Grep,Edit,Write" if writing else "Read,Glob,Grep"]
    if writing:
        args += ["--settings", json.dumps({"hooks": _hook_settings()})]
    if config.model:
        args += ["--model", config.model]
    if config.effort:
        args += ["--effort", config.effort]
    return args


def _result(value) -> dict:
    if not isinstance(value, dict) or set(value) != set(SCHEMA["required"]):
        raise Blocked("Provider returned an invalid structured result")
    if value["status"] not in {"complete", "questions", "blocked"} or not isinstance(value["summary"], str):
        raise Blocked("Provider returned an invalid result status or summary")
    for group, keys in (("files", {"path", "content"}),
                        ("questions", {"id", "question", "evidence", "recommendation"})):
        if not isinstance(value[group], list) or any(
            not isinstance(item, dict) or set(item) != keys
            or not all(isinstance(field, str) for field in item.values()) for item in value[group]
        ):
            raise Blocked(f"Provider returned invalid {group}")
    if not isinstance(value["findings"], list) or not all(isinstance(item, str) for item in value["findings"]):
        raise Blocked("Provider returned invalid findings")
    if value["status"] == "questions" and not value["questions"]:
        raise Blocked("Provider returned questions status without a question")
    return value


def invoke(store: Store, operation: dict, config: Settings, role: str, inputs: dict,
           cwd: Path, *, retry=False, checkouts=None, step_key=None) -> dict:
    identity = {**vars(config), "role": role}
    fingerprint = digest([identity, inputs])
    step_key = step_key or role
    step = operation["steps"].get(step_key)
    if step and step["fingerprint"] == fingerprint and step.get("result") and not retry:
        return step["result"]
    prompt = json.dumps({
        "role": role, "instructions": ROLES[role], "inputs": inputs,
        "checkout_paths": checkouts or {},
        "confirmed_answers": operation["answers"].get(fingerprint, {}),
    }, indent=2, ensure_ascii=False)
    if not shutil.which(config.provider):
        raise Blocked(f"Provider {config.provider} is unavailable")
    agent_folder = store.path / "agent"
    agent_folder.mkdir(parents=True, exist_ok=True)
    calls = operation.setdefault("calls", [])
    call = {**identity, "fingerprint": fingerprint, "attempt": len(calls) + 1,
            "retry_reason": "requested" if retry else "inputs changed" if step else None}
    calls.append(call)
    store.save_operation(operation)
    with TemporaryDirectory(dir=agent_folder) as name:
        space = Path(name)
        (space / "schema.json").write_text(json.dumps(SCHEMA))
        env = os.environ.copy()
        env.pop("DSDD_AGENT_SCOPE", None)
        if role == "implement":
            scope = space / "scope.json"
            scope.write_text(json.dumps({"root": str(cwd.resolve()), "paths": inputs["paths"]}))
            env["DSDD_AGENT_SCOPE"] = str(scope)
            # Preserve package imports when a source checkout invokes the hook.
            package = str(Path(__file__).resolve().parents[1])
            env["PYTHONPATH"] = os.pathsep.join(filter(None, (package, env.get("PYTHONPATH"))))
        result = subprocess.run(command(config, role, space), input=prompt, text=True,
                                capture_output=True, cwd=cwd, env=env)
        log = agent_folder / f"{operation['id']}-{call['attempt']}.log"
        atomic(log, (result.stdout + "\n" + result.stderr).encode())
        call["log"] = str(log)
        call["exit_code"] = result.returncode
        if result.returncode:
            store.save_operation(operation)
            raise Blocked(f"{config.provider} exited {result.returncode}. Log: {log}")
        try:
            if config.provider == "codex":
                output = json.loads((space / "result.json").read_text())
                for line in result.stdout.splitlines():
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(event, dict) and event.get("type") == "turn.completed":
                        call["usage"] = event.get("usage")
            else:
                envelope = json.loads(result.stdout)
                if envelope.get("is_error"):
                    raise ValueError("provider reported an error")
                output = envelope.get("structured_output")
                call["usage"] = envelope.get("usage")
                call["effective_models"] = list(envelope.get("modelUsage", {}))
            response = _result(output)
        except (ValueError, OSError, TypeError, AttributeError) as error:
            store.save_operation(operation)
            raise Blocked(f"Invalid {config.provider} output. Log: {log}") from error
    operation["steps"][step_key] = {"fingerprint": fingerprint, "result": response}
    store.save_operation(operation)
    return response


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
