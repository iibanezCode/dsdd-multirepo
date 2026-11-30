---
name: dsdd-implement
description: Implement a closed DSDD task in its Git worktree, record findings, and integrate after approval bound to the source and destination commits.
---

Resolve `DSDD` to the checkout containing this skill. Run the named
helpers with `uv run --script "$DSDD/scripts/HELPER.py" --root DOCS`. Read only the task
and relevant cases via `show.py --propose REF --task TASK --repo REPO`.
Start `workflow.py --json implement REF TASK REPO` and follow the
[implementation request](../../reference/roles.md). Edit its worktree and
submit the result to run the local point checks. Record newly discovered
constraints with `workflow.py finding REF TASK REPO`. Use proposal review
for shared scope changes.

Run `workflow.py integrate REF TASK REPO` to obtain the proposed commits
and approval token. Show the source and destination SHAs and ask for approval.
Pass that token to `--approve` only after the user approves that exact pair.
