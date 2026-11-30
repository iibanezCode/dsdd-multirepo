"""Fast write-scope feedback for provider hooks."""

from pathlib import Path
import json
import os
import sys

from . import scope
from .errors import DSDDError


def main():
    config = os.environ.get("DSDD_AGENT_SCOPE")
    if not config:
        return 0
    payload = json.load(sys.stdin)
    metadata = json.loads(Path(config).read_bytes())
    root = Path(metadata["root"])
    paths = metadata["paths"]
    event = payload.get("hook_event_name")
    if event == "PreToolUse":
        raw = payload.get("tool_input", {}).get("file_path")
        if not raw:
            return 0
        target = (root / raw).resolve()
        name = target.relative_to(root).as_posix() if target.is_relative_to(root) else raw
        message = scope.check(root, name, paths)
        if message:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                             "permissionDecision": "deny", "permissionDecisionReason": message.message}}))
    elif event == "PostToolUse":
        diagnostics = scope.diagnostics(root, paths)
        if diagnostics:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                             "additionalContext": "\n".join(d.message for d in diagnostics)}}))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, KeyError, OSError, DSDDError) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1)
