---
name: dsdd-implement
description: Implement a closed DSDD task in its Git worktree, record findings, and integrate automatically once the helper's integration checks pass.
---

Resolve `DSDD` to the checkout containing this skill. Run the named
helpers with `uv run --script "$DSDD/scripts/HELPER.py" --root DOCS`. Read model sections
4.7.3 and 4.7.4 through `show.py --model 4.7.3 4.7.4`. Read only the task
and relevant cases via `show.py --propose REF --task TASK --repo REPO`.
Start `workflow.py --json implement REF TASK REPO` and follow the
[implementation request](../../reference/roles.md). Edit its worktree and
submit the result to run the local point checks. Record newly discovered
constraints with `workflow.py finding REF TASK REPO`. Use proposal review
for shared scope changes. If the proposal review affects this not-yet-implemented
task, stop and replan it from the restarted base (§4.7.4); do not continue from
the old plan or discarded code.

If an incorporated dependency is cancelled, read §4.7.4 and follow it; keep the
existing task worktree and its history intact, preserve the original task commit,
and do not continue on the cancelled base.

Optional early hooks can warn before an edit to a harness-owned file, show spec
or delta diagnostics, and identify the product at session start. They are
advisory; follow the helper's mandatory checks even when a hook is absent. See
`docs/hooks.md` for installation and per-agent limits, and §4.19 for the contract.

Task verification uses automated tests linked to the task contribution and
the implementation assessment. Manual product validation belongs to delivery;
do not request manual task results. To adopt a newer suite definition, start a
new verification explicitly with `--new-verification`. A suite that declares
`select` runs only the linked test files plus its guard, except for the last task
of the repo in the proposal; add `--full-suite` to force the complete suite and
do not edit `DSDD_SELECTED_FILES` (§4.7.3). `--retry` and `resume` keep the saved
selection.

Known limits of "last task of the repo": the decision reads the sibling tasks'
state when `implement` runs. Two `implement` runs of siblings in parallel can both
see the other as pending and both run selectively; a sibling cancelled later, or
one `implemented` with an outdated agreement, is not reflected in an attempt already
made. `deliver` always runs the complete suites and is the safety net for all three.

When the task is implemented, run `workflow.py integrate REF TASK REPO --auto`
without asking the user. The helper runs every integration check (dependencies
integrated, local evidence intact, no unapproved history or provenance, no
foreign task records, no source changes since verification) and integrates in the
same call only if all pass. If it blocks, report the reason and do not retry with
`--approve`; fix the cause or stop. Report the result including both SHAs.
Without `--auto`, `integrate` only displays the pair and its token.

Read the reviewed `plan.md` artifact attached to the implementation request.
For an `implement` request whose `action` is `assess_plan`, inspect the tested
commit, reviewed Markdown and local suite attempts. Compare the changes to each
phase and its intended tests. Return a `review` with examined sources, evidence
and a conclusion; report missing work as findings. Do not edit files in this
assessment.

After a `waiting-role` result do not run the command again: submit the role's
answer with `workflow.py resume OPERATION --result RESULT`. Starting the same
command again creates a new request and discards the late answer.
