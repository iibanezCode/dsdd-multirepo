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
  - name: server
    path: ../server
    integration: main
    stack: python
    platform: API
    suites:
      default:
        command: [python, -m, pytest, --junitxml=artifacts/junit.xml]
        complete: [0, 1]
        junit: [artifacts/junit.xml]
        requires: [python]
        regression: true
```

Setup preserves existing checkouts and creates an initial base in an empty repo
when requested. Suites are declared on product repository entries in the
versioned manifest. The specs repository is support and has no product suites.
See model section 4.1 for the suite fields. `--run-suites` explicitly requests
an optional runner check after setup.

Setup and explicit manifest updates record an informational `harness` mapping
with a readable `version` and `local_changes`. Normal operations never rewrite
it, and a missing or different value is shown by `status` without blocking.
The recorded value identifies the harness used for that preparation, not the
harness currently executing.

A suite runs in an isolated checkout of its repository. Its command receives
that checkout and commit in `DSDD_CHECKOUTS` and `DSDD_CANDIDATES`, and a unique
`DSDD_ATTEMPT_ID`. `exclusive` lists resources the harness serializes.
`environment` lists environment variables that affect attempt applicability.
A completed attempt requires all declared JUnit files to parse.

## Catalog and work

- `workflow.py specs` inventories pinned repositories. To draft or close an existing
  spec-module, run `workflow.py specs CORE --file CORE.md --points core-points.yaml --close`.
  The helper supplies a scoped request for an independent review session.
- `workflow.py propose ready --file agreement.yaml --delta delta_CORE.md` saves a
  draft. Run `workflow.py propose ready --freeze` to publish the reviewed agreement.
  Use `workflow.py propose review ready --reason REASON --file agreement.yaml` to
  amend a frozen revision. The review records its affected task/repo entries,
  reasons, and `proposal_changed`; declarations must cover the structurally
  derived required tasks.
- `workflow.py plan ready T01 server --file plan.yaml --close` creates a task
  worktree and verifies its plan. Supply a sibling `plan.md` with shared context
  and one `## Phase ID` section per YAML phase. Use `workflow.py implement ready T01 server` to obtain
  the task worktree and scope. Complete the edits from the skill and submit the result to check its local points.
  An affected, not-yet-implemented task whose proposal changed is restarted
  from a valid base before planning: its old commit is preserved under
  `refs/dsdd/snapshots/...`, its discarded code is not reused, and the new
  plan and independent review receive the review, decisions, findings, and
  pinned commits. An implemented task is retained.
- `workflow.py finding ready T01 server --summary TEXT --evidence TEXT --blocking`
  records a scoped finding. Resolve its disposition through proposal review.
- `workflow.py integrate ready T01 server` displays both commits and an approval
  token. Pass that exact token back with `--approve TOKEN` to integrate. The
  helper records the approval in the task repo; a manual Git merge alone does
  not satisfy integration or delivery approval.
- `workflow.py deliver first --propose ready --preview --json` reads candidates and
  the matrix without running tests. Show the complete selection to the decision
  maker; after explicit approval, pass its `confirmation_token` with
  `--confirm TOKEN` to collect evidence and create the editable matrix. Edit
  its manual fields or append failure exceptions, then run delivery again;
  automatic results are in the immutable snapshot named by the output. When
  the selection changes, use the returned matrix generation; earlier files are
  retained and changes to them are detected. After checks pass, present the result
  summary and obtain a separate confirmation; run delivery again with
  `--confirm-close CLOSURE_TOKEN` to publish. New results or selection changes
  require presenting and confirming the current material again.

An agreement declares `title`, `objective`, ordered `tasks`, changed-case
`points`, and optional `new_spec_modules` and `contracts`. Each task names
`id`, `title`, `repo`, and its assigned `cases`. The optional
`depends_on` lists task IDs in the proposal. Higher numeric `priority` comes
first and the document order breaks ties.
Dependencies resolve within the task's repo. A follow-up task that adapts an
already implemented task to a reviewed case or contract change names the prior
task in `addresses`; it does not reopen the prior implementation. Delivery
requires the follow-up implementation and current verification evidence.

A delta uses the catalog's English Markdown grammar. Start a spec-module section
with `## CORE` and give each changed item a `Delta` field of `new`,
`modified`, `removed`, or `moved`. A move provides `Origin` and
`Destination`. Cases outside a requirement subsection explicitly name
`Requirement`. A changed case may be assigned to several tasks.

A plan declares `phases`. Each phase has `id` and `paths`, and
optional `goal`, `tests` and `artifacts`. Artifacts name another repo, path, and
commit. `changes_data` may be omitted for paths that do not look like migrations;
a supplied value must be a boolean and, when true, the phase describes
`previous_states`, `transformation`, and `tests`. Obvious migration-like paths
must declare `changes_data: true` with that description. The
optional plan `evidence` lists requirement, path, line, and symbol references
that will be resolved in the delivery candidates. `regression` can identify
case or requirement IDs to include.

When closing a plan with newly verified phases, the independent
`plan-verifier` must return `review` with `examined`, `evidence`, `conclusion`,
and optional `data_changes`. The helper stores it as `independent_review` and
blocks if the verifier identifies a persisted-data change outside the declared
phases. This is a review of the inspected plan and pinned sources; it is not a
claim that every possible semantic data change was detected. See
`reference/roles.md` and `docs/hooks.md`.

Each assigned case has an automated `verification_parts` entry with `case`,
an optional `description`, and `tests` containing explicit `repo`, `suite`, `classname`,
and JUnit `name` links. A phase may also declare `test_links` with those fields;
a task with no assigned cases needs at least one such link. These tests verify
the task contribution; manual validation of the complete case is done in delivery.

Case verifications are declared inside the agreement's `points` list or in the spec-module's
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
name the shared `contract`. Contracts name a path relative to
`contracts/` and an optional frozen source `revision`.

For a delivery manual point, supply `--manual results.yaml` with `manual`
entries containing `point` (such as `CORE-001/readiness`) and `result`. Use
`blocked` or `omitted` with a `reason` when appropriate. The harness records
the actor and binds the outcome to the selected candidates and point.

### Optional sprint groupings

A proposal may declare ordered `sprints`, each with an `id` and `tasks` entries
containing `task` and `repo`. Include every task/repo pair exactly once; omit
`sprints` for a single implicit group. Status reports derived readiness and
available integration commits, including whether the commit already contains
work from a later sprint. Tasks can be advanced out of sprint order and retain
their individual integration approvals. Change grouping in proposal review. A ready sprint reports configured
remotes as push reminders. Freezing a proposal and completing delivery also
report relevant configured remotes; no push is performed automatically.

## Structured command results

The JSON responses contain the same actions, blockers, and results as the
terminal. The following fields are the primary interface for integrations.

| Command | Response fields |
| --- | --- |
| `status` | `product`, optional `proposal`, `task`, and `repo` scope, `harness`, `spec_modules`, `tasks`, `operations`, `actions`, `recommended`, and `findings`. `harness` reports `recorded` and `executed` values and an informational `version_changed` flag. An action has `id`, `command`, and `reason`. |
| `validate` | `product`, `valid`, `diagnostics`, and `actions`. A diagnostic has `code`, `message`, `scope`, and `severity`. |
| `show.py` | The requested ID, spec-module, proposal, or local plan. A proposal item includes `revision`, `change`, and the resulting `text`. Removed items have empty text. |
| `integrate` | `state`, `repo`, `proposal`, `task`, `destination`, `source_sha`, `destination_sha`, `approval`, and `files`. A successful integration also includes `commit` and `approved_by`. |
| `deliver` | `release`, `state`, `proposals`, `candidates`, `matrix`, `blockers`, `untraced`, and `suites`. The matrix lists each point's mode, platform, result, inclusion reason, attempts, and any recorded manual result or accepted exception. |
| Blocked mutation | `state`, `operation`, and either `error` or `blockers`. An agent question also includes `pending`. |

Blocked deliveries keep their evidence on a local Git ref at
`refs/dsdd/evidence/RELEASE`. Inspect the current issues file with
`git show refs/dsdd/evidence/RELEASE:release/RELEASE/issues.md`. A verified
close publishes the release evidence and catalog in one commit on the docs
integration branch.

## Early hooks

Hooks are optional and advisory. They deny direct agent edits to the
harness-owned paths listed in `docs/hooks.md`, show new spec or delta grammar
diagnostics after an edit, and give a light product/status notice at session
start or resume. They do not enforce a harness version and do not install a
publication-command policy. Install and per-agent limits are documented in
`docs/hooks.md`; the deterministic operations remain the mandatory controls.
