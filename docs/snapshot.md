# Experimental snapshot

Run `workflow.py [--root DOCS] [--state-dir DIR] [--json] snapshot`. Output is always JSON. `reference/snapshot-schema.json` describes schema `dsdd.snapshot` version 0, experimental. Global failures use `error` and `exit_code`: invalid input 2, discovery failure 3, unexpected internal errors 4. A scoped source error returns exit 0 and preserves other available units. Messages are limited to 2000 characters.

## Sources and unknowns

Product, proposals, tasks, sprints, plans, findings, operations and drafts each have a status and scoped errors. Task identity is `<proposal>/<id>/<repo>`. Proposals sort by opening date and ID; tasks by descending priority and source order. Sprint totals include cancelled tasks; one cancelled task gives `1 cancelada: DSDD no la cuenta como integrada`, and multiple give `N canceladas: DSDD no las cuenta como integradas`.

Each task exposes typed dependency and finding blockers with the same messages as `status`. A phase finding is not a task blocker. Blockers are null, with `blockers_incomplete: true`, if findings or a required dependency are unknown; an unknown action is null with `action_unknown: true`. An evaluated action can be null. Findings closed by proposal decisions are excluded, except deferred or postponed decisions. Affected tasks and phases carry separate accreditation flags; unknown or unreadable plans cannot accredit a phase.

`plan_status` is `ok`, `none`, or `error`; `phases` is present only for `ok` and includes completed, pending, `blocked_by`, total and current. `current` is set only when an implementing task has one pending phase. **There is no `phases.ready`**: artifact restrictions across other repositories are not calculated. Phase blockers reflect only accredited blocking findings. If proposal findings cannot be read, `blocked_by` is null: this F2 extension to the planned object shape preserves the unknown value rather than inventing an empty map.

Operations are read one record at a time; a malformed record produces an `operation/<file>` error, may belong to another product, and does not hide readable records. A task link is emitted only after its command arguments identify a task in this snapshot. Operations that cannot be attributed are not assigned to a task. If a record is unreadable, task operation links are unknown rather than empty. Kinds are question, role, blocked, interrupted and running; blocked delivery is not identified as a confirmation. `updated_at` and `age_s` are observations, without a stale threshold. Opening drafts are excluded if frozen or delivered; corrupt drafts are localized and `updated_at` is file modification time.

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

## Consistency and history

`consistency` is exactly `{"checked": false}`. F2 does not provide an atomic or coherent view. Discovery, docs HEAD, proposal and release data, task and integration refs, plans, findings refs, local operation files and draft files are read at different times without pinning; task state and blockers can disagree. F0 S6 observed mixed reads and truncated operation JSON. Consistency, retries and pinning are deferred to F3.

The F1 SHA `4bce55166cc33ab17bde01a1472682f35eaacb7b` emitted a narrower v0 subset: blockers, actions, phases, findings, operations and opening were unknown. F2 expands v0 because the schema is experimental; future consumers must pin a compatible version of the harness.
