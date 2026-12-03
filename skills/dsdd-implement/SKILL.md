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
for shared scope changes. If the proposal review affects this not-yet-implemented
task, stop and replan it from the restarted base; do not continue from the old
plan or discarded code. Implemented tasks remain historical and are not reopened.

Optional early hooks can warn before an edit to a harness-owned file, show spec
or delta diagnostics, and identify the product at session start. They are
advisory; follow the helper's mandatory checks even when a hook is absent. See
`docs/hooks.md` for installation and per-agent limits.

If an incorporated dependency is cancelled, keep the existing task worktree
and its history intact. After proposal review chooses a valid base, prepare a
separate checkout from that base and port only the task's work, resolving any
conflicts there. Preserve the original task commit under an archive ref, check
that the cancelled commit is not an ancestor of the prepared candidate, and
conditionally update the task ref only when the original ref and checkout are
unchanged. Reverify the affected plan and work. If the work cannot be mapped
or preserved, leave the task blocked with a diagnostic.

Task verification uses automated tests linked to the task contribution and
the implementation assessment. Manual product validation belongs to delivery;
do not request manual task results.

Resuming or retrying keeps the operation's specs configuration commit. To
adopt a newer suite definition, start a new verification explicitly with
`--new-verification`; keep the candidate code and applicable prior attempts.

Run `workflow.py integrate REF TASK REPO` to obtain the proposed commits
and approval token. Show the source and destination SHAs and ask for approval.
Pass that token to `--approve` only after the user approves that exact pair.

Read the reviewed `plan.md` artifact attached to the implementation request.
The helper checks its review binding before implementation and requests an
implementer assessment of the tested changes against that plan. This assessment
is a recorded agent judgment, not a proof of semantic completeness.

For an `implement` request whose `action` is `assess_plan`, inspect the tested
commit, reviewed Markdown and local suite attempts. Compare the changes to each
phase and its intended tests. Return a `review` with examined sources, evidence
and a conclusion; report missing work as findings. Do not edit files in this
assessment. The helper retains the review and blocks completion on findings.
