#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["PyYAML==6.0.3"]
# ///
"""Adapter entry point for the DSDD early-warning hooks."""

from pathlib import Path
import argparse
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from dsdd import hooks


def _claude() -> int:
    try:
        payload = json.load(sys.stdin)
        response = hooks.claude_event(payload) if isinstance(payload, dict) else {}
    except Exception:
        # A broken or unavailable hook must not block the agent.  Mandatory
        # checks remain in the deterministic operations.
        response = {}
    if response:
        print(json.dumps(response))
    return 0


def _root(value: str | None) -> Path | None:
    return hooks.product_root(value) if value else None


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("event", choices=("claude", "check-edit", "diagnostics", "session"))
    parser.add_argument("--root")
    parser.add_argument("--path")
    parser.add_argument("--session")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.event == "claude":
        return _claude()
    root = _root(args.root)
    if args.event == "session":
        notice = hooks.session_notice(root)
        if notice:
            print(json.dumps({"context": notice}) if args.json else notice)
        return 0
    if not args.path:
        parser.error("--path is required")
    path = Path(args.path)
    if args.event == "check-edit":
        message = hooks.check_edit(root, path)
        if message:
            print(message, file=sys.stderr)
            return 2
        return 0
    messages = hooks.edit_diagnostics(root, path, session=args.session)
    if messages:
        print(json.dumps({"diagnostics": messages}) if args.json else "\n".join(messages))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
