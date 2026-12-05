# Plan: single source of truth in `reference/data-model.md`

Status: revised after independent audit (2026-12-03). Nothing in this plan has
been executed.
Scope: documentation and skill text only. No Python behavior changes.

## 0. Resolutions taken from the audit

The audited draft was not executable as written. This revision changes it in
these ways:

1. **Code is the arbiter, not the strictest prose.** The draft said "keep the
   strictest wording present in any copy". That would import three false rules
   from `docs/workflow.md` (`changes_data` omission rejected; `goal` and
   `description` mandatory) that contradict `reference/data-model.md` and
   `src/dsdd/tasks.py`. Step 0 fixes those doc sentences to match the code;
   they are not carried into the model.
2. **Subsections must be one heading level deeper than their parent.** The
   `SECTION` regex in `src/dsdd/show.py` ends a parent at the next heading whose
   level is less than or equal to the parent's. `### 4.7` therefore only
   includes `#### 4.7.x`, not `### 4.7.x`. All new children use `####`.
3. **Model first, skills second, workflow last.** Step 1 adds the canonical text
   without deleting anything from a skill. Each skill is changed in its own
   commit, together with its updated "read model section" instruction.
4. **`dsdd-plan` must read the restart subsection.** If `4.7` is split,
   `dsdd-plan` reads `4.7.1 4.7.2 4.7.4`, not `4.7.1-4.7.2`; the latter would
   omit the replan rule the skill keeps. `--model` takes separate arguments, not
   a range.
5. **Sprint ordering is added to §4.3.** Both `docs/workflow.md` and
   `dsdd-propose` say tasks may be advanced out of sprint order; §4.3 does not.
   It must say it before the copies are shortened.
6. **Conditions that only exist in a skill are made explicit.** These include
   the configuration SHA shown in delivery preview, `pending` as a replacement
   for a recorded manual result, the prohibition on deleting recorded
   exceptions, the "test with existing data" for persisted-data phases, and the
   difference between the manifest decision identity the helper records and the
   person's separate confirmation of a result.
7. **The inventory is expanded.** R14-R22 cover integration approval,
   `trace_diagnostics`/`untraced`, resume vs. new verification, setup manifest
   confirmation, freeze agreement, delta grammar, agreement/task fields,
   review `affected`/derived coverage, and "implemented tasks are never
   reopened".
8. **The checks are expanded and made mechanical.** C1-C8 add a section
   resolver, parent/child containment, command/flag coverage, and per-stage
   token measurement. `measure.py` does not exist; the measurement command is
   given explicitly.
9. **Rollback is reverse-order.** Later steps cite subsections created by Step 1;
   reverting Step 1 alone leaves dangling references.
10. **The dirty tree is handled explicitly.** The working tree has many
    uncommitted and untracked files, including `src/`, tests and planning docs,
    not only the target files. Step 0 records the full state, preserves
    unrelated work, and establishes a baseline in which the current tests can
    run (a branch/worktree that includes the untracked sources). It does not
    silently build the docs baseline on a tree whose source state is not
    recorded.

## 1. Goal and non-goals

Goal: every normative rule (field lists, states, confirmation model, formats)
is defined once in `reference/data-model.md`. Skills keep judgment rules,
commands, confirmations, prohibitions and the triggers that tell an agent when
to load a section. `docs/workflow.md` keeps command formats, flags, examples and
response fields. This reduces duplicated prose and tokens loaded per skill
invocation without making a rule unreachable.

The model documents **current behavior**. The code in `src/dsdd/` is the
behavioral arbiter. If a doc sentence disagrees with the code, this plan fixes
the doc (Step 0); it never changes a rule to match a stricter but false
sentence.

Non-goals:
- No change to `src/`, `scripts/` or tests. Token-cost work on JSON output and
  request payloads is a separate plan.
- No change of behavior or of any rule's meaning. Except for the documented
  falsehoods fixed in Step 0, this is a move/merge, not a rewrite of policy.
- No change to `docs/hooks.md` content, `docs/history/`, or the planning
  documents in `docs/` other than this one. `docs/hooks.md` stays the
  environment/installation document for early hooks; §4.19 stays the contract.
  This dual home for R9 is deliberate and recorded in this section.

## 2. Invariants

- **Stable section numbers.** Existing numbers cited by skills (`4.1`, `4.2`,
  `4.3`, `4.4`, `4.7`, `4.13`, `4.17`, `4.18`) do not change. New subsections
  are added under them; no existing section is renumbered or removed.
- **Heading depth.** A numbered parent already written with `###` gets
  `####` children. `### 4.7` + `#### 4.7.1` means `--model 4.7` includes
  `4.7.1`; `### 4.7.1` would not. No numbered heading is written at the same
  level as its parent.
- **One source, one reader.** Every rule a skill relies on is either in the
  skill or in a section that skill explicitly names. A skill that only says
  "see §X" without reading §X is insufficient unless the pointer itself states
  the rule the agent must apply at that moment.
- **Commands are real.** In skills, `show.py --model` is written with
  space-separated section numbers (`--model 4.7.3 4.7.4`), never as a range.
- **One commit per step.** Step 3 is one commit per skill. Each commit is
  independently revertible in reverse order. No step deletes a rule before its
  canonical copy exists.

## 3. Baseline (measure before any edit)

Tokenizer: tiktoken `cl100k_base` (proxy, ±25 %). The draft figures below are
from the audited tree and are indicative, not authoritative; re-measure in
Step 0.

Draft per-file figures: seven `SKILL.md` files = 3 007 tok (deliver 589,
implement 651, plan 507, propose 465, setup 372, specs 253, status 170);
`data-model.md` 4 825; `roles.md` 907; `workflow.md` 2 601.

There is no `measure.py` in the repository. Measure with an explicit command,
either with tiktoken when installed or with a labelled character proxy:

```sh
python3 - <<'PY'
from pathlib import Path
try:
    import tiktoken
    count = lambda text: len(tiktoken.get_encoding("cl100k_base").encode(text))
    label = "tiktoken cl100k_base"
except ImportError:
    count = lambda text: round(len(text) / 4)
    label = "chars/4 proxy (not comparable with tiktoken)"
files = ["reference/data-model.md", "reference/roles.md", "docs/workflow.md"]
files += [f"skills/dsdd-{n}/SKILL.md" for n in
          "setup specs propose plan implement deliver status".split()]
for path in files:
    text = Path(path).read_text()
    print(f"{path}\t{count(text)}\t{label}")
PY
```

Per-stage load (what an agent actually reads), not only per file:

| Stage | Skill | Extra material today |
|---|---|---|
| setup | `dsdd-setup` | §4.1 |
| specs | `dsdd-specs` | §4.2, §4.17 |
| propose | `dsdd-propose` | §4.3, §4.4 |
| plan | `dsdd-plan` | §4.7 |
| implement | `dsdd-implement` | `roles.md` (no model today) |
| deliver | `dsdd-deliver` | §4.17, §4.18 |
| status | `dsdd-status` | none |

Record the actual figures and `show.py --model --list` output in the Step 0
commit body. Do not write a new file under `docs/` for the ledger.

## 4. Rules inventory

Each row is a rule restated in at least two places. "Copies" are identified by
text anchors, not line numbers. The canonical home is the only place that
states the rule after the plan; other copies become commands, judgments or
pointers.

| ID | Rule | Copies today (anchors) | Canonical home after |
|---|---|---|---|
| R1 | Delivery selection and closure confirmations | `dsdd-deliver` "Show the complete selection…"; workflow deliver bullet; §4.18 "The local delivery state stores…"; §5 "A delivery requires a persisted explicit confirmation…" | §4.18.1 |
| R2 | Plan structure: phases, `verification_parts`, `test_links`, `changes_data`, `review_depends_on` | `dsdd-plan` "Write the detailed plan…"; workflow "A plan declares `phases`…"; §4.7 "The structured YAML retains…" | §4.7.2 |
| R3 | Plan-verifier `review` object and Markdown binding | `roles.md` "A `plan-verifier` result also includes…"; workflow "When closing a plan…"; §4.7 "Closing a plan…"; `dsdd-plan` "The plan verifier must return…" | Schema in `roles.md`; storage and Markdown binding in §4.7.1 |
| R4 | `assess_plan` / `plan_check` | `dsdd-implement` "For an `implement` request…"; `roles.md` "An `implement` request with `action: assess_plan`…"; §4.7 "After local suites…" | §4.7.3 |
| R5 | Editable matrix and result snapshot | `dsdd-deliver` "The non-preview result identifies…"; §4.18 "After non-preview preparation…"; workflow deliver bullet | §4.18.2 |
| R6 | Replan/restart of an affected not-implemented task | `dsdd-implement` "If the proposal review affects…"; `dsdd-plan` "If a proposal review affects…"; `dsdd-propose` "A changed proposal restarts…"; workflow "An affected, not-yet-implemented task…"; §4.3 "A review that changes the proposal…"; §4.7 "A restart is identified…"; §5 "An affected, not-yet-implemented task…" | §4.7.4 |
| R7 | Cancelled dependency: port the work to a separate checkout | `dsdd-implement` "If an incorporated dependency is cancelled…"; §5 "If an incorporated dependency is cancelled…" | §4.7.4 |
| R8 | Delivery manual results and exceptions | `dsdd-deliver` "Report unresolved manual points…"; workflow "For a delivery manual point…"; §4.18 "A delivery manual entry has…" | §4.18.3 |
| R9 | Early hooks | `dsdd-implement` "Optional early hooks…"; workflow "Early hooks" section; §4.19; `docs/hooks.md` | §4.19 (contract) + `docs/hooks.md` (environment) |
| R10 | Sprints | `dsdd-propose` "Optionally group…"; workflow "Optional sprint groupings"; §4.3 "Optional `sprints`…" | §4.3 |
| R11 | `harness` stamp | `dsdd-setup` "Setup and explicit updates stamp…"; workflow "Setup and explicit manifest updates record…"; §4.1 "An optional `harness` mapping…" | §4.1 |
| R12 | `deferred`/`postponed` decisions | `dsdd-deliver` "A deferred or postponed decision…"; §4.13 "A deferred or postponed decision…" | §4.13 |
| R13 | `addresses` | `dsdd-propose` "record the original same-repo task ID…"; workflow "A follow-up task that adapts…"; §4.3 "its `addresses` list names…" | §4.3 |
| R14 | Integration approval bound to source/destination and actor | `dsdd-implement` "Show the source and destination SHAs…"; workflow "displays both commits and an approval token…"; §4.7 "Integration approval is bound…"; §5 "integration follows the dependency order…" | §4.7.3 |
| R15 | `trace_diagnostics` and `untraced` | `dsdd-deliver` "Inspect `trace_diagnostics` and `untraced`…"; §5 "Delivery reports unresolved code evidence…"; workflow deliver response fields | §4.18.4 |
| R16 | Resume/retry vs. explicit new verification | `dsdd-implement` "Resuming or retrying keeps…"; workflow "To repeat an implementation or delivery suite attempt…"; §4.1 "A resumed implementation keeps…" | §4.7.3 |
| R17 | Setup manifest confirmation | `dsdd-setup` "Confirm these selections with the user…"; workflow "The explicit confirmation approves the manifest…"; §4.1 "Setup confirms a complete manifest draft…" | §4.1 |
| R18 | Freeze requires the user's agreement | `dsdd-propose` "Freeze with … once the user agrees to the scope"; workflow "publish the reviewed agreement"; §4.3 "Freeze fixes the agreement by commit" | §4.3 |
| R19 | Delta grammar | workflow "A delta uses the catalog's English Markdown grammar…"; §4.4 "Each delta document starts…" | §4.4 |
| R20 | Agreement/task fields, `priority`, multi-task cases | workflow "An agreement declares…"; §4.3 "`tasks` is a list of mappings…" and "A case may be assigned to several tasks" | §4.3 |
| R21 | Review `affected`, `source`, derived coverage | `dsdd-propose` "The review must identify each affected `TASK/REPO`…"; workflow "The review records its affected task/repo entries…"; §4.3 "A review records a `review` mapping…" | §4.3 |
| R22 | Implemented tasks are never reopened | §4.3 "Implemented tasks are never reopened…"; §4.13 "An implemented task is retained…"; `dsdd-propose` "keeps implemented tasks…"; `dsdd-implement` "Implemented tasks remain historical…"; workflow "An implemented task is retained" | §4.3, with a one-line consequence in §4.7.4 |

### 4.A Conditions that must survive the merge

List these explicitly in the C1 ledger. They are the conditions most likely to
be lost because only one copy states them.

- **R1:** show the complete selection **and `configuration_specs_sha`**; a
  preview is not confirmation; the closure confirmation is a separate action
  and binds the actor, selection, current point definitions, contracts, matrix,
  applicable manual decisions and suite attempts; new results or a material
  selection change require presenting and confirming again.
- **R2:** `goal` is optional; `description` is optional; `changes_data` omitted
  is accepted for paths that do not look like migrations; migration-like paths
  require the declaration; a persisted-data phase needs prior states,
  transformation, tests, and at least one automated `test_links` entry; the
  skill's "test with existing data" is normative and must be stated in the
  model; `review_depends_on: []` is used only after assessing independence;
  omitted means every other phase; transitive dependencies propagate review.
- **R3:** `examined`, `evidence`, `conclusion` required; `data_changes`
  optional; `data_changes` is not a claim of universal detection; closure is
  blocked until the plan declares a found change and its handling; the result is
  stored as `independent_review`; `markdown_sha256` and per-phase fingerprints
  bind the reviewed document, and a missing or mismatched reviewed Markdown
  blocks a new implementation or evidence transition.
- **R4:** the assessment is recorded as `plan_check`, bound to the tested commit
  and Markdown hash; unresolved findings or detected checkout changes block the
  transition; git-ignored files are outside the clean-check scope; it does not
  execute tests named only in prose.
- **R5:** the non-preview result names `editable_matrix` and `results_snapshot`;
  only manual `result`/`reason` and the exceptions list are editable;
  `pending` replaces a recorded manual result; do not delete recorded exception
  entries; when the previous selection cannot be established, preserve the old
  file and inspect the diagnostic; prior generations are checked for late
  edits; the snapshot is authoritative over an old editable value.
- **R6:** restart from the latest valid integration base plus applicable
  implemented dependency commits; discard the task's own previous code
  advances; regenerate plan and review with the new review, decisions, findings
  and pinned commits; refuse to move a ref on local changes, a non-applicable
  dependency, a snapshot/restart-ref conflict or a concurrent old-ref change;
  wait or block instead of restarting when the base cannot be accredited.
- **R7:** keep the existing worktree and history; prepare a separate checkout
  from the chosen base; port only the task's work; preserve the original commit
  under an archive ref; check the cancelled commit is not an ancestor; update
  the task ref only when the original ref and checkout are unchanged; reverify;
  leave the task blocked with a diagnostic if the work cannot be mapped or
  preserved.
- **R8:** manual `result` is one of `passed`, `failed`, `pending`, `blocked`,
  `omitted`; blocked and omitted require a `reason`; accepted failures remain
  failed and omissions remain omitted; the helper records the actor and input
  signature; a manual exception names `point`, failing result ID as `attempt`,
  and `reason` (`defect` optional); an automated exception names `repo`,
  `suite`, `classname`, JUnit `name`, `attempt`, `reason`, and `point` only for
  a linked failure. Reconcile the skill's "require an explicit actor" with the
  helper: the actor is the manifest's configured decision identity
  (`product.actor`), recorded by the helper; the skill asks the person to
  confirm the result, not to type an actor field, and a wrong identity is fixed
  through a manifest update (R17), not through delivery input.
- **R9:** optional and advisory; no state; pre-edit denies direct writes to the
  listed harness-owned paths; post-edit reports new grammar diagnostics;
  presence, absence, failure or disablement never substitutes for the
  deterministic checks; `docs/hooks.md` keeps installation and per-agent
  limits.
- **R10:** every task/repo pair, including cancelled tasks, appears exactly
  once; omission creates one implicit group; grouping changes require proposal
  review; grouping alone does not restart a task; a cancelled member is not
  silently treated as integrated; status reports readiness and later-sprint
  integration; tasks may be advanced out of sprint order and retain their
  individual integration approvals; a sprint creates no separate integration,
  test record, delivery or deployment; push reminders are reported for a ready
  sprint, freeze and delivery, and no push is automatic.
- **R11:** stamp on setup and explicit updates; ordinary runs never rewrite;
  `version` is readable; `local_changes` reports unpublished harness changes;
  status reports recorded and executed values separately and flags a difference
  as information, not as an approval or compatibility claim; a missing or
  different value never blocks an operation; the recorded value identifies the
  harness used for that preparation, not the one executing.
- **R12:** a `deferred` or `postponed` decision reviews a finding without
  resolving it; a deferred blocking finding continues to block the affected
  work.
- **R13:** `addresses` names the prior task ID in the same repo; the prior task
  and its historical evidence remain unchanged; delivery requires the
  addressing task and the current complete case verification.
- **R14:** approval binds the displayed source SHA, destination SHA and decision
  actor; a durable ref records it; an integration performed outside the harness
  is not approval; integration follows dependency order and requires approval
  for each source/destination pair.
- **R15:** unresolved code evidence and map references are `trace_diagnostics`,
  not a block by themselves; strict spec review still validates its own
  evidence; the final confirmation includes the presented diagnostics and
  corrections; without a delivery baseline `untraced` is `null` (unknown), not
  an empty diff.
- **R16:** resuming or retrying keeps the configuration specs SHA; an explicit
  new verification may pin a later one; keep the candidate code and applicable
  prior attempts; `--retry` repeats an attempt, `--new-verification` adopts a
  new configuration; resuming an operation is not itself an approval.
- **R17:** setup confirms a complete manifest draft before registration; a later
  update for repo addition, relocation, local integration branch or actor is
  confirmed against the displayed manifest and specs SHA; suite edits use
  versioned manifest commits; `--run-suites` is an optional explicit check.
- **R18:** freeze fixes the agreement by commit and requires the user's
  agreement to the scope.
- **R19:** start with `## PREFIX`; `Delta` is `new`, `modified`, `removed` or
  `moved`; moves give `Origin` and `Destination`; cases outside a requirement
  block give `Requirement`; drafts may use provisional IDs; freeze allocates
  permanent IDs.
- **R20:** `tasks` is a list of `{id, repo, title, cases}`; `depends_on`
  references task IDs in the same repo; duplicate ID/repo pairs are invalid;
  the same ID in different repos is a different task; a case may be assigned to
  several tasks; higher numeric `priority` comes first and document order
  breaks ties.
- **R21:** the review records `reason`, `actor`, `proposal_changed`, `affected`
  and finding `decisions`; each `affected` entry has `task`, `repo`, `reason`
  and `source`; `declared` is explicit, `derived` is found by comparing task
  definitions, cases/verifications, contracts and dependencies; declarations
  must include every derived required task or the review is rejected.
- **R22:** implemented tasks are never reopened; a new addressing task carries
  adaptation work; historical evidence is retained; a later finding does not
  reopen or modify an implemented task.

### 4.B Duplications inside the data model

These are merges, not deletions. Preserve every condition listed above.

- **D1 — task-part automated link.** Merge the two statements in §4.7
  ("`verification_parts` records each assigned case…" and "Each task part
  requires at least one explicit automated test link…"). Keep "each link must
  pass at the tested commit" and "historical plans with manual-only task parts
  cannot accredit a new evidence transition without automated evidence".
- **D2 — persisted-data declaration.** Merge the phase-level statement and the
  plan-level statement ("A plan with a persisted-data change records prior
  states, transformation, and tests"). Keep the phase-level requirements and
  state once whether the plan-level sentence adds anything.
- **D3 — restart.** §4.3, §4.7 and §5 each state part of the rule. Canonical
  text goes to §4.7.4; §4.3 and §5 keep a pointer that names the conditions,
  including "wait or block instead of restarting" and "implemented tasks are
  never reopened".
- **D4 — delivery confirmation.** §4.18.1 holds the two confirmations; §5
  replaces its one-sentence version with a pointer that says "both
  confirmations", so the closure confirmation is not lost.

### 4.C Content that only exists in `workflow.md`

Add to the model or explicitly leave in `workflow.md` as an interface. Do not
leave it ambiguous.

| Content | Current location | Decision |
|---|---|---|
| `DSDD_CHECKOUTS`, `DSDD_CANDIDATES`, `DSDD_ATTEMPT_ID` | workflow "A suite runs in an isolated checkout…" | Add to §4.1 |
| `refs/dsdd/evidence/RELEASE` and its `issues.md` | workflow "Blocked deliveries keep their evidence…" | Add to §4.18.2, with the inspection command |
| Push reminders for sprint/freeze/delivery | workflow "Optional sprint groupings" | Add to §4.3 |
| `priority` ordering | workflow "An agreement declares…" | Add to §4.3 (R20) |
| Plan `evidence` list and `regression` IDs | workflow "A plan declares `phases`…" | Add to §4.7.2 (R2) |
| Exit codes 0/2/3/4, `resume`, `--answer`, `--retry` | workflow opening paragraphs | Keep in `workflow.md` as command interface |
| `--run-suites`, `--next`, `--state-dir`, `--exceptions` | workflow / `cli.py` | Keep in `workflow.md`; ensure the command documentation lists them |

The following are **not** duplicates and stay separate: test-link identity in
§4.7.2 (task contribution), §4.17 (case verification) and §4.18 (observed
result); contract sources in §4.11 and copies in §4.12; Markdown binding in
§4.7.1 (storage) and `roles.md` (exchange).

## 5. Principles for the edit

1. **Code is the arbiter.** A factual claim in a doc copy is checked against
   `src/dsdd/` before it is merged. A doc sentence that contradicts the code is
   fixed, not imported. This is the only allowed "rewrite".
2. **Move, do not reword.** Keep the meaning and the conditions. Rewording is
   allowed only to remove repetition or to replace a duplicated rule with a
   pointer.
3. **What stays in a skill:** when to act, what to ask the user, which command
   and flag, which confirmation, which prohibition, and the trigger that tells
   the agent to load a section (for example "if a dependency is cancelled, read
   §4.7.4"). Field names, formats, states, bindings and edge cases go to the
   model.
4. **A skill must be sufficient without opening anything it does not name.**
   Every skill's read instruction names every section that holds a rule it
   relies on. A pointer that says "see §X" is not sufficient if the agent must
   apply the rule at that moment; either the pointer states the rule or the
   section is in the read instruction.
5. **Cross-references use §N and real commands.** In skills, write
   `show.py --model 4.7.3 4.7.4`. No fixed-line references, no ranges.
6. **Subsections are `####` under a `###` parent.** Verify parent containment,
   do not assume it.
7. **Stable numbers.** Do not renumber existing sections or remove a number a
   skill cites. Add children instead.
8. **One commit per step (one per skill in Step 3).** Do not delete a rule from
   its last copy before the canonical copy is committed.

## 6. Steps

Each step ends with the checks in §7 that apply to it. One commit per step,
except Step 3, which is one commit per skill; no AI attribution in messages.

### Step 0 — Baseline and documented falsehoods

1. Resolve the dirty tree. Record the full `git status` (tracked and untracked).
   The target files, `src/`, tests and planning docs all have uncommitted or
   untracked changes. Choose one of: create a worktree or baseline branch that
   snapshots the current state (including the untracked sources the tests need)
   and work there; or obtain the user's explicit decision to work on top of the
   current tree. Do not revert unrelated user work and do not commit unrelated
   source changes as part of a docs step.
2. Record the baseline commit and the `show.py --model --list` output.
3. Capture baseline token figures with the command in §3, per file and per
   stage.
4. Fix the documented falsehoods in `docs/workflow.md` to match the model and
   the code:
   - `changes_data`: remove "a missing or non-boolean value is rejected" and
     state that omission is accepted for non-migration paths, migration-like
     paths require the declaration, and a supplied value must be boolean.
   - `goal`: make it optional, matching §4.7 and `tasks.py`.
   - `description` of `verification_parts`: make it optional, matching §4.7 and
     `tasks.py`.
5. Do not move any other text in this step.

Commit content: baseline note in the body, plus the three doc corrections.

### Step 1 — Model-only restructure of §4.7 and §4.18

1. Create `#### 4.7.1 Plan files, Markdown binding and review`,
   `#### 4.7.2 Verification parts, persisted-data phases and plan fields`,
   `#### 4.7.3 Implementation, assessment and integration`,
   `#### 4.7.4 Restart and cancelled dependencies`. Redistribute the existing
   §4.7 paragraphs under the matching child; leave no orphan paragraph before
   the first child or after the last.
2. Create `#### 4.18.1 Confirmation`,
   `#### 4.18.2 Matrix, snapshot and release evidence`,
   `#### 4.18.3 Manual results and exceptions`,
   `#### 4.18.4 Trace diagnostics and untraced`. Redistribute the existing
   §4.18 paragraphs the same way.
3. Move the §5 restart, cancellation and confirmation text into the matching
   subsections. Leave one-line pointers in §4.3 and §5 that state the
   conditions, not just "see above".
4. Merge D1 and D2 inside §4.7.2. Do not delete anything from a skill yet.
5. Add the canonical R7 procedure to §4.7.4 by copying it from
   `dsdd-implement`; the skill keeps its copy until Step 3c.
6. Check `--model 4.7` returns the whole of 4.7, `--model 4.7.4` returns only
   the restart/cancellation text, and the same for 4.18 and its children.

Commit content: model only. No skill or workflow edit.

### Step 2 — Add missing rules to the canonical sections

Model only. Add or confirm:

- §4.3: sprint order and advance rule, push reminders, freeze agreement,
  `priority`, task/agreement fields (R10, R18, R20), review `affected`/derived
  coverage (R21), and the R22 statement.
- §4.1: harness clarification (recorded vs. executing), suite env vars, setup
  confirmation (R11, R17), `--run-suites` as an optional explicit check, and a
  pointer to §4.7.3 for R16 rather than a second statement of it.
- §4.4: delta grammar (R19).
- §4.7.2: plan `evidence` and `regression`, the existing-data test, and the
  optional `goal`/`description` statements (R2).
- §4.7.3: integration approval (R14), resume vs. new verification (R16), and
  the R22 consequence for implementers.
- §4.7.4: the R22 consequence for planners.
- §5: replace the R14, R15 and R16 sentences/paragraphs with pointers to
  §4.7.3 and §4.18.4 that still name the conditions; do not delete the
  transition rules §5 keeps.
- §4.18.1: configuration SHA in the presented selection (R1).
- §4.18.2: `pending` replacement, prohibition on deleting recorded exceptions,
  preserving the previous file when the selection is unknown (R5), and
  `refs/dsdd/evidence/RELEASE` with its `issues.md` inspection command.
- §4.18.3: actor semantics and the five manual results (R8).
- §4.18.4: trace/untraced moved from §5 (R15).
- §4.13: confirm R12 is complete; replace the R22 sentence with a pointer to
  §4.3 rather than a second statement.

Commit content: model only. No skill or workflow edit.

### Step 3 — One skill per commit

For each skill below: remove the duplicated rule, keep the judgment/command/
confirmation/prohibition/trigger, update the "read model section" instruction,
and add the pointer in the **same commit**. Do not touch the model in these
commits.

**3a `dsdd-deliver`.** Read `§4.13`, `§4.17`, `§4.18`. Keep: preview and
`--confirm`; separate `--confirm-close`; show the configuration SHA; the two
explicit confirmations; never present accepted failures or omissions as passed;
retain each failing attempt; `--manual`; show the configured decision identity
instead of asking for an actor field; `pending` replacement; do not delete
recorded exceptions; preserve the old matrix file when the previous selection
is unknown; `trace_diagnostics`/`untraced`; review all findings before
publication. Remove the prose that restates R1/R5/R8/R12/R15.

**3b `dsdd-plan`.** Read `§4.7.1 §4.7.2 §4.7.4` through
`show.py --model 4.7.1 4.7.2 4.7.4`; do not omit 4.7.4 and do not read 4.7.3,
which belongs to the implementer. Keep: `plan` command; both sibling files;
`## Phase ID`; the `review_depends_on` judgment ("use `[]` only after assessing
independence"); the instruction to test persisted-data changes with existing
data; the replan-before-implement rule; route scope changes through proposal
review. Remove the field lists now in §4.7.2.

**3c `dsdd-implement`.** Read `§4.7.3`, `§4.7.4` and `roles.md`. Keep: `implement`
and `finding` commands; edit only the worktree; `integrate` and `--approve`
only after the user approves the exact source/destination pair; `assess_plan`
steps; `--new-verification`; the one-line hooks pointer to `docs/hooks.md` and
§4.19. Remove the final R22 sentence ("implemented tasks remain historical and
are not reopened") because §4.3 and §4.7.4 hold it; keep the restart trigger.
Replace the full cancelled-dependency procedure with a trigger: "If an
incorporated dependency is cancelled, read §4.7.4 and follow it; keep the
worktree, preserve the original commit, and do not continue on the cancelled
base." Do not drop the trigger.

**3d `dsdd-propose`.** Read `§4.3`, `§4.4`. Keep: `propose`, `--freeze`,
`propose review`, `show.py --propose`; what to agree with the user; freeze only
after the user agrees to the scope; identify every affected `TASK/REPO` and its
reason; one sentence that a review which changes the proposal restarts each
affected not-yet-implemented task, with a pointer to §4.7.4 for the
consequences. Remove the duplicated sprint, `addresses`, delta, field and
review prose, and the R22 sentence, keeping the restart trigger.

**3e `dsdd-setup`.** Read `§4.1`. Keep: `setup`; `--manifest`/`--confirm`;
`--preview-update`; `--update --expected --update-token --confirm`; propose
suites and require JUnit; review an existing `dsdd.yaml`; agree the base in an
empty repo; "do not ask the user to manage the harness value". Remove the
duplicated harness/confirmation prose now in §4.1.

**3f `dsdd-specs`.** No rule is moved. Verify that `§4.2` and `§4.17` still
cover the skill and that no pointer is needed. Commit only if a cross-reference
must be updated; otherwise record "no change" in the sweep.

**3g `dsdd-status`.** No model read and no moved rule. Verify the skill still
routes to `resume` and the owning skill. No change expected.

### Step 4 — Trim `docs/workflow.md` last

Keep or add (C6 verifies every `cli.py` option is present):
- command sequences and the full option set, including `--preview`, `--confirm`,
  `--confirm-close`, `--manual`, `--exceptions`, `--retry`, `--run-suites`
  (setup), `--next` (status), `--state-dir`, `--new-verification`, `--approve`,
  `--preview-update`, `--update-token`, `--expected`, `--phase`, `--affected`,
  `--reason`, `--objective`, `--delta`, `--file`, `--summary`, `--evidence`,
  `--blocking`, `--candidate`, `--propose`, `--result`, `--answer`, `--root`
  and `--json`;
- the manifest and points YAML examples (formats, not rules);
- the response-field table;
- exit codes, `resume`/`--answer`;
- short pointers to the model for each rule that moved.

Remove only prose that restates a rule now canonical in the model. Do not
remove a flag or a response field because its prose was deleted.

### Step 5 — Final sweep and measurement

Run all of C1-C8, record the results, and measure per stage. Write the
before/after table in the commit body (or in the final commit message). Do not
add a new file under `docs/`.

## 7. Verification checks

The executor reports each result, including failures. A check that cannot run
is reported as "not run" with the reason.

- **C1 Condition ledger.** For every rule R1-R22, list each sentence or
  condition of every removed copy and the line in the canonical text that
  covers it. Include a code cross-check for every factual claim (for example
  `changes_data`, optional `goal`, optional `description`). Any condition
  without a counterpart is restored. Attach the ledger to the commit body or a
  scratch file outside the repository; do not commit it as a new doc.
- **C2 Phrase-level duplicate search.** Search the files in §8 for the
  distinctive phrases of each rule, not only field names. At minimum:
  `a new preview is not confirmation`, `configuration_specs_sha`,
  `use [] only after`, `with existing data`, `do not delete recorded`,
  `advanced out of sprint order`, `recorded and executed`, `explicit actor`,
  `closure_confirmation_token`, `--confirm-close`, `editable_matrix`,
  `review_depends_on`, `changes_data`, `verification_parts`,
  `independent_review`, `plan_check`, `assess_plan`, `test_links`,
  `data_changes`, `trace_diagnostics`, `untraced`. Each normative phrase must
  appear in one place, or in a skill as an explicitly retained judgment.
- **C3 Section resolver.** Extract every `§N` from the model, `roles.md`,
  `workflow.md`, `README.md`, `AGENTS.md` and the skills, and every "model
  section(s) N" from the skills; assert that each number is in
  `show.py --model --list`. Extract every actual `--model` argument and assert
  it is a valid section. Reject ranges written with a dash.
- **C4 Parent/child containment.** For every new child (`4.7.x`, `4.18.x`),
  assert that `--model PARENT` contains the child heading and body and that
  `--model CHILD` does not contain its siblings. Assert the child heading uses
  one more `#` than the parent.
- **C5 Skill sufficiency.** For each of the seven skills, table every command,
  flag, user confirmation and prohibition it states today, and where it lives
  after the edit. An item passes only if it is in the skill or in a section the
  skill explicitly reads. Record every moved item and its destination.
- **C6 Command/flag coverage.** Enumerate the options in `src/dsdd/cli.py` and
  confirm each appears in `workflow.md` or a skill with its command. This
  catches flags lost while trimming workflow prose.
- **C7 Links and references.** Every relative link in a changed file resolves;
  no reference to a removed `docs/` page or a line number remains. `§N` in
  prose resolves per C3. Do not treat the pre-existing `§4.10` reference in
  `docs/history/data-stacks-results.md` as a defect of this plan.
- **C8 Tests and token measurement.** Run
  `uv run python -m unittest discover -s tests -v` (or, if the project
  environment is already installed, `PYTHONPATH=src .venv/bin/python -m unittest
  discover -s tests -v`; the suite needs PyYAML, which `uv run` installs from
  `pyproject.toml`). Allow more time than a short command timeout; the full
  suite is slow. Confirm the docs-only edit changed no behavior. Then
  measure per stage per §3. Report actual numbers. A near-zero
  or negative result is acceptable if explained: the model slices may grow even
  when the skills shrink. Do not claim a saving that the measurement does not
  show.

## 8. Files in scope

Edit:
- `reference/data-model.md`
- `docs/workflow.md`
- `skills/dsdd-{setup,specs,propose,plan,implement,deliver,status}/SKILL.md`

Read but rewrite only if a cross-reference needs it:
- `reference/roles.md` (it remains the exchange schema for R3/R4; the model
  points to it and does not duplicate it)
- `README.md` (it points at `show.py --model` and `docs/workflow.md`)
- `AGENTS.md` (it points at the model and the remaining-work plan)

Do not edit:
- `src/`, `scripts/`, `tests/`
- `docs/hooks.md` (deliberate dual home for R9; see §4.A)
- `docs/history/`
- the planning documents in `docs/` other than this plan

`AGENTS.md`, `docs/hooks.md`, this plan, the newer `src/` modules and many
tests are untracked; several tracked source files are modified. Step 0 records
that state. Establish the baseline in a worktree or branch that includes the
untracked sources the tests need, so C8 measures the real behavior. Commit
`AGENTS.md` and `docs/hooks.md` with the baseline only if the user agrees; the
plan itself is untracked and may be committed with Step 0 or kept out of the
code commits, as the user prefers.

## 9. Risks and mitigations

| Risk | Mitigation |
|---|---|
| A rule loses a condition while being merged | C1 ledger, including a code cross-check; do not use "strictest prose" as a tie-breaker |
| A skill no longer loads the section holding a rule it needs | C5 walk-through; each skill edit updates its read instruction in the same commit; parent/child check C4 |
| A child heading at the parent's level silently truncates `--model PARENT` | All new children use `####`; C4 asserts containment |
| A skill points at a section created by an earlier step but that step is reverted | Reverse-order rollback; C3 resolves every reference after each step; stable numbers alone do not prevent a dangling reference |
| Token savings do not materialize | C8 per-stage measurement; report a near-zero or negative delta honestly; do not count moved text as removed |
| A user-approval step is weakened | C5 explicitly lists delivery selection/closure, integration, setup manifest and freeze; each stays in the skill and is backed by the model |
| The plan imports a false doc rule | Step 0 fixes the known falsehoods against the code; C1 checks every factual claim against `src/dsdd/` |
| Concurrent edits or a dirty tree | Step 0 records the tree and chooses a branch/worktree/commit; do not revert unrelated work |
| `docs/hooks.md` remains a second home | Recorded as a deliberate exception; §4.19 links to it; no claim of a single home for R9 |

## 10. Rollback

Each step is its own commit, with one commit per skill in Step 3. Revert in
reverse order. Do not revert Step 1
while Steps 2-4 still cite the subsections it creates, and do not revert Step 0
while a later step depends on the corrected `workflow.md` sentences. No data,
state or code is touched, so rollback has no runtime side effects; the only
risk is a dangling section reference, which reverse-order rollback avoids.

## 11. Out of scope, follow-ups

Larger savings found in the audit are not in this plan: compact JSON output
(`cli.py`), deduplicating `matrix`/`case_summary` in `deliver` output, slimming
the `plan` object in `implement`/`assess_plan` requests, and splitting
`roles.md` per role. Together they account for most of the consumption; this
plan prepares the ground by making the model the single reference.

## 12. Audit questions resolved

1. **Are R1-R13 equivalent across copies?** No. R2 has contradictory
   `changes_data`/`goal`/`description` statements (fixed in Step 0); D1 and D4
   have conditions only in one copy; §4.3 lacks the sprint-order rule that R10
   states elsewhere; R1/R5/R8 have skill-only conditions. The inventory now
   includes R14-R22.
2. **Is there skill content the agent needs without opening the model?** Yes:
   the existing-data test, the cancellation trigger, the hooks pointer, the
   findings/deferred rule, "implemented tasks are never reopened", the
   sprint-order rule, and the delivery configuration SHA. Each is either kept
   in the skill or explicitly added to a section the skill reads.
3. **Do files outside §8 go stale?** No verbatim quotes will dangle; section
   numbers are stable. `docs/implementation-risk-checkpoint.md` and
   `docs/remaining-work-plan.md` restate rules and the work item; they are
   outside this plan and should be treated as historical/planning documents,
   not updated here. `docs/hooks.md` remains the environment doc by design.
4. **Is the step order safe?** The draft's was not. This revision makes Step 1
   model-only, per-skill commits in Step 3, workflow last, and reverse-order
   rollback.
5. **Are C1-C7 sufficient?** The draft's were not. C1-C8 add a section
   resolver, parent/child containment, command/flag coverage and per-stage
   measurement. C1 and C5 remain manual by nature and must be reported as
   tables, not as assertions.
