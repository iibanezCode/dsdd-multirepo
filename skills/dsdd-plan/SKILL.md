---
name: dsdd-plan
description: Prepare and independently verify the local plan for a frozen DSDD task in one repository.
---

Resolve `DSDD` to the checkout containing this skill. Run the named
helpers with `uv run --script "$DSDD/scripts/HELPER.py" --root DOCS`. Read model section 4.7
through `show.py --model`. Use `show.py --propose REF --task TASK --repo REPO`
and read only that task's case IDs, frozen contracts, local decisions and code.
Record scoped phases with paths and tests. For persisted-data changes, include
supported prior states, the transition, and a test with existing data.

Submit the plan with `workflow.py plan REF TASK REPO --file PLAN --close`.
Use the [independent review exchange](../../reference/roles.md) and its requested
phases. Route changes to the frozen product scope through proposal review.
