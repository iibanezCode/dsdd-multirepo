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
  Report spec-module-wide issues as such. A completed review with findings still
  blocks closure of those items.
- A `plan-verifier` result also includes a `review` object:

```json
{
  "review": {
    "examined": ["plan phases", "proposal review", "pinned code"],
    "evidence": ["What was compared and where it was read"],
    "conclusion": "Whether the plan covers the reviewed scope",
    "data_changes": ["optional/path/with/persisted/change"]
  }
}
```

  `examined`, `evidence`, and `conclusion` are required. `examined` and
  `evidence` are nonempty string lists. Use `data_changes` for a persisted-data
  change you found that the plan does not declare; closure is blocked until the
  plan declares the change and its previous states, transformation, and tests.
  `data_changes` is not a claim of universal semantic detection: record what you
  actually inspected and the limits of that inspection.
- Use `questions` when a decision belongs to the user. Each question includes
  `id`, `question`, `evidence`, and `recommendation`. Continue with
  `workflow.py resume OPERATION --answer TEXT` after the user responds.
- Use `blocked` when a required source is missing or the role could not finish.

For `implement`, edit the indicated task worktree only, within the requested
paths. Submit a result with an empty `files` list after making the edits.
The helper checks the scope and runs the required local verification.

For `plan-drafter`, return the requested task `plan.yaml` and `plan.md`. The
Markdown contains shared context and a `## Phase ID` section for each YAML
phase. The `plan-verifier` receives both as immutable artifacts and reviews the
requested phase IDs with shared context. The implementer receives the reviewed
Markdown as an artifact. Structural hashes bind review inputs; they do not prove
the quality of the audit or implementation.

An `implement` request with `action: assess_plan` is a read-only assessment by
an implementer after local suite execution. Compare the tested changes with all
reviewed plan phases and their tests, identify missing or incomplete work, and
return a `review` with examined sources, evidence and conclusion. Return no
files; unresolved findings block completion. The helper records this assessment
against the tested commit and reviewed Markdown, and rechecks the binding before
integration and delivery. A self-reported assessment is not proof of semantic
completeness or a substitute for missing automatic tests.
