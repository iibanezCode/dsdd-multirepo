# DSDD data model

Use `show.py --model --list` for the index and `show.py --model NUMBER` for
a section. Use `show.py --root DOCS --propose REF --task T01` for the task's
catalog index and name specific case IDs to read their contents.

## 1. Repository layout

Docs owns the product manifest, catalog, contracts, frozen proposals, and
releases. Code repos own suite declarations and local plans, findings, and
implementation evidence. Operation requests and checkpoints live outside
the product checkouts.

## 2. Identifiers

Use a module prefix and stable requirement, case, parameter, and decision
IDs. The catalog index resolves each ID to its current location. Task IDs
such as T01 are unique in their proposal and have a local plan in each
participating repo.

## 4. Artifacts

### 4.1 Product and runners

`product.yaml` in docs declares schema 1, product ID, docs repo ID, decision
actor, and `repos`. Each repo declares its unique name, path relative to docs,
local `integration` branch, stack, and platforms.

`dsdd.yaml` in a repo declares schema 1 and a mapping of test suites. A suite
defines an argument-array `command`, required relative `junit` paths, optional
`complete` exit codes, `requires`, `exclusive`, `environment`, and
`regression`. The executor uses a pinned checkout of that repository.

### 4.2 Catalog

A module lives in `specs/PREFIX.md`. A requirement heading is
`### PREFIX-R01 · Title` and its case heading is
`#### PREFIX-001 · Title`. Use English field names and Given/When/Then.
A requirement includes `Statement` and evidence of the claimed behavior.
A case includes `Type`, condition and expected observable outcome, and
`Verification` entries by platform and mode.

Use `- **Evidence** (internal): REPO@SHA path:line · symbol` for code
evidence. Requirements and cases may move with their IDs. Retired IDs stay
reserved. Use the module index to locate moved items.

### 4.3 Proposal

The agreement records the title, objective, catalog base, ordered tasks,
changed-case verification points, any new modules and shared contracts,
and review decisions. Each task declares its ID, repos, cases, and
dependencies. Each changed case has one responsible task. Freeze fixes the
agreement by commit. Shared changes and findings are resolved in proposal review.

### 4.4 Delta

Each delta document starts its module with `## PREFIX`. Items use the catalog
grammar and `Delta` of `new`, `modified`, `removed`, or `moved`.
Moves specify `Origin` and `Destination`. Cases outside a requirement block
specify `Requirement`. A draft may use provisional IDs such as
`CORE-NEW-readiness` or `CORE-R-NEW-health`. Freeze allocates permanent IDs.

### 4.7 Tasks and plans

A task is scoped to a proposal, task ID, and repo. Local plans record the
pinned code base, frozen revision, scoped phases, paths, tests, and versioned
artifacts needed from other repos. A phase with a persisted-data change
records prior states, transformation, and tests. The approved task runs in
its own worktree. Integration approval is bound to the displayed source SHA
and destination SHA.

### 4.13 Findings

Record a finding in its task repo with summary, evidence, and affected tasks
or phases. Flag it as blocking only for the affected work. Use proposal review
for its disposition, shared scope changes, and known-defect decisions.

### 4.17 Verification points

A point belongs to a case and has a stable ID, mode, platform, participants,
steps, and expected result. An automated point links tests by repo, suite,
classname, and observed JUnit name. A shared point names the contract and
interaction and links separate producer and consumer tests. A manual point
contains the steps and expectation for a person using an available environment.

### 4.18 Results and release

A delivery pins the revision of each selected proposal and the candidate SHA
of each repo. A complete suite attempt includes its required JUnit reports.
The matrix joins the applicable evidence by point. Manual evidence consists
of the point, result, and environment reported by the person. The closure
publishes the updated catalog, map, and delivery record in docs together.
