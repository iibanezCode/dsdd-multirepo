---
name: dsdd-deliver
description: Preview a DSDD delivery, collect pinned test evidence and reported manual results, and publish its verified catalog and release record.
---

Resolve `DSDD` to the checkout containing this skill. Run the named
helpers with `uv run --script "$DSDD/scripts/HELPER.py" --root DOCS`. Read model sections
4.13, 4.17 and 4.18 through `show.py --model 4.13 4.17 4.18`. Use
`workflow.py deliver RELEASE --propose REF --preview --json` to inspect the
candidates, pending points, and blockers. Use `show.py` for details of a
selected case.

Show the complete selection and configuration SHA from preview. Ask the user
to confirm it explicitly and pass the preview's confirmation token as
`--confirm TOKEN`; a preview alone is not confirmation. Execute the delivery
against the agreed candidates. Once checks are complete, present the results
and any accepted failures to the person. Obtain a separate explicit
confirmation of closure and pass the presented `closure_confirmation_token` with
`--confirm-close TOKEN` in a new delivery command without new results, retries
or selection confirmation. If results or the selection change, present and
confirm again.

Report unresolved manual points and record the person's declared results with
`--manual FILE`. Show the configured decision identity instead of asking for an
actor field. Retain each failing attempt and require a reason for a concrete
accepted failure. Omissions and accepted failures remain visible and are never
presented as passed. Use `workflow.py resume OPERATION` to continue a blocked
delivery with its evidence.

Review all findings for the selected proposals before publication. In the
matrix, edit only the manual `result` and `reason` fields or append failure
exceptions; use `pending` to replace a recorded manual result and do not delete
recorded exception entries. After editing, run delivery again and inspect the
snapshot. If the helper cannot establish the previous selection for an edit,
preserve the old file and inspect the diagnostic before continuing.

Inspect `trace_diagnostics` and `untraced`; investigate or correct unambiguous
references when possible. Missing trace information alone does not block
delivery, but it does not replace execution evidence or approvals. If a fix
advances specs, obtain the selection again and reconfirm if material.
