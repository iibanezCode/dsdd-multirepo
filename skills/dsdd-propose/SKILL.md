---
name: dsdd-propose
description: Draft, freeze, or review a local DSDD proposal with shared deltas, ordered tasks, contracts, and dispositions for findings.
---

Resolve `DSDD` to the checkout containing this skill. Run the named
helpers with `uv run --script "$DSDD/scripts/HELPER.py" --root DOCS`. Read model sections 4.3
and 4.4 through `show.py --model`. Start with the affected module indexes and
read only the existing IDs whose behavior changes. For review, use
`show.py --propose REF --task TASK` to select the relevant changes, then
request the affected IDs and findings.

Define an objective, deltas, one responsible task per changed case, and the
points and dependencies agreed with the user. Save the draft using
`workflow.py propose REF --file AGREEMENT --delta FILE`. Freeze with
`workflow.py propose REF --freeze` once the user agrees to the scope. To
change a frozen agreement, use `workflow.py propose review REF --reason TEXT
--file AGREEMENT` and include the findings and decisions. Follow the
[skill exchange](../../reference/roles.md) if a drafting role is requested.
