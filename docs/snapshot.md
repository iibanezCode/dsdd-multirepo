# Experimental snapshot

Run `workflow.py [--root DOCS] [--state-dir DIR] [--json] snapshot [--attempts N] [--budget SECONDS]`. Attempts default to 3 (range 1–10); the total budget defaults to 30 seconds (range 1–600). Exhaustion returns exit 5 with `code: cycle-timeout` and `retryable: true`. Output is always JSON. `reference/snapshot-schema.json` describes schema `dsdd.snapshot` version 0, experimental. Global failures use `error` and `exit_code`: invalid input 2, discovery failure 3, unexpected internal errors 4. A scoped source error returns exit 0 and preserves other available units. Messages are limited to 2000 characters.

## Sources and unknowns

Product, proposals, tasks, sprints, plans, findings, operations and drafts each have a status and scoped errors. Task identity is `<proposal>/<id>/<repo>`. Proposals sort by opening date and ID; tasks by descending priority and source order. Sprint totals include cancelled tasks; one cancelled task gives `1 cancelada: DSDD no la cuenta como integrada`, and multiple give `N canceladas: DSDD no las cuenta como integradas`.

Each task exposes typed dependency and finding blockers with the same messages as `status`. A phase finding is not a task blocker. Blockers are null, with `blockers_incomplete: true`, if findings or a required dependency are unknown; an unknown action is null with `action_unknown: true`. An evaluated action can be null. Findings closed by proposal decisions are excluded, except deferred or postponed decisions. Affected tasks and phases carry separate accreditation flags; unknown or unreadable plans cannot accredit a phase.

`plan_status` is `ok`, `none`, or `error`; `phases` is present only for `ok` and includes completed, pending, `blocked_by`, total and current. `current` is set only when an implementing task has one pending phase. **There is no `phases.ready`**: artifact restrictions across other repositories are not calculated. Phase blockers reflect only accredited blocking findings. If proposal findings cannot be read, `blocked_by` is null: this F2 extension to the planned object shape preserves the unknown value rather than inventing an empty map.

Operations are read one record at a time; a malformed record produces an `operation/<file>` error, may belong to another product, and does not hide readable records. A task link is emitted only when the operation's stored task key or its command arguments identify a task in this snapshot. Operations that cannot be attributed are not assigned to a task. If a record is unreadable, task operation links are unknown rather than empty. Kinds are question, role, blocked, interrupted and running (a `running` record whose lock file exists but is free, or that has no lock file and is over an hour old, is an orphan and is reported as `interrupted`; the record itself is not rewritten); blocked delivery is not identified as a confirmation. Records in `complete` or `superseded` state are not emitted. `updated_at` and `age_s` are observations, without a stale threshold. Opening drafts are excluded if frozen or delivered; corrupt drafts are localized and `updated_at` is file modification time.

## Shapes and failures

| Source | Checked fields |
| --- | --- |
| Release | mapping, state text, proposal keys or list of text IDs |
| Proposal | state, base, title, opening date, tasks, dependencies, cases, sprint membership, contracts, decisions, points and review |
| Plan | state, phase IDs, completed phase IDs |
| Findings | ID, summary, blocking flag, affected task/repo pairs and optional phase |
| Operation | ID, command, argument strings, product, updated timestamp, state, pending and blocker |
| Draft | agreement mapping and title |

Invalid data is non-retryable; operating-system errors and `Blocked` or Git failures are retryable. An ambiguous historical finding inherits `Blocked` and is therefore retryable even if it is stable. Unexpected programming exceptions are not converted into source errors. The test validator implements the documented JSON Schema subset and the additional `x-uniqueBy`, `x-identityBy` and `x-f2-invariants` rules.

`harness.commit` and `dirty_hash` are null outside a Git checkout. In a checkout, the hash includes staged and unstaged diffs plus names and contents of non-ignored untracked files. It does not lock files or refs.

## Pinned reads and their limits

Each attempt captures integration branches and DSDD refs, reads Git objects through that table, and then compares refs and local state file names, sizes and modification times. An observed change triggers a fresh attempt, up to `--attempts`; if the remaining budget is shorter than the last attempt, the last result is emitted unstable. Errors from discarded attempts are discarded. `consistency` reports `checked`, `stable`, `attempts`, `attempt_ms`, and the source labels that changed in the last attempt. A stable result means only that no change was observed between the two fingerprints: ABA changes and content rewritten with the same size and timestamp can be missed, so it is not an atomicity guarantee. State files are read live. Product discovery occurs before the attempts and a change to the registry triggers a retry without rediscovering the product.

Git children started by snapshot are bounded by the deadline, terminated as a process group on timeout and waited for. Filesystem reads and the initial product discovery are not individually cancellable; an unresponsive filesystem can exceed the nominal budget. Cache entries are in memory for one attempt only. `phases.ready` remains unknown; `blocked_by: null` means findings could not be read, and ambiguous historical findings remain retryable even when stable.

## History

The F1 SHA `4bce55166cc33ab17bde01a1472682f35eaacb7b` emitted a narrower v0 subset. F2 (`38823f6bda615ec8c5628fc6f9bf79bb6c0efc07`) supplied derived data and `consistency.checked=false`. F3 expands experimental v0 with the consistency object above; clients must pin a compatible harness and allow more than its configured budget before timing out.
