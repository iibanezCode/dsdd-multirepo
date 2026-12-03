---
name: dsdd-deliver
description: Preview a DSDD delivery, collect pinned test evidence and reported manual results, and publish its verified catalog and release record.
---

Resolve `DSDD` to the checkout containing this skill. Run the named
helpers with `uv run --script "$DSDD/scripts/HELPER.py" --root DOCS`. Read model sections
4.17 and 4.18 through `show.py --model`. Use `workflow.py deliver RELEASE
--propose REF --preview --json` to inspect the candidates, pending points, and
blockers. Use `show.py` for details of a selected case.

Show the complete selection and configuration SHA from preview. Ask the user
to confirm it explicitly and pass the preview's confirmation token as
`--confirm TOKEN`. A later preview does not confirm its selection; show any
selection change and obtain a new confirmation when required.
Execute the delivery against the agreed candidates. The helper runs separate
test suites in their repositories and matches shared contract evidence. Once
checks are complete, present the results and any accepted failures to the person.
Obtain a separate explicit confirmation of closure and pass the presented
`closure_confirmation_token` with `--confirm-close TOKEN` in a new delivery
command without new results, retries or selection confirmation. The helper
revalidates the evidence and publishes the catalog and delivery record together. Report unresolved manual
points and record the person's declared results with `--manual FILE`.
Retain each failing attempt and require an explicit actor and reason for a
concrete accepted failure, including proposal or unlinked suite failures.
Manual checks may be marked blocked or omitted with a reason; omissions and
accepted failures remain visible and are never presented as passed. Use `workflow.py resume OPERATION` to continue a
blocked delivery with its evidence.

Pending nonblocking findings do not prevent preparation or tests, but review
all findings for the selected proposals before publication. A deferred or
postponed decision leaves its finding unresolved. A reviewed nonblocking
finding may remain open; blocking findings stop affected work.

The non-preview result identifies `editable_matrix` and `results_snapshot`
relative to the specs checkout. In the matrix, edit only the manual `result`
and `reason` fields or append explicit failure exceptions. Use `pending` to
replace a recorded manual result; do not delete recorded exception entries.
After editing, run delivery again to incorporate the decisions and inspect the
new snapshot. If the selection changes, use the new `editable_matrix` path
returned by the helper; the previous generation remains in the checkout. If
it cannot establish the previous selection for an edit, preserve the old file
and inspect the diagnostic before continuing.
The snapshot, rather than an old editable value, shows the currently applicable
result.

Inspect `trace_diagnostics` and `untraced`; investigate or correct unambiguous
references when possible. Missing trace information alone does not block
delivery, but it does not replace execution evidence or approvals. If a fix
advances specs, obtain the selection again and reconfirm if material.
