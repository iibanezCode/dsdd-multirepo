---
name: dsdd-plan
description: Prepare and independently verify the local plan for a frozen DSDD task in one repository.
---

Resolve `DSDD` to the checkout containing this skill. Run the named
helpers with `uv run --script "$DSDD/scripts/HELPER.py" --root DOCS`. Read model section 4.7
through `show.py --model`. Use `show.py --propose REF --task TASK --repo REPO`
and read only that task's case IDs, frozen contracts, local decisions and code.
Write the detailed plan in Markdown beside the YAML input, with shared audit,
decisions, impact and regression context and one `## Phase ID` section for each
YAML phase ID. Record scoped phases with paths and tests in the YAML as well;
the helper needs the paths and links as structured fields, but phase goals and
task-part descriptions may remain solely in the Markdown. Declare `review_depends_on` as
the phase IDs whose changes affect each phase; use `[]` only after assessing
that the phase is independent. If omitted, the helper conservatively treats
every other phase as an input. Transitive dependencies propagate review. For each assigned case, link its task contribution in `verification_parts`
and describe it in Markdown; every task part uses
automated tests with explicit repo, suite, classname and JUnit name links,
including when the complete product case is validated manually in delivery. A phase may also
declare `test_links` with the same fields; a task without assigned cases needs
at least one phase test link. For persisted-data changes,
set `changes_data: true` and include supported prior states, the transition, and
a test with existing data, linked via at least one executable `test_links`
entry. A phase that does not change persisted data may say
`changes_data: false`; obvious migration-like paths require the declaration.

Submit the plan with `workflow.py plan REF TASK REPO --file PLAN --close`.
Supply both sibling files, for example `plan.yaml` and `plan.md`. Use the [independent review exchange](../../reference/roles.md) and its requested
phases. The plan verifier must return `review` with what it examined, its
evidence, and its persisted-data conclusion; list any undeclared data changes in
`data_changes`. It is a review of the inspected plan and pinned sources, not a
claim of universal semantic detection. If a proposal review affects this task,
replan from the restarted base before implementing; do not reuse the old plan.
Route changes to the frozen product scope through proposal review.
