#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["PyYAML==6.0.3"]
# ///
"""Install DSDD hook adapters without replacing existing agent configuration."""

from pathlib import Path
import argparse
import json
import shlex
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dsdd import hooks
from dsdd.errors import DSDDError


def _claude_command() -> str:
    return shlex.join([sys.executable, str(ROOT / "scripts" / "hook.py"), "claude"])


def _render_plugin(template: Path, root: Path) -> str:
    text = template.read_text()
    return (text.replace("__DSDD_PYTHON__", json.dumps(sys.executable))
                .replace("__DSDD_HOOK__", json.dumps(str(ROOT / "scripts" / "hook.py")))
                .replace("__DSDD_ROOT__", json.dumps(str(root.resolve()))))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--claude-settings", type=Path,
                        help="Claude settings file to merge; omit to leave Claude untouched")
    parser.add_argument("--opencode-root", type=Path,
                        help="Product checkout where .opencode/plugins should be created")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.claude_settings is None and args.opencode_root is None:
        parser.error("specify --claude-settings and/or --opencode-root")
    result = {"claude": None, "opencode": None, "dry_run": args.dry_run}
    try:
        if args.claude_settings:
            command = _claude_command()
            if args.dry_run:
                try:
                    current = json.loads(args.claude_settings.read_bytes()) if args.claude_settings.is_file() else {}
                except ValueError as error:
                    raise DSDDError(f"Invalid Claude settings JSON: {args.claude_settings}") from error
                _, changed = hooks.merge_claude(current, command)
                result["claude"] = {"path": str(args.claude_settings), "changed": changed,
                                    "command": command}
            else:
                changed = hooks.install_claude(args.claude_settings, command)
                result["claude"] = {"path": str(args.claude_settings), "changed": changed,
                                    "command": command}
        if args.opencode_root:
            plugin = args.opencode_root / ".opencode" / "plugins" / "dsdd-hooks.js"
            template = ROOT / "scripts" / "opencode_plugin.js"
            content = _render_plugin(template, args.opencode_root)
            if args.dry_run:
                result["opencode"] = {"path": str(plugin), "changed": not plugin.exists(),
                                      "content": content}
            elif plugin.exists():
                result["opencode"] = {"path": str(plugin), "changed": False}
            else:
                plugin.parent.mkdir(parents=True, exist_ok=True)
                plugin.write_text(content)
                result["opencode"] = {"path": str(plugin), "changed": True}
    except DSDDError as error:
        print(str(error), file=sys.stderr)
        return error.exit_code
    print(json.dumps(result, indent=2) if args.json else
          "\n".join(f"{name}: {value}" for name, value in result.items() if value is not None))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
