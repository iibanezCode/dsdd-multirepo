# Workflow helpers

The workflow helper accepts `--root`, `--state-dir`, and `--json` on any
operation. The root is the checkout containing `product.yaml`. Setup remembers
it so commands can discover the product from one of its worktrees. If several
products match, select one with `--root`. The default state directory is
`~/.local/state/dsdd`, overridable by `DSDD_STATE_DIR`.

The helper uses exit codes 0 for success, 2 for invalid data, 3 for a blocked
transition or outstanding approval, and 4 for execution errors. A blocked
mutation includes an operation ID and `workflow.py resume ID` can pick it up from
another terminal. `workflow.py resume ID --answer TEXT` supplies the pending answer.
A role request includes an operation ID and a path to the scoped input.
The current agent satisfies it via the [skill exchange](../reference/roles.md).
Submit its result using `workflow.py resume OPERATION --result RESULT_JSON`.
To repeat an implementation or delivery suite attempt, use `--retry` on the
command or its continuation.

## Product and suites

Run `workflow.py --root ./docs setup` to see the detected roots and suggested decision
identity. Prepare a manifest and pass it with
`workflow.py --root ./docs setup --manifest product-draft.yaml --confirm`. The explicit
confirmation approves the manifest, branch selection, and decision identity.

```yaml
schema: 1
product: example
docs: docs
actor: Example owner
repos:
  - name: docs
    path: .
    integration: main
    stack: documentation
    platforms: []
  - name: server
    path: ../server
    integration: main
    stack: python
    platforms: [API]
```

A repo can specify `create_from` to create the selected integration branch
from a known base. Setup creates the initial integration commit for an unborn
branch when its name matches the manifest. Each repo uses `AGENTS.md` and a
relative `CLAUDE.md` symlink. Approve an existing Claude instruction
consolidation explicitly with `--replace-claude`.

Register runner files with `--suite REPO=FILE` on setup or add them in the task
that establishes the runner. `--run-suites` checks prepared runner
infrastructure. A repo owns its `dsdd.yaml`:

```yaml
schema: 1
suites:
  default:
    command: [python, -m, pytest, --junitxml=artifacts/junit.xml]
    complete: [0, 1]
    junit: [artifacts/junit.xml]
    requires: [python]
    regression: true
```

A suite runs in an isolated checkout of its repository. Its command receives
that checkout and commit in `DSDD_CHECKOUTS` and `DSDD_CANDIDATES`, and a unique
`DSDD_ATTEMPT_ID`. `exclusive` lists resources the harness serializes.
`environment` lists environment variables that affect attempt applicability.
A completed attempt requires all declared JUnit files to parse.

## Catalog and work

- `workflow.py specs` inventories pinned repositories. To draft or close an existing
  module, run `workflow.py specs CORE --file CORE.md --points core-points.yaml --close`.
  The helper supplies a scoped request for an independent review session.
- `workflow.py propose ready --file agreement.yaml --delta delta_CORE.md` saves a
  draft. Run `workflow.py propose ready --freeze` to publish the reviewed agreement.
  Use `workflow.py propose review ready --reason REASON --file agreement.yaml` to
  amend a frozen revision.
- `workflow.py plan ready T01 server --file plan.yaml --close` creates a task
  worktree and verifies its plan. Use `workflow.py implement ready T01 server` to obtain
  the task worktree and scope. Complete the edits from the skill and submit the result to check its local points.
- `workflow.py finding ready T01 server --summary TEXT --evidence TEXT --blocking`
  records a scoped finding. Resolve its disposition through proposal review.
- `workflow.py integrate ready T01 server` displays both commits and an approval
  token. Pass that exact token back with `--approve TOKEN` to integrate.
- `workflow.py deliver first --propose ready --preview --json` reads candidates and
  the matrix without running tests. Remove `--preview` to collect evidence and
  publish when the required points pass.

An agreement declares `title`, `objective`, ordered `tasks`, changed-case
`points`, and optional `new_modules` and `contracts`. Each task names
`id`, `title`, `repos`, and the `cases` it owns. The optional
`depends_on` lists task IDs in the proposal. Higher numeric `priority` comes
first and the document order breaks ties.

A delta uses the catalog's English Markdown grammar. Start a module section
with `## CORE` and give each changed item a `Delta` field of `new`,
`modified`, `removed`, or `moved`. A move provides `Origin` and
`Destination`. Cases outside a requirement subsection explicitly name
`Requirement`. Each changed case has one responsible task.

A plan declares `phases`. Each phase has `id`, `goal`, `paths`, and
optional `tests` and `artifacts`. Artifacts name another repo, path, and
commit. Set `changes_data` and describe `previous_states`,
`transformation`, and `tests` when you change persisted data. The optional
plan `evidence` lists requirement, path, line, and symbol references that
will be resolved in the delivery candidates. `regression` can identify
case or requirement IDs to include.

Points are declared inside the agreement's `points` list or in the module's
points file under the same key:

```yaml
points:
  - case: CORE-001
    id: readiness
    mode: automated
    platform: API
    participants: [server]
    steps: Request readiness
    expected: Response indicates ready
    tests:
      - repo: server
        suite: default
        classname: Service
        name: test_CORE_001
```

For separate producer and consumer tests, link tests for each participant and
name the `contract` and `interaction`. Contracts name a path relative to
`contracts/` and an optional frozen source `revision`.

For a manual point, supply `--manual results.yaml` with `manual` entries
containing `point` (such as `CORE-001/readiness`), `result`, and
`instance`. The person identifies the available environment they used and
reports the outcome. The harness binds it to the selected candidates and point.

## Structured command results

The JSON responses contain the same actions, blockers, and results as the
terminal. The following fields are the primary interface for integrations.

| Command | Response fields |
| --- | --- |
| `status` | `product`, optional `proposal`, `task`, and `repo` scope, `modules`, `tasks`, `operations`, `actions`, `recommended`, and `findings`. An action has `id`, `command`, and `reason`. |
| `validate` | `product`, `valid`, `diagnostics`, and `actions`. A diagnostic has `code`, `message`, `scope`, and `severity`. |
| `show.py` | The requested ID, module, proposal, or local plan. A proposal item includes `revision`, `change`, and the resulting `text`. Removed items have empty text. |
| `integrate` | `state`, `repo`, `proposal`, `task`, `destination`, `source_sha`, `destination_sha`, `approval`, and `files`. A successful integration also includes `commit` and `approved_by`. |
| `deliver` | `release`, `state`, `proposals`, `candidates`, `matrix`, `blockers`, `untraced`, and `suites`. The matrix lists each point's mode, platform, result, inclusion reason, attempts, and any recorded manual result or accepted exception. |
| Blocked mutation | `state`, `operation`, and either `error` or `blockers`. An agent question also includes `pending`. |

Blocked deliveries keep their evidence on a local Git ref at
`refs/dsdd/evidence/RELEASE`. Inspect the current issues file with
`git show refs/dsdd/evidence/RELEASE:release/RELEASE/issues.md`. A verified
close publishes the release evidence and catalog in one commit on the docs
integration branch.
