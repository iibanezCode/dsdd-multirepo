---
name: dsdd-status
description: Inspect a DSDD product, identify the next eligible task or blocked operation, and continue a saved workflow when requested.
---

Resolve `DSDD` to the checkout containing this skill. Run the named
helpers with `uv run --script "$DSDD/scripts/HELPER.py" --root DOCS`. Run
`uv run --script "$DSDD/scripts/workflow.py" --root DOCS --json status`.
Use `--proposal`, `--task`, or `--repo` when the caller identifies a scope.
Explain the next available task or action and its reason. Use `validate` for
diagnostics and `show.py` to read specific artifact IDs. On a request to
continue, route to the skill owning the saved operation and use
`workflow.py resume OPERATION`.
