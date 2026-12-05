# Experimental snapshot

Run `workflow.py [--root DOCS] [--state-dir DIR] [--json] snapshot`. The output is JSON even without `--json`; schema `dsdd.snapshot` version 0 is experimental, described by `reference/snapshot-schema.json`. Successful partial output has exit 0. Global errors contain `error` and `exit_code`; invalid input is 2, discovery or missing integration is 3, and unexpected errors are 4 with `internal error:`.

The product, proposals, tasks and sprints components report `ok` or `error`, with scoped error records. Unreadable proposals retain their identity but have no task rows; unreadable tasks retain their identity with null state and commit. Unreadable releases make both collections null because delivered membership is unknown. Proposals sort by opened date then ID; invalid dates sort last with an error. Tasks sort by descending priority and document order. Sprint totals include cancelled tasks, which never count as integrated; unknown members make integrated and ready-to-test null.

The test validator implements the contract's type, required, properties, additional-properties schema, const, enum, oneOf, minimum, maxLength, maxItems, pattern, UTC date-time format, items and local `$ref` subset; it additionally checks `x-uniqueBy` and `x-identityBy` for task keys.

Plans, findings, operations and drafts are `not-implemented`. Task blockers, action and phases and top-level findings, operations and opening are null; `blockers_incomplete` and `action_unknown` are true. Null means unknown, not empty. Harness metadata includes version, commit, local changes and a SHA-256 dirty hash. Errors include code, component, scope, message and retryable; invalid data is not retryable, while blocked Git and OS errors are retryable. Optional future fields may be added without changing the schema version.

Each task key is `<proposal>/<id>/<repo>`, unique across the result. Proposals expose title, opened date, revision and sprints; task rows expose title, state, commit, priority, dependencies and sprint membership. Repositories follow manifest order. Components contain `status` and `errors`; each error has `code`, `component`, `scope`, `message` (at most 2000 characters) and boolean `retryable`. Errors are scoped to a proposal, task or release so a reader can retain its previous view of the affected unit. `generated_at` is UTC and `duration_ms` is an integer.

An empty plan mapping or a plan mapping with a missing or unknown state is a task error, and a frozen proposal without its base is a proposal error. The current harness can raise `KeyError` while reading these particular malformed mappings; snapshot recognizes those cases only at the corresponding existing function and missing local field. Unrelated programming exceptions still reach the global internal-error boundary.

| Source failure | Retryable |
| --- | --- |
| Invalid data, including malformed YAML | false |
| OS or Unicode I/O failure | OS: true; Unicode: false |
| Blocked or Git failure | true |

`harness.commit` and `dirty_hash` are null outside a Git checkout. In a checkout, the dirty hash covers staged and unstaged diffs plus names and contents of non-ignored untracked files. A clean checkout has a stable hash. The snapshot does not claim that this hash locks files or refs during the read.

## Consistency and moving reads

F1 does not guarantee consistency: `consistency` is exactly `{"checked": false}`. Discovery, `product.docs.head`, `proposals.frozen` and `tasks.task_status` read moving refs; the latter also reads task plans and integration heads. For a planning task, snapshot lists the task commit tree to distinguish an absent plan from an empty mapping; it does not read plan content directly. No refs are pinned across the complete snapshot. F0 S6 observed mixed reads while a finding changed and failures on truncated operation JSON; F1 does not read operation records, and F3 must address consistency across sources. No value should be treated as an atomic view.
