# DSDD data model

Use `show.py --model --list` for the index and `show.py --model NUMBER` for
a section. Use `show.py --root DOCS --propose REF --task T01` for the task's
catalog index and name specific case IDs to read their contents.

## 1. Repository layout

Docs owns the product manifest, catalog, contracts, frozen proposals, and
releases. Code repos own local plans, findings, and implementation evidence.
Operation requests and checkpoints live outside
the product checkouts.

## 2. Identifiers

Use a spec-module prefix and stable requirement, case, parameter, and decision
IDs. The catalog index resolves each ID to its current location. A task is
identified within its proposal by its task ID and repository, for example
`T01/server` and `T01/web` are independent tasks.

## 4. Artifacts

### 4.1 Product and runners

`product.yaml` in docs declares schema 1, product ID, docs repo ID, decision
actor, and `repos`. Each repo declares its unique name, path relative to docs,
local `integration` branch and stack. Each product repo declares one `platform`;
the specs repo is support and has no product platform.

An optional `harness` mapping records the harness used for setup or an explicit
manifest update: `version` is a readable value and `local_changes` reports
whether the harness checkout had unpublished changes. It is informational.
Setup and explicit updates stamp it; ordinary runs do not rewrite it. A
manifest without it, or a recorded value that differs from the executed
harness, never blocks an operation. The recorded value identifies the harness
used for that preparation, not the one executing. Status reports the recorded and executed
values separately and flags a version difference as information, not as an
approval or compatibility claim.

Each platform repository entry may declare a `suites` mapping in `product.yaml`.
The specs repository has no product suites. The manifest is read from the pinned
specs commit, independently of the candidate commit executed by each suite. A suite
defines an argument-array `command`, required relative `junit` paths, optional
`complete` exit codes, `requires`, `exclusive`, `environment`, and
`regression`. The executor uses a pinned checkout of that repository.
`command` is a nonempty argument list run without a shell from the checkout
root; `junit` lists required checkout-relative reports. `complete` defaults to
`[0]`; an explicitly supplied `regression` is boolean and defaults to true.
`requires` names executables, `exclusive` names serialized resources, and
`environment` names variables whose value hashes affect reuse. A suite may also
declare `select`, an opt-in to selective execution at the end of `implement`
(§4.7.3): `mapper` (required; `pytest-module` or `path`) and `guard` (optional
list of repository-relative globs, without `..`, absolute paths, spaces, a
leading `-`, or a pattern equivalent to the whole repository such as `.` or `**`).
Its `command` must contain the literal token `${DSDD_SELECTED_FILES:-}`, outside
single or double quotes so that the shell splits it into arguments. A suite
without `select` is unchanged: its definition, signature and historical hashes do
not contain the key. A suite is
identified as `repo/suite`. Empty or omitted suites do not add a runner.
A suite runs in an isolated checkout of its repository; its command receives
that checkout and commit in `DSDD_CHECKOUTS` and `DSDD_CANDIDATES`, and a unique
`DSDD_ATTEMPT_ID`. A completed attempt requires all declared JUnit files to parse.

An attempt has a wall-clock limit: `DSDD_SUITE_TIMEOUT` seconds in the runner's
environment (default 1800; `0` disables it; an invalid value is rejected). It is
a host execution policy, not a suite field: it is not part of the definition or
of the attempt signature, so changing it does not invalidate evidence. When it
expires the whole process group receives SIGTERM, then SIGKILL, and the attempt
is stored as `finished` and incomplete (`complete: false`, `timed_out: true`,
`timeout_s`, the exit code of the killed process and a `diagnostic`; the log ends
with a `[dsdd]` line). It is `finished`, not `interrupted`, because the runner
did not stop: the suite did not terminate, which is a result like any failing
exit, and it is retried with `--retry`. Exclusive resources and the isolated
checkout are released as for any other end of the attempt.

A repetition of the same signature only happens with an explicit retry. The new
attempt records `retry_of`, the id of the previous attempt. If that attempt was
already complete, the new one also carries `warnings` (and a `[dsdd] warning`
line at the start of its log); this never blocks the retry.

Suite resource locks are shared across state directories for the same OS user
and host, under `/tmp/dsdd-suite-resources-<uid>`. Cooperative runners acquire
resources in sorted order and pass the lock descriptors to the suite process.
The directory must remain present while suites run. Other users, hosts,
containers with separate `/tmp`, and processes that do not honor this protocol
are outside its scope; it is not a distributed lock. Unsafe or inaccessible
lock directories and detected replacement block the suite.

Setup confirms a complete manifest draft before registration; the explicit
confirmation approves the manifest, branch selection, and decision identity.
`--run-suites` is an optional explicit runner check after setup. A later update
for a repo addition, relocation, local integration branch or actor is confirmed
against the displayed manifest and specs SHA. Suite edits use versioned manifest
commits. Resuming, retrying and explicit new verification keep or replace the
configuration specs SHA as described in §4.7.3.

### 4.2 Catalog

A spec-module lives in `specs/PREFIX.md`. A requirement heading is
`### PREFIX-R01 · Title` and its case heading is
`#### PREFIX-001 · Title`. Use English field names and Given/When/Then.
A requirement includes `Statement` and evidence of the claimed behavior.
A case includes `Type`, condition and expected observable outcome, and
`Verification` entries by platform and mode.

Use `- **Evidence** (internal): REPO@SHA path:line · symbol` for code
evidence. Requirements and cases may move with their IDs. Retired IDs stay
reserved. Use the spec-module index to locate moved items.

### 4.3 Proposal

The agreement records the title, objective, catalog base, ordered tasks,
changed-case verification points (`points`), any new modules (`new_spec_modules`)
and shared contracts (`contracts`), and review decisions. Each task declares its ID, repo, cases, and local
dependencies. A case may be assigned to several tasks. Freeze fixes the
agreement by commit and requires the user's agreement to the scope. Shared changes and findings are resolved in proposal review.
`tasks` is a list of mappings with `id`, `repo`, `title`, and `cases`;
`depends_on` references task IDs in the same repo. An optional integer `priority`
orders tasks: a higher number comes first and document order breaks ties. The same ID in different
repos identifies different tasks; duplicate ID and repo pairs are invalid.
When a review adds a task to adapt an already implemented task to a changed
case or contract, its `addresses` list names that task's ID in the same repo.
The original task and its historical evidence remain unchanged; delivery also
requires the addressing task and the current complete case verification.

Optional `sprints` is an ordered list of `{id, tasks}` mappings; each task entry
is `{task, repo}`. Each task/repo pair, including cancelled tasks, appears
exactly once. Omission creates one implicit group. Changing grouping in a frozen
agreement requires proposal review, but grouping alone does not restart a task.
Status derives readiness from task integration: every member must be integrated;
a cancelled member is not silently treated as integrated. It reports available
integration commits and whether a later sprint in the same proposal is already
integrated in that repo. Tasks may be advanced out of sprint order and retain
their individual integration approvals. A sprint is an organizational grouping
and creates no separate integration, test record, delivery, or deployment. A
ready sprint reports configured remotes as push reminders; freezing a proposal
and completing delivery also report relevant configured remotes. No push is
performed automatically.

A review records a `review` mapping with `reason`, `actor`,
`proposal_changed`, `affected`, and the finding `decisions`. Each `affected`
entry has `task`, `repo`, `reason`, and `source`. `source: declared` records an
explicit declaration; `source: derived` records an impact found by comparing
task definitions, assigned cases or verifications, shared contracts, and
dependencies. When declarations are present they must include every derived
required task or the review is rejected. A review that changes the proposal
restarts each affected, not-yet-implemented task from a valid clean base as
described in §4.7.4; the task waits or blocks instead of restarting when the
base cannot be accredited. Implemented tasks are never reopened; a new addressing task
carries adaptation work.

### 4.4 Delta

Each delta document starts its spec-module with `## PREFIX`. Items use the catalog
grammar and `Delta` of `new`, `modified`, `removed`, or `moved`.
Moves specify `Origin` and `Destination`. Cases outside a requirement block
specify `Requirement`. A draft may use provisional IDs such as
`CORE-NEW-readiness` or `CORE-R-NEW-health`. Freeze allocates permanent IDs.

### 4.7 Tasks and plans

#### 4.7.1 Plan files, Markdown binding and review

A task is scoped to a proposal, task ID, and repo. Its local plan is stored at
`docs/plans/<proposal>/<task>/plan.yaml`. Local plans record the
pinned code base, frozen revision, scoped phases, paths, tests, and versioned
artifacts needed from other repos. A sibling `plan.md` carries the detailed plan.
Its shared context and `## Phase ID` sections are bound to YAML phase IDs;
`markdown_sha256` and per-phase review fingerprints bind the reviewed document
and relevant structured inputs. An independent verifier reviews changed phases
and all phases when shared inputs change. The helper blocks a new implementation
or evidence transition if the reviewed Markdown is missing or does not match;
it does not fabricate a review for historical records. A refresh onto a newer
integration base preserves the existing plan and Markdown, conditionally pins
the integration ref, and supplies the merged worktree commit to the reviewer.
The plan records `repo`, `task`, `proposal`,
`revision`, `base`, `state`, the task definition and agreement fingerprint,
dependency commits, completed phases, tested commit, configuration specs SHA,
the proposal `review` snapshot, and applicable local attempts when those fields
exist. Closing a plan with newly verified phases requires the independent plan
verifier to return a `review` with `examined`, `evidence`, `conclusion`, and
optional `data_changes`; the result is stored as `independent_review`. A
verifier-identified data change outside the declared phases blocks closure.

#### 4.7.2 Verification parts, persisted-data phases and plan fields

The structured YAML retains phase paths and other fields required by the helper;
phase goals and task-part descriptions are optional there and can remain solely
in Markdown. Persisted-data transition fields remain structured for validation.
A phase may declare `review_depends_on`
as a list of relevant phase IDs; omitted declarations conservatively depend
on every other phase; use `[]` only after assessing that the phase is
independent. Transitive dependencies propagate review.
Each phase has `id` and `paths`, with optional `goal`, `tests` and `artifacts`;
an artifact identifies its repo, path, and commit. The optional plan `evidence`
lists requirement, path, line, and symbol references that will be resolved in the
delivery candidates; `regression` can identify case or requirement IDs to include.
A phase that writes persisted data declares `changes_data: true`, `previous_states`,
`transformation`, tests, and at least one automated `test_links` entry; its
tests include a test with existing data. Obvious migration-like paths
(`migrations/`, `versions/`, `alembic/`, `*.sql`, and `*migration*.py`) require
that declaration. A phase may state `changes_data: false` explicitly; when supplied, the value
must be boolean. For paths that do not look like migrations, an omitted value
is currently accepted and the independent review remains responsible for
identifying undeclared data changes.
`verification_parts` records each assigned case and its explicit test links.
A part has `case`, `mode: automated`, an optional `description`, and a `tests` list
whose entries contain `repo`, `suite`, `classname`, and JUnit `name`. Each part
requires at least one explicit automated test link, and each link must pass at
the tested commit. Even when product validation is manual, the task contribution
must have its own automated test evidence; manual validation belongs to
delivery. Phases may add automated `test_links` with the same link fields;
tasks with no assigned cases require at least one such phase link. Historical
plans with manual-only task parts cannot accredit a new evidence transition
without automated evidence.

#### 4.7.3 Implementation, assessment and integration

After local suites and task verification parts finish, an `implement` role
assesses the tested changes against the reviewed plan and records its examined
sources, evidence and conclusion in `plan_check`. The assessment is bound to the
tested commit and Markdown hash; unresolved findings or detected checkout changes
block the transition. Git-ignored files are outside this clean-check scope. This is an agent assessment and does not establish semantic
completeness or execute additional tests named only in prose.
Before integration and delivery the helper checks the persisted local reports,
log, suite definition, inputs and results against that historical verification;
missing, altered or inapplicable evidence blocks the transition.
The approved task runs in
its own worktree. Integration follows the dependency order and requires approval
for each source and destination pair. Integration approval is bound to the
displayed source SHA and destination SHA and decision actor. The default flow
(`integrate --auto`) grants that approval itself when every integration check
passes, so no user step is needed; `--approve TOKEN` remains for manual use. A durable Git record under
`refs/dsdd/integrations/<proposal>/<task>/<repo>/` binds that approval to the
resulting integration candidate. A task counts as integrated for dependencies
and delivery only when an applicable approved candidate is in the selected
history and its implemented plan matches. An integration performed outside the
harness does not itself constitute approval.
An implemented dependency contributes its implementation-record commit and
separately identifies the earlier tested code commit. Plans record those
dependency inputs. Implemented tasks are never reopened (§4.3); a later finding or
review leaves an implemented task and its evidence unchanged.

Resuming or retrying an operation keeps its configuration specs SHA, and neither
constitutes an approval. `--retry` repeats an attempt. An explicit new verification
(`--new-verification`) may pin a later configuration specs SHA to adopt a newer
suite definition, retaining the candidate code and applicable prior attempts.

Selective local verification. When a suite declares `select`, `implement` runs
only the test files linked to the task plus the `guard` files, instead of the full
suite. The files are the pure mapping of the links of the task's `requested`
points for that repo and suite: `pytest-module` maps classname `tests.test_x` to
`tests/test_x.py`; `path` maps a classname `dir/x.test.ts(x)` to itself. Files
(sorted, unique) and the guard files are passed in `DSDD_SELECTED_FILES`, space
separated. The helper expands each guard glob itself against the files of the
candidate commit (shell semantics: `*` does not cross `/`, dotfiles need an explicit
dot); a name starting with `-` is prefixed with `./`. The runner always sets or removes that
variable in the child environment, so `deliver` and full runs never see an
exported value. The suite runs in full (variable undefined) when any link cannot
be mapped, a mapped file is missing from the candidate, a guard pattern matches
nothing or a matched name contains blanks (the reason, such as `guard pattern
matched nothing: PATTERN`, is recorded), the task is the last
non-cancelled task of its repo in the proposal (every other one is `implemented`
or `integrated`), the operator passes `--full-suite`, or the suite has no
`select`. Only a selective attempt adds `inputs["selection"] = {mode: "linked",
files, guard}` to the signature, so a full attempt is never reused as selective or
vice versa; the mode, reason and counts are recorded in the attempt's `selection`
(not in `inputs`). Every linked test must be present in the JUnit of a selective
attempt, complete or not; a missing one blocks with `selected test missing in JUnit`. Re-verification does not recompute
the "last task" decision, which changes over time: it takes the recorded
selection and checks that the files mapped from the current links are among the
recorded ones and that the guard equals the pinned definition. The decision of
each suite is saved in the operation (`resume`) and in the local state (`--retry`)
and reused while the files mapped from the current links are among the saved ones
and the guard matches; otherwise it is recomputed and the attempt records
`recomputed`. A new `implement` without `--retry`, or `--full-suite`, decides again. `deliver` always runs complete suites.

#### 4.7.4 Restart and cancelled dependencies

Implemented tasks are never reopened (§4.3): a restart applies only to a task
that is not yet implemented, and adaptation work of an implemented task goes to
a new addressing task.

A later proposal review preserves work but
invalidates checkpoints or evidence whose applicable inputs changed.

A restart is identified by product, proposal, task, repo, and proposal
revision. Its durable record lives under
`restarts/<product>/<proposal>/<task>/<repo>/<revision>.json` in the local state
directory. The record holds the previous task commit, integration base,
dependency commits, and prepared or activated candidate. The discarded history
is preserved under
`refs/dsdd/snapshots/<proposal>/<task>/<repo>/<revision>/<commit>` for
inspection only; the activated candidate is recorded under
`refs/dsdd/restarts/<proposal>/<task>/<repo>/<revision>`. A restart refuses to
move any ref when the worktree has local changes, a required dependency is not
applicable, the snapshot or restart ref conflicts, or a concurrent update
changes the old task ref. Previous answers, checkpoints, attempts, and
approvals remain historical; they do not accredit the new revision.

An affected, not-yet-implemented task whose proposal changed restarts from the
latest valid integration base plus applicable implemented dependency commits.
It discards its own previous code advances, and its full plan and independent
review are generated again with the new review, decisions, findings, and pinned
commits. If a required dependency is not implemented or the base cannot be
accredited, the task waits or blocks instead of restarting.

If an incorporated dependency is cancelled, the dependent task remains blocked
and its work is preserved until review selects a valid base or cancels it. Keep
the existing task worktree and its history intact. After proposal review chooses
a valid base, prepare a separate checkout from that base and port only the task's
work, resolving any conflicts there. Preserve the original task commit under an
archive ref, check that the cancelled commit is not an ancestor of the prepared
candidate, and conditionally update the task ref only when the original ref and
checkout are unchanged. Reverify the affected plan and work. If the work cannot
be mapped or preserved, leave the task blocked with a diagnostic.

### 4.11 Contract sources

Each shared contract describes one interaction and has its own file under
`contracts/` in specs. A frozen proposal records its ID, relative path, source
revision and content hash. Each participant uses independent tests; the
harness does not interpret the contract format or infer test behavior from a
matching copy.

### 4.12 Contract copies

Participant repositories carry applicable files in `contracts/` and an entry
per file in `contracts.lock`. The lock records source revision and hash.
Implementation synchronizes applicable copies; implementation and delivery
verify each participant's copy and lock against the frozen source.

### 4.13 Findings

Record a finding in its task repo with summary, evidence, and affected tasks
or phases. Flag it as blocking only for the affected work. Use proposal review
for its disposition, shared scope changes, and known-defect decisions.
The local record is `docs/plans/<proposal>/<task>/findings.yaml`; a finding
does not itself add or change a task in a frozen proposal. An implemented task
is not reopened for a later finding (§4.3).
Each finding has an ID, summary, evidence, repo, task, source commit, affected
task/repo pairs, blocking flag, actor and optional phase. Proposal review records
its decision, reason and actor in the frozen agreement. New finding IDs use a
random UUID and each new finding commit has its own ref under
`refs/dsdd/findings/<proposal>/<task>/<repo>/`. The query also reads restart
snapshots. Distinct records with the same ID block
finding queries with an ambiguity diagnostic; existing records are not
rewritten or automatically assigned to historical decisions.
CLI task planning, implementation and finding writes use a shared cooperative
per-task lease across state directories for the same OS user and host sharing
`/tmp`; direct non-cooperating writers and other hosts remain outside its scope.
Pending nonblocking findings permit delivery preparation and testing, but all
findings of selected proposals must be reviewed before publication. A deferred
or postponed decision reviews a finding without resolving it. A reviewed
nonblocking finding may remain open; a deferred blocking finding continues to
block the affected work. Blocking findings stop the
affected work, including candidate preparation where the affected task belongs
to a selected proposal.

### 4.15 Product map

`specs/_map.yaml` records `spec_modules`, per-repository baselines, and inferred
or verified entry points. Closing a spec-module records its sources and verified
entry points. Delivery updates the baselines and map with the catalog and
delivery record in one specs commit. Entry points identify their repo, path,
source commit, state and associated requirements where verified.

### 4.17 Case verifications

A case verification (stored in `points`) belongs to a case and has a stable ID, mode, platform, participants,
steps, and expected result. An automated verification links tests by repo, suite,
classname, and observed JUnit name. A shared verification names its contract, which
identifies one interaction, and links separate producer and consumer tests. A manual verification
contains the steps and expectation for a person using an available environment.
Published verifications are stored in `specs/_points.yaml`; frozen proposal
verifications are stored in their agreement. `validate` checks that each
automated link's suite exists in the pinned manifest without executing it.
The JUnit identity is checked against reports when the suite runs. A case ID
in a test name does not create a link.

### 4.18 Results and release

#### 4.18.1 Confirmation

The local delivery state stores the last presented selection separately from
the last confirmed selection. The presented selection includes the complete
candidates and `configuration_specs_sha`. Confirmation binds actor, candidates,
selected proposal revisions, required verification IDs, selected suites and their
effective definitions. A new preview is not confirmation. After checks complete, a separate final
confirmation binds the actor and selection, current point definitions,
contracts, matrix, applicable manual decisions and suite attempts. It is
presented in a non-preview delivery result and accepted only in a separate
`--confirm-close` action. The helper rechecks both confirmations and current
evidence under its publication coordination immediately before publication;
unrelated past attempts and the provenance SHA alone are excluded from this
final fingerprint. When specs advances,
delivery reloads the manifest and recalculates the catalog, selection and
applicable evidence; a change to that confirmed selection requires another
explicit confirmation. Attempt fingerprints include effective suite inputs and
the complete assigned verification set, but not the specs provenance SHA. A
changed set repeats the whole suite; an applicable reused attempt retains its
original provenance.

#### 4.18.2 Matrix, snapshot and release evidence

A delivery pins the revision of each selected proposal and each platform
candidate SHA. A suite attempt records its configuration specs SHA, effective
definition, execution commit, applicable contracts and verification set,
environment fingerprint, log, reports and individual results. A complete
execution has an allowed exit code and valid required reports; it can still
contain no executed tests. Every selected suite needs at least one passed or
failed result. Duplicate normalized JUnit identities within a suite block
evaluation. Each automated link must resolve to an applicable, non-skipped
result.
The closure publishes
the updated catalog, map, and delivery record in specs together.

Delivery results also contain `case_summary`, grouped by case and platform,
with constituent point details. A failure dominates; otherwise pending or
blocked points yield pending, all omissions yield omitted, and passed plus
omitted points yield `partially_verified_with_omission`. After non-preview
preparation the checkout has `release/<delivery>/matrix.yaml`, grouped by
case/platform; only manual `result`/`reason` and the exceptions list are
editable. Generated results are written to immutable content-addressed files
in its `results/` directory, and the delivery output names the current snapshot.
On publication, the applicable snapshot is also committed as
`published-results.yaml` alongside the release record; the editable matrix and
local snapshot directory remain user-owned checkout files. The helper never overwrites the editable matrix. The non-preview result names
`editable_matrix` and `results_snapshot` relative to the specs checkout; in the
matrix, edit only the manual `result` and `reason` fields or append explicit
failure exceptions. `pending` replaces a recorded manual result; recorded
exception entries are not deleted. After editing, delivery runs again to
incorporate the decisions. The snapshot, rather than an old editable value,
shows the currently applicable result. A persistent local owner marker
blocks a second state directory for the same delivery. When the selected matrix
or its relevant candidate inputs change, the helper preserves the previous file
and creates a new generation. It first records any pending decisions against
the previous pinned selection, when that context is available. Applicable
historical results remain in local evidence; the new editable fields start
empty. When the selection changes, the helper returns the new `editable_matrix`
path and the previous generation remains in the checkout. If the previous inputs
cannot be established, unrecorded edits block the transition; preserve the old
file and inspect the diagnostic. Prior matrix
generations are checked for late edits before publication, and their original
bytes are preserved in local matrix history for inspection. The helper detects
changes while reading and rechecks the file
before publication. A local journal records the before/after manual evidence
and matrix hash while importing edits. An interrupted update is completed only
when its inputs still match; ambiguous changes block with the journal preserved
for inspection. An external editor that ignores coordination can still write
after the final check; the helper cannot prevent that race. The published
`release/<delivery>/release.yaml` records the selected revisions, candidates,
matrix, blockers, suites, configuration specs SHA, confirmed selection and
actor. A blocked delivery keeps reports and diagnostics without creating that
published delivery record; it keeps its evidence on the local Git ref
`refs/dsdd/evidence/RELEASE`, and the current issues file is read with
`git show refs/dsdd/evidence/RELEASE:release/RELEASE/issues.md`. A verified close
publishes the release evidence and catalog in one commit on the docs integration
branch.

#### 4.18.3 Manual results and exceptions

Manual evidence records the point, result, actor and applicable inputs.
An exception names its failed test and attempt, or its manual result, and a
reason; it does not change a failed result to passed or cover a pending link.
A concrete failed proposal verification can be explicitly accepted; this does
not cover pending checks.

A delivery manual entry has `point` and `result` (`passed`, `failed`,
`pending`, `blocked`, or `omitted`); blocked and omitted entries require a
`reason`. The helper records its actor and input signature, without recording an
environment note. A manual exception names `point`, the failing result ID as
`attempt`, and `reason`; `defect` is optional. An automated exception names
`repo`, `suite`, `classname`, JUnit `name`, `attempt` and `reason`; `point` is
required for a linked failure and omitted for an unlinked failure. The helper
records the actor and accepts only the matching failure in that attempt.
Accepted failures remain failed and omitted manual checks remain omitted.
The recorded actor is the manifest's configured decision identity
(`product.actor`); the person confirms the result and does not supply an actor
field. A wrong identity is corrected through a manifest update (§4.1), not
through delivery input.

#### 4.18.4 Trace diagnostics and untraced

Delivery reports unresolved code evidence and map references as
`trace_diagnostics` without blocking solely for those absences; strict spec
review still validates its own evidence. The final confirmation includes the
presented trace diagnostics and corrections. In materialized catalog documents,
the helper can repair a deleted evidence path when Git identifies a unique
100% rename, the added file is byte-identical and no other added path has that
content. It reports the old and new citation; ambiguous cases remain diagnostics.
An invalid or non-ancestor delivery baseline is treated as unknown rather than
a proven empty change.

When no delivery baseline is available, `untraced` for that repository is
`null` (unknown), not an empty diff. A verifiable Evidence commit that is an
ancestor of the candidate can identify changes to its cited path; this does
not establish complete repository impact or trace coverage.

### 4.19 Early hooks

Hooks are optional early warnings installed in an agent environment. They do
not own state and are not part of task or delivery records. A pre-edit check
denies direct agent writes to clearly harness-owned paths: `product.yaml`,
`specs/_map.yaml`, `specs/_points.yaml`, frozen proposal agreements and deltas,
release records, task plans and findings, and `contracts.lock`. A post-edit
check parses a spec-module or proposal delta with the shared grammar and reports
diagnostics once per changed result; drafts may remain incomplete. A session
notice only identifies the product and the status query. Hook presence,
absence, failure, or disablement never substitutes for the mandatory checks in
the deterministic operations. See `docs/hooks.md` for per-environment
capabilities and limits.

## 5. States and transitions

A task is planned and implemented in its own worktree. A local dependency may
be developed after its predecessor is implemented; integration follows the
dependency order and requires approval for each source and destination pair
(§4.7.3).
If an incorporated dependency is cancelled, or a proposal review affects a
not-yet-implemented task, §4.7.4 applies: the task restarts from the latest valid
integration base plus applicable implemented dependency commits, and it waits
or blocks instead of restarting when its base cannot be accredited. Implemented
tasks are never reopened.
The tested code commit and the later commit recording implementation are
distinct. A finding can block the affected work; changes to a frozen proposal
require review. A delivery requires both persisted confirmations of §4.18.1 (its
presented selection, and the closure with the applicable evidence) before
publication. Resuming an
operation preserves its configuration and does not itself constitute approval
(§4.7.3).
Task status, operation status and suite-attempt status are distinct: a task may
be pending, planning, draft, planned, implementing, implemented, integrated or
cancelled; an operation may be running, waiting for a role, blocked,
interrupted, complete or superseded; an attempt may be running, finished or
interrupted. An operation record stores `supersede_key` (additive; older records
lack it): `PROPOSAL/TASK/REPO` for `plan`, `implement`, `finding` and
`integrate`, and `deliver/RELEASE`, `propose/REF`, `review/REF` or `specs/MODULE`
for the others. Starting a new operation with the same key retires older
unfinished attempts (`blocked`, `waiting-role`, `interrupted`, or `running` with
a dead process, but not a `waiting-role` whose skill request is recent): they
remain stored as `superseded` with `superseded_by` and `superseded_at`, are no
longer listed, and cannot be resumed. `task` keeps linking operations to task
rows and is unchanged. A `running` operation holds the lock `operation/ID` while
its process lives; a free existing lock file marks it orphaned and readers
report it as `interrupted` without writing. `workflow.py ops --cancel` sets
`superseded_by: "manual"`; `ops --prune --yes` moves records unchanged to
`operations-archive/DATE-STATE/` and `ops --restore` returns them.

A closed plan starts `planned`; the task becomes `implementing` when
implementation begins, before the agent writes code, and remains so until all
phases are implemented.
Execution completion, verification passed and acceptance with exception are
different outcomes. A delivery candidate whose reachable history contains
excluded or cancelled task work is blocked even if reverted. Previously
delivered work is recognized through its delivery record; missing provenance
must not be treated as proof that the history is clean.
Delivery reports unresolved code evidence and map references as
`trace_diagnostics`, and `untraced` is unknown (`null`) without a delivery
baseline; neither blocks by itself. See §4.18.4.
