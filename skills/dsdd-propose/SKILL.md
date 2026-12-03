---
name: dsdd-propose
description: Draft, freeze, or review a local DSDD proposal with shared deltas, ordered tasks, contracts, and dispositions for findings.
---

Resolve `DSDD` to the checkout containing this skill. Run the named
helpers with `uv run --script "$DSDD/scripts/HELPER.py" --root DOCS`. Read model sections 4.3
and 4.4 through `show.py --model 4.3 4.4`. Start with the affected spec-module indexes and
read only the existing IDs whose behavior changes. For review, use
`show.py --propose REF --task TASK` to select the relevant changes, then
request the affected IDs and findings.

Define an objective, deltas, independent tasks identified by task ID and repo,
their assigned cases, and the points and dependencies agreed with the user.
Use `addresses` for a task that adapts an already implemented task, and
optional `sprints` for grouping (inspect readiness with status); both are
defined in §4.3. Save the draft using
`workflow.py propose REF --file AGREEMENT --delta FILE`. Freeze with
`workflow.py propose REF --freeze` only once the user agrees to the scope. To
change a frozen agreement, use `workflow.py propose review REF --reason TEXT
--file AGREEMENT` and include the findings and decisions. The review must
identify each affected `TASK/REPO` and its reason, including dependents whose
work or verification changes; the harness also derives required impacts and
rejects declarations that omit them. A review that changes the proposal
restarts each affected not-yet-implemented task; read §4.7.4 for the
consequences. Include finding, decision, and review references so a fresh
planning session does not depend on this conversation. Follow the
[skill exchange](../../reference/roles.md) if a drafting role is requested.
