# Skill requests

Use the helper's `request.path` when an operation returns `waiting-role`.
Read that small JSON request first. Its `inputs` identify the scope and pinned
Git commits. Its `artifacts` list immutable local files by path and hash.
For catalog reviews, start with the listed IDs:

```sh
uv run --script "$DSDD/scripts/show.py" --file DRAFT_MD CORE-001 CORE-R01
```

Open additional items only when a dependency, ambiguity, or potential omission
requires them. Read repository sources with `git -C REPO show SHA:PATH` or
`git -C REPO grep PATTERN SHA -- PATH`. Use the source and artifact references
in the request.

For `spec-verifier` and `plan-verifier`, use an independent agent session
with the same request and no drafting conversation. Ask it to check the selected
IDs or phases and the cited source. If an independent session is unavailable,
hand the request and its location back to the user to open in a fresh session.

Write the review or drafting result as JSON and submit it:

```sh
uv run --script "$DSDD/scripts/workflow.py" --json resume OPERATION --result RESULT_JSON
```

The result fields are:

```json
{
  "request": "ID_FROM_REQUEST",
  "status": "complete",
  "summary": "What was checked",
  "files": [],
  "questions": [],
  "findings": []
}
```

- A drafter returns requested documents as `{"path":"relative/path","content":"..."}`.
- A verifier returns findings as strings. Start each scoped finding with its
  affected IDs, for example `[CORE-001] The status claim conflicts with the code.`.
  Report module-wide issues as such. A completed review with findings still
  blocks closure of those items.
- Use `questions` when a decision belongs to the user. Each question includes
  `id`, `question`, `evidence`, and `recommendation`. Continue with
  `workflow.py resume OPERATION --answer TEXT` after the user responds.
- Use `blocked` when a required source is missing or the role could not finish.

For `implement`, edit the indicated task worktree only, within the requested
paths. Submit a result with an empty `files` list after making the edits.
The helper checks the scope and runs the required local verification.
