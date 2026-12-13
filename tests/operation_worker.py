"""Real DSDD process for signal tests: one `implement` whose suite blocks until killed.

Usage: operation_worker.py REPO STATE SHA MARKER
The suite writes its own pid to MARKER and sleeps; the operation runs the real
`cli.main`, `suites.execute` and `git.isolated`, with only product discovery
and the task dispatch replaced by a single suite execution.
"""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import sys

from dsdd import cli
from dsdd.suite_runner.suites import Suite, execute
from dsdd.workspace import Product, Repo

repo_path, state, sha, marker = sys.argv[1:5]
root = Path(repo_path)
repo = Repo("app", root, "refs/heads/main", "python", ("API",))
product = Product(root, "fixture", repo, {"app": repo}, "Fixture")
suite = Suite("app", "check", (sys.executable, "suite.py", marker), (0,), (), (), (), (), True)


def dispatch(args, product, cwd, store, operation):
    attempt = execute(store, product, "task/alpha/T01", suite, {"app": sha}, {})
    return {"state": "ok", "attempt": attempt["id"]}


with patch.object(cli.workspace, "discover", return_value=product), \
        patch.object(cli.workspace, "require_external_state"), \
        patch.object(cli, "_dispatch", dispatch):
    sys.exit(cli.main(["--root", str(root), "--state-dir", state, "--json", "implement", "alpha", "T01", "app"]))
