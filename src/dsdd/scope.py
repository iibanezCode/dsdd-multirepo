"""Implementation write scope shared by early hooks and transitions."""

from pathlib import Path

from . import git
from .errors import Diagnostic, Invalid
from .storage import inside


def includes(name: str, paths) -> bool:
    return any(name == path or name.startswith(path + "/") for path in paths)


def check(root: Path, name: str, paths) -> Diagnostic | None:
    try:
        inside(root, name)
    except Invalid as error:
        return Diagnostic("write-outside-checkout", str(error), name)
    if not includes(name, paths):
        return Diagnostic("write-outside-plan", f"Path is outside the closed plan: {name}", name)
    return None


def changed(root: Path) -> set[str]:
    tracked = git.text(git.run(root, "diff", "--name-only", "--no-renames", "-z", "HEAD", "--"))
    staged = git.text(git.run(root, "diff", "--cached", "--name-only", "--no-renames", "-z", "--"))
    other = git.text(git.run(root, "ls-files", "--others", "--exclude-standard", "-z"))
    return set(filter(None, tracked.split("\0") + staged.split("\0") + other.split("\0")))


def diagnostics(root: Path, paths) -> list[Diagnostic]:
    return [result for name in sorted(changed(root)) if (result := check(root, name, paths))]
