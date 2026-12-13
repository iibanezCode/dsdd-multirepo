# Workflow helpers

The workflow helper accepts `--root`, `--state-dir`, and `--json` on any
operation. The root is the checkout containing `product.yaml`. Setup remembers
it so commands can discover the product from one of its worktrees. If several
products match, select one with `--root`. The default state directory is
`~/.local/state/dsdd`, overridable by `DSDD_STATE_DIR`.

Reading `release/*/release.yaml` uses a disposable index in
`<state>/release-index/` keyed by blob SHA (state, proposals, candidates,
`published_at`). It is never written inside the product repos, only holds
records that passed `shapes.release`, and can be deleted at any time; set
`DSDD_RELEASE_INDEX=0` to bypass it.

The helper uses exit codes 0 for success, 2 for invalid data, 3 for a blocked
transition or outstanding approval, and 4 for execution errors. A blocked
mutation includes an operation ID and `workflow.py resume ID` can pick it up from
another terminal. `workflow.py resume ID --answer TEXT` supplies the pending answer.
A role request includes an operation ID and a path to the scoped input.
The current agent satisfies it via the [skill exchange](../reference/roles.md).
Submit its result using `workflow.py resume OPERATION --result RESULT_JSON`.
To repeat an implementation or delivery suite attempt, use `--retry` on the
command or its continuation. After a `waiting-role` result do not run the
command again: submit the role's answer with `resume --result`.

Starting a new operation for the same work marks older unfinished attempts as
`superseded`: they stay in local state but are no longer listed or resumable,
and `resume` on one names its replacement. "The same work" is the operation's
`supersede_key`: `PROPOSAL/TASK/REPO` for `plan`, `implement`, `finding` and
`integrate` (any of them retires the others), `deliver/RELEASE`,
`propose/REF`, `review/REF` and `specs/MODULE`. The command is part of the key,
so a `review` never retires a `propose` of the same ref and deliveries of
different releases do not touch each other. Records saved before the key existed
fall back to their stored `task` and then to their arguments. Retired states are
`blocked`, `waiting-role`, `interrupted` and a `running` operation whose process
is gone; a `waiting-role` operation whose skill request is under 30 minutes old
is kept because a subagent may still be answering it.

An operation holds the lock file `operation/ID` for as long as its process
lives, so a `running` record whose lock file exists but is free is an orphan (the
process was killed or crashed). `status` and `snapshot` show it as
`interrupted` without rewriting it; a `running` record with no lock file is
treated as alive until it is an hour old. SIGTERM and SIGHUP interrupt the
operation cleanly (suite process group stopped, attempt `interrupted`, worktree
removed, operation `interrupted`); an unexpected exception leaves it `blocked`
with `error` and `traceback`.

`workflow.py ops` manages saved operations of the product: without options it
lists the unfinished ones (orphans as `interrupted`). `ops --cancel ID` retires
one as `superseded` with `superseded_by: manual`. `ops --prune` previews, and
with `--yes` performs, moving `blocked`, `waiting-role`, `interrupted` and
confirmed-orphan `running` records to `operations-archive/DATE-STATE/ID.json`
under the state directory; it never touches `complete` records, never deletes,
and skips operations with an outstanding skill request unless `--force` is
given. `ops --restore ID` moves an archived record back. Listing and the dry
run only read; `--cancel` and `--yes` take the product's registry lock and each
operation's lock.

## Product and suites

Run `workflow.py --root ./docs setup` to see the detected roots and suggested decision
identity. Prepare a manifest and pass it with
`workflow.py --root ./docs setup --manifest product-draft.yaml --confirm`. Setup
confirmation and manifest updates are described in model section 4.1.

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
versioned manifest; see model section 4.1 for the suite fields, the `harness`
stamp and the suite environment variables. `--run-suites` explicitly requests
an optional runner check after setup. A later manifest update uses
`setup --preview-update --manifest FILE`, then
`setup --update --manifest FILE --expected SHA --update-token TOKEN --confirm`.

## Catalog and work

- `workflow.py specs` inventories pinned repositories. To draft or close an existing
  spec-module, run `workflow.py specs CORE --file CORE.md --points core-points.yaml --close`;
  `--name`, `--map` and `--reference FILE` (repeatable) supply the module name,
  confirmed entry points and reference excerpts. The helper supplies a scoped
  request for an independent review session (model section 4.2).
- `workflow.py propose ready --file agreement.yaml --delta delta_CORE.md` saves a
  draft (`--objective TEXT` sets the objective, `--delta` repeats). Run
  `workflow.py propose ready --freeze` to publish the reviewed agreement. Use
  `workflow.py propose review ready --reason REASON --file agreement.yaml` to
  amend a frozen revision (model sections 4.3 and 4.4).
- `workflow.py plan ready T01 server --file plan.yaml --close` creates a task
  worktree and verifies its plan; supply the sibling `plan.md` (model section
  4.7). `workflow.py implement ready T01 server` obtains the task worktree and
  scope; complete the edits from the skill and submit the result. `--retry`
  repeats an attempt, `--new-verification` starts a new verification,
  `--full-suite` runs the complete suite even if it declares `select` (selective
  local verification, model section 4.7.3) and `--phase ID` scopes the request. An affected, not-yet-implemented task is
  restarted before planning (model section 4.7.4).
  Known limits of "last task of the repo": the decision reads the sibling tasks'
  state when `implement` runs. Two `implement` runs of siblings in parallel can both
  see the other as pending and both run selectively; a sibling cancelled later, or
  one `implemented` with an outdated agreement, is not reflected in an attempt already
  made. `deliver` always runs the complete suites and is the safety net for all three.
- `workflow.py finding ready T01 server --summary TEXT --evidence TEXT --blocking`
  records a scoped finding; `--phase ID` and `--affected TASK=REPO` (repeatable)
  scope it (model section 4.13).
- `workflow.py integrate ready T01 server --auto` runs every integration check and,
  if all pass, integrates in the same call; a failed check blocks without
  integrating. Without `--auto` it displays both commits and an approval token;
  pass that exact token back with `--approve TOKEN` to integrate (model
  section 4.7.3).
- `workflow.py deliver first --propose ready --preview --json` reads candidates and
  the matrix without running tests; `--candidate REPO=SHA` pins a candidate and
  `--propose` repeats. Pass the `confirmation_token` with `--confirm TOKEN` to
  collect evidence and create the editable matrix; run delivery again after
  editing it, with `--manual FILE` and `--exceptions FILE` for decisions and
  `--retry` to repeat suite attempts. After checks pass, run delivery again with
  `--confirm-close CLOSURE_TOKEN` to publish. Confirmations, matrix and
  snapshot, manual results and exceptions: model section 4.18.
- `workflow.py status [--next] [--proposal REF] [--task T] [--repo R]` reports
  readiness and the next action; `validate` takes the same scope options.
  `workflow.py resume OPERATION` continues a saved operation.

An agreement declares `title`, `objective`, ordered `tasks` and `points` with
optional `new_spec_modules`, `contracts` and `sprints` (model sections 4.3 and
4.4). A plan declares `phases`, with optional `evidence` and `regression`, and
`verification_parts` (model section 4.7.2).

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
entries containing `point` (such as `CORE-001/readiness`), `result` and, for
`blocked` or `omitted`, a `reason` (model section 4.18.3).

## Structured command results

The JSON responses contain the same actions, blockers, and results as the
terminal. The following fields are the primary interface for integrations.

| Command | Response fields |
| --- | --- |
| `status` | `product`, optional `proposal`, `task`, and `repo` scope, `harness`, `spec_modules`, `tasks`, `operations`, `actions`, `recommended`, and `findings`. `harness` reports `recorded` and `executed` values and an informational `version_changed` flag. An action has `id`, `command`, and `reason`. |
| `snapshot` | Experimental read-only progress snapshot; see [snapshot contract](snapshot.md). |
| `validate` | `product`, `valid`, `diagnostics`, and `actions`. A diagnostic has `code`, `message`, `scope`, and `severity`. |
| `show.py` | The requested ID, spec-module, proposal, or local plan. A proposal item includes `revision`, `change`, and the resulting `text`. Removed items have empty text. |
| `integrate` | `state`, `repo`, `proposal`, `task`, `destination`, `source_sha`, `destination_sha`, `approval`, and `files`. A successful integration also includes `commit` and `approved_by`. |
| `deliver` | `release`, `state`, `proposals`, `candidates`, `matrix`, `blockers`, `untraced`, and `suites`. The matrix lists each point's mode, platform, result, inclusion reason, attempts, and any recorded manual result or accepted exception. |
| Blocked mutation | `state`, `operation`, and either `error` or `blockers`. An agent question also includes `pending`. |

Blocked deliveries keep their evidence on `refs/dsdd/evidence/RELEASE`
(model section 4.18.2).

## Early hooks

Hooks are optional and advisory. The contract is model section 4.19; install
and per-agent limits are in `docs/hooks.md`.
