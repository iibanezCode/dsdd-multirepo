"""Early warnings shared by agent hooks.

Hooks are advisory support.  The deterministic operations in :mod:`dsdd`
still validate every protected write and every closed operation, so skipping,
disabling, or breaking a hook must never become a way to bypass those checks.
"""

from pathlib import Path
from hashlib import sha256
import json
import os
import re
import sys

from .catalog import parse
from .errors import Invalid
from .storage import atomic, yaml_data

# The rules below cover only paths whose ownership is unambiguous.  Ambiguous
# files are deliberately left alone: a false positive here would make routine
# editing harder without protecting anything the core does not already check.
PROTECTED = (
    (re.compile(r"^product\.yaml$"),
     "Change the product manifest through setup or its explicit update path so the "
     "new manifest is validated, diffed, and recorded."),
    (re.compile(r"^specs/_map\.yaml$"),
     "Use the specs operation so the product map is validated and published with "
     "the module it belongs to."),
    (re.compile(r"^specs/_points\.yaml$"),
     "Use the specs operation so catalog points are validated and published with "
     "the module they belong to."),
    (re.compile(r"^propose/[^/]+/propose\.yaml$"),
     "Use the proposal operations so the agreement is validated and frozen."),
    (re.compile(r"^propose/[^/]+/spec-deltas/[^/]+$"),
     "Use the proposal operations so spec deltas are validated and frozen."),
    (re.compile(r"^release/[^/]+/release\.yaml$"),
     "Use delivery so the release record is produced from confirmed evidence."),
    (re.compile(r"^docs/plans/[^/]+/T[0-9]+/plan\.(?:yaml|md)$"),
     "Use the plan operation so the plan is verified and committed as a task record."),
    (re.compile(r"^docs/plans/[^/]+/T[0-9]+/findings\.yaml$"),
     "Use the finding operation so the finding is recorded against its task."),
    (re.compile(r"(?:^|/)contracts\.lock$"),
     "Use the contract synchronization performed by the harness instead of editing "
     "the lock directly."),
)

GENERATED_SPEC = re.compile(r"^specs/[^/]+\.md$")


def product_root(start: Path | str | None) -> Path | None:
    """Find the nearest product manifest without loading or fetching Git state."""
    configured = os.environ.get("DSDD_PRODUCT_ROOT")
    candidates = [Path(configured)] if configured else []
    if start is not None:
        candidates.append(Path(start))
    for candidate in candidates:
        path = candidate.expanduser()
        if path.is_file():
            path = path.parent
        path = path.resolve()
        for parent in (path, *path.parents):
            if (parent / "product.yaml").is_file():
                return parent
    return None


def relative(root: Path, path: Path) -> str | None:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except (OSError, ValueError):
        return None


def check_edit(root: Path | None, path: Path) -> str | None:
    """Return a blocking diagnostic for a direct edit of a protected file."""
    root = root or product_root(path.parent)
    if root is None:
        return None
    name = relative(root, path)
    if name is None:
        return None
    for pattern, message in PROTECTED:
        if pattern.search(name):
            return f"{name} is a harness-owned file. {message}"
    return None


def _cache_path() -> Path:
    configured = os.environ.get("DSDD_HOOK_STATE")
    return (Path(configured).expanduser() if configured
            else Path.home() / ".cache" / "dsdd" / "hooks")


def _cache_key(root: Path, path: Path, session: str | None) -> str:
    return sha256(f"{root.resolve()}\0{path.resolve()}\0{session or ''}".encode()).hexdigest()


def _previous(key: str) -> list[str] | None:
    try:
        data = json.loads((_cache_path() / "diagnostics.json").read_bytes())
    except (OSError, ValueError):
        return None
    value = data.get(key) if isinstance(data, dict) else None
    return value if isinstance(value, list) else None


def _remember(key: str, messages: list[str]) -> None:
    location = _cache_path()
    try:
        data = json.loads((location / "diagnostics.json").read_bytes())
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    if messages:
        data[key] = messages
    else:
        data.pop(key, None)
    location.mkdir(parents=True, exist_ok=True)
    atomic(location / "diagnostics.json", json.dumps(data, sort_keys=True).encode())


def edit_diagnostics(root: Path | None, path: Path, *, session: str | None = None) -> list[str]:
    """Parse a spec or proposal delta after an edit and return new diagnostics.

    Drafts are allowed to be incomplete.  The function only reports the shared
    grammar's diagnostics; closing the operation still runs the mandatory
    validation in the core.
    """
    root = root or product_root(path.parent)
    if root is None:
        return []
    name = relative(root, path)
    if name is None:
        return []
    is_spec = bool(GENERATED_SPEC.match(name))
    is_delta = bool(re.match(r"^propose/[^/]+/spec-deltas/[^/]+$", name))
    if not (is_spec or is_delta) or not path.is_file():
        return []
    try:
        content = path.read_text()
        document = parse(content, name, is_delta=is_delta)
        messages = [f"{item.scope}: {item.code}: {item.message}" for item in document.diagnostics]
    except (OSError, UnicodeError, Invalid) as error:
        messages = [f"{name}: unable to read the draft: {error}"]
    key = _cache_key(root, path, session)
    if _previous(key) == messages:
        return []
    _remember(key, messages)
    return messages


def session_notice(root: Path | None) -> str:
    """Return a light notice that identifies the product and the status query."""
    if root is None or not (root / "product.yaml").is_file():
        return ""
    try:
        data = yaml_data((root / "product.yaml").read_bytes(), "product.yaml")
    except (OSError, Invalid):
        return ""
    name = data.get("product") if isinstance(data, dict) else None
    if not isinstance(name, str) or not name:
        return ""
    checkout = Path(__file__).resolve().parents[2]
    workflow = checkout / "scripts" / "workflow.py"
    command = (f"{sys.executable} {workflow} status --root {root}"
               if workflow.is_file() else f"dsdd status --root {root}")
    return (f"DSDD product '{name}' is rooted at {root}. "
            f"Consult its status when needed with: {command}")


def claude_event(payload: dict) -> dict:
    """Build a Claude Code hook response for a PreToolUse/PostToolUse event."""
    root = product_root(payload.get("cwd"))
    event = payload.get("hook_event_name")
    if event == "SessionStart":
        notice = session_notice(root)
        return {"hookSpecificOutput": {"hookEventName": "SessionStart",
                                       "additionalContext": notice}} if notice else {}
    tool_input = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
    value = tool_input.get("file_path") or tool_input.get("path")
    if not isinstance(value, str) or not value:
        return {}
    path = Path(value)
    if event == "PreToolUse":
        message = check_edit(root, path)
        if message:
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                           "permissionDecision": "deny",
                                           "permissionDecisionReason": message}}
        return {}
    if event == "PostToolUse":
        session = payload.get("session_id") if isinstance(payload.get("session_id"), str) else None
        messages = edit_diagnostics(root, path, session=session)
        if messages:
            return {"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                           "additionalContext": "\n".join(messages)}}
    return {}


def merge_claude(settings: dict, command: str) -> tuple[dict, bool]:
    """Return a settings mapping with DSDD hooks appended, never replacing one."""
    if not isinstance(settings, dict):
        raise Invalid("Claude settings must be a JSON object")
    data = json.loads(json.dumps(settings))
    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise Invalid("Claude settings hooks must be an object")
    entries = {
        "PreToolUse": ("Edit|Write|MultiEdit|NotebookEdit", True),
        "PostToolUse": ("Edit|Write|MultiEdit|NotebookEdit", False),
        "SessionStart": ("startup|resume", False),
    }
    changed = False
    for event, (matcher, blocking) in entries.items():
        groups = hooks.setdefault(event, [])
        if not isinstance(groups, list):
            raise Invalid(f"Claude settings hooks.{event} must be a list")
        if any(isinstance(group, dict) and any(
                isinstance(item, dict) and item.get("command") == command
                for item in group.get("hooks", [])) for group in groups):
            continue
        groups.append({"matcher": matcher,
                       "hooks": [{"type": "command", "command": command,
                                  **({"timeout": 10} if blocking else {})}]})
        changed = True
    return data, changed


def install_claude(path: Path, command: str, *, dry_run: bool = False) -> bool:
    """Merge the hook into a Claude settings file without replacing existing data."""
    try:
        settings = json.loads(path.read_bytes()) if path.is_file() else {}
    except ValueError as error:
        raise Invalid(f"Invalid Claude settings JSON: {path}") from error
    data, changed = merge_claude(settings, command)
    if changed and not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic(path, (json.dumps(data, indent=2, sort_keys=False) + "\n").encode())
    return changed


def opencode_plugin(root: Path) -> Path:
    return root / ".opencode" / "plugins" / "dsdd-hooks.js"


def install_opencode(root: Path, content: str) -> Path | None:
    """Create the OpenCode plugin only when it is absent; never overwrite it."""
    plugin = opencode_plugin(root)
    if plugin.exists():
        return None
    plugin.parent.mkdir(parents=True, exist_ok=True)
    plugin.write_text(content)
    return plugin


__all__ = [
    "PROTECTED", "check_edit", "claude_event", "edit_diagnostics", "install_claude",
    "install_opencode", "merge_claude", "opencode_plugin", "product_root", "session_notice",
]