---
name: dsdd-plan
description: Prepare and independently verify the local plan for a frozen DSDD task in one repository.
---

Resolve `DSDD` to the checkout containing this skill. Run the named
helpers with `uv run --script "$DSDD/scripts/HELPER.py" --root DOCS`. Read model sections
4.7.1, 4.7.2 and 4.7.4 through `show.py --model 4.7.1 4.7.2 4.7.4`. Use
`show.py --propose REF --task TASK --repo REPO` and read only that task's case
IDs, frozen contracts, local decisions and code.

Write the detailed plan in Markdown beside the YAML input, with shared audit,
decisions, impact and regression context and one `## Phase ID` section for each
YAML phase ID. Record scoped phases with paths and tests in the YAML as well;
the helper needs the paths and links as structured fields, but phase goals and
task-part descriptions may remain solely in the Markdown. Declare
`review_depends_on` as the phase IDs whose changes affect each phase; use `[]`
only after assessing that the phase is independent. For each assigned case, link
its task contribution in `verification_parts` and describe it in Markdown. For
persisted-data changes, test with existing data and link it through at least one
executable `test_links` entry.

Submit the plan with `workflow.py plan REF TASK REPO --file PLAN --close`.
Supply both sibling files, for example `plan.yaml` and `plan.md`. Use the
[independent review exchange](../../reference/roles.md) and its requested
phases. If a proposal review affects this task, replan from the restarted base
before implementing; do not reuse the old plan. Route changes to the frozen
product scope through proposal review.

After a `waiting-role` result do not run the command again: submit the role's
answer with `workflow.py resume OPERATION --result RESULT`. Starting the same
command again creates a new request and discards the late answer.
