# Batura Quality migration inventory

The upstream baseline is Batura Quality 0.6.0 at commit
`9a5bee7378ada244827d6c374a469a80b2a2bab9`, subtree `plugins/batura-quality`
(tree `9555997371827e3e1e3a3a3885cf31c6f90e98c8`). The SHA-256 of the historical
Git archive was verified as
`4228e2ddb979a83f16e99e0bdb829d6e46bc5502c038ed1abe0b31b68a4d51a0`.

The local bootstrap has seven modified upstream scripts and four added files.
The modified scripts add local repo paths and refs, FastAPI and Next.js
discovery, and safeguards around the legacy release flow. Those are reference
behaviors. The standalone harness derives them from its own configuration,
rules, and isolated execution.

The checks below describe the behavior required before each port can be
accepted. Only the JUnit checks currently run in this repository.

## Data model

| Upstream sections | DSDD decision and destination | Characterization or acceptance check |
| --- | --- | --- |
| §4.1, §4.11, §4.12 | Adapt product config to local integration refs and repo-owned `dsdd.yaml` suites. Keep frozen contracts in docs and applicable versioned copies in the code repos. Retain external material as optional references passed to individual operations. | Discover a product from a worktree. Give a joint suite an exact candidate checkout per participant. Validate a copy against the frozen revision after the catalog has advanced. |
| §4.2, §4.4, §4.17, §4.18 | Keep the format-2 catalog grammar, stable IDs, English Given/When/Then, and approved links for legacy test names. Remove `Origin: internal`. Extend deltas to carry explicit moves and links to identify the repo, suite, and verification point. | Parse a draft with diagnostics. Move a requirement and its cases across modules without breaking links. Reject duplicate IDs and preserve retired IDs. |
| §4.3, §4.5, §4.7, §4.13, §5 | Adapt shared proposals, local plans, decisions, findings, and state. Key local tasks by proposal, task ID, and repo. Freeze revisions by commit. Track explicit dependencies and replacements. Drop sprints, client-specific fields, planned versions, and the proposal-wide branch. | Cancel an integrated task and record its replacement. Keep findings visible when a task branch is archived. Keep unrelated tasks eligible after a revision. |
| §4.8–§4.10, §4.14, §6 | Keep pinned release candidates and traceability. Replace the case-by-platform matrix with verification points, versioned attempts, and a single conditional commit for catalog publication. Manual results in external environments rely on the person's reported result for the delivery. | Match two independent contract results to one point. Reuse an attempt across proposals and regression. Count a reported external manual result without inspecting the deployment. Recalculate a concurrent catalog close. |
| §4.15 | Adapt the map to pinned commits, partial inventory, and revisitable module boundaries. Persist discoveries so drafting can reuse them. | Resume drafting with earlier findings. Distinguish inferred relationships from verified links. Remove a retired entry during closure. |
| §4.6, §4.16 | Retire estimates and client questionnaires. Record clarifications in the operation that needs them. | Resume an operation with its confirmed answers and no questionnaire artifact. |

## Scripts

| Upstream component | DSDD decision and destination | Characterization or acceptance check |
| --- | --- | --- |
| `qlib.py` | Extract pure catalog grammar, field patching, Git reads, and JUnit result interpretation into `specs/`, `git.py`, and `testing/junit.py`. Use a catalog-wide ID index and explicit sources for reads. Replace worktree discovery, old ref selection, client fields, and legacy run loading. | The JUnit port keeps test identity and passed, failed, and skipped results. [Implemented tests](../tests/test_junit.py) cover missing, malformed, empty, and populated reports. Catalog and Git ports still require pinned-read and moved-ID checks. |
| `validate.py` | Adapt grammar, ID, link, and contract diagnostics. Expose operation preconditions in `validation.py` for CLI reads, adapters, and transitions. | A draft defect appears in `validate` and blocks its transition. A valid scoped hook result is reused until an input changes. |
| `doctor.py` | Move infrastructure detection into `setup`. Use configured branches, repo instructions, and declared suites. Keep useful stack detection as hints. | Identify an empty repo and an existing runner. Treat a full run with failing tests as usable infrastructure. |
| `show.py` | Port selective lookup to the CLI using the catalog index and shared delta effects. | Show an item after it moves, a withdrawal, and the diagnostics of an incomplete draft. |
| `map.py` | Adapt individual extractors and reference checks in `specs/inventory.py`. Treat extractor matches as evidence to assess. Reuse extraction when closing a delivery at fixed candidates. | Read a pinned commit with a conflicting worktree. Verify a relation from evidence and keep ambiguous matches pending. |
| `sync_contracts.py` | Port pinned reads and copy comparison into the shared contract operations used by synchronization and validation. | Verify an applicable contract subset and reject an edited copy with a hash mismatch. |
| `findings.py` | Adapt versioned queries and recording in `findings.py` and proposal review. | Collect the same finding from task and integration refs once. Keep its origin and history after a review. |
| `status.py` | Port ref lookup patterns. Derive task-by-repo state, scoped blockers, and eligible next actions using the new model. | Return equivalent terminal actions and JSON, with the approved priority order and zero agent calls. |
| `collect_run.py` | Retain report discovery and counts where useful. Replace collection from the working directory with isolated execution and structured attempts. Evaluate coverage through the common point evaluator. | A green suite with a missing linked test leaves the point pending. A truncated group of mandatory reports cannot prove a point. |
| `matrix.py` | Adapt impact and aggregation into `delivery/coverage.py`. Consume shared delta effects and applicable attempts. | Evaluate distinct points on the same platform. Distinguish an omitted test from a failing test. Preserve the history of retries. |
| `coverage.py` | Render coverage and the manual checklist from that matrix. | Include all `High` points and explain each impacted `Normal` point, including cross-repo impact. |
| `record_result.py` | Adapt the manual result and exception recording into delivery evidence. | Associate the result with a point and candidates. Invalidate an exception when its applicable failing attempt changes. |
| `merge.py` | Keep catalog and history rendering that preserves unaffected Markdown. Move conflict and delta interpretation to shared code. Publish through `delivery/close.py` with a conditional ref update. | Run a closure concurrently with another catalog change. Recalculate without applying a delta twice. |
| `proposal.py`, `report.py` | Retire HTML and sent copies. Use shared delta queries for changes and the matrix and attempts for the terminal summary and issues Markdown. | A clean delivery prints a summary. A blocked one reports the point, candidate, evidence, and pending work. |
| `client_questions.py`, `migrate_specs.py` | Retire both entry points and their old formats. | The supported workflow uses one catalog format and operation-scoped questions. |
| `quality_hooks.py`, `hooks.json` | Keep early feedback via adapter hooks. Share diagnostics with the core and enforce required transitions there. | Skip or fail an adapter hook and demonstrate that mandatory checks still run or block. |
| `scripts/tests/test_scripts.py` and fixtures | Use legacy fixtures as a reference for retained behavior. Build DSDD fixture repos from the new schemas. | Run contract checks without the legacy fixture, plugin, or a provider. Keep separate fixtures for partial existing catalogs and empty repos. |

## Guides, agents, and plugin entry points

| Upstream component | DSDD decision and destination | Characterization or acceptance check |
| --- | --- | --- |
| `skills/setup`, `doctor.py`, `reference/claude-md-template.md` | Replace setup orchestration with the CLI. Keep repo-specific instruction and runner guidance where applicable. Use `AGENTS.md` and a relative `CLAUDE.md` symlink. | Install instructions idempotently and diagnose the same suite format used by delivery. |
| `skills/specs`, `agents/repo-analyst.md`, `agents/spec-drafter.md`, `agents/spec-verifier.md`, `reference/modules.md` | Adapt inventory, partial-catalog drafting, and independent semantic verification. Draft from persisted scoped findings. Retire migration and out-of-process catalog rewrites. | Allow independent verification to expand the search. Revalidate only a corrected element and its dependents. |
| `skills/propose`, `skills/propose-review` | Adapt the shared agreement, freeze, compatibility check, and decisions on findings. | Allow two compatible changes in one module, then block withdrawal of a requirement whose case is being changed. |
| `skills/plan`, `agents/plan-verifier.md` | Adapt local planning and independent verification. Move implementation and integration orchestration into the CLI. Keep checks for persisted data and versioned dependencies. | Verify compatibility with pre-existing data. Scope a stale plan check to its changed phases and dependencies. |
| `skills/deliver` | Move automated execution, manual recording, and closure into the CLI. Keep the case-specific manual steps and expected results, and replace the old sequence, force flag, HTML, and PR workflow. | Deliver a change from pinned commits with no agents and publish the catalog, map, and release together. |
| `agents/suite-runner.md`, `agents/spec-migration-reviewer.md` | Retire both orchestration roles. Use the deterministic suite runner, one catalog format, and provider-independent briefs for retained semantic roles. | Run a clean release with zero model calls. |
| `reference/stacks/` | Use individual stack notes for detection, test commands, and JUnit conversion when supported by a fixture. Treat a real joint suite as a declaration in its executor repo. | Verify individual repo JUnit output and a pinned joint suite without depending on the development instance. |
| `reference/data-model.md`, `reference/process.md`, `reference/output.md`, `reference/language.md` | Use the historical rules to identify retained behavior. Document only the DSDD format and workflow in the new repo. Keep English fixed. | New fixtures and terminal output use the same schema and grammar. |
| `.claude-plugin/plugin.json`, `commands/quality-status.md`, `templates/` | Retire registration, slash-command routing, and HTML templates. Use the standalone CLI and its structured output. | Install and run without the provider plugin or any template files. |

## Next implementation dependency

Implement Git roots, local refs, and pinned reads before product discovery. That
provides the source boundary for configuration, the catalog parser, and the
first read-only CLI commands. Keep JUnit interpretation independent of suite
execution and point eligibility so setup, implementation, and delivery can
share it.
