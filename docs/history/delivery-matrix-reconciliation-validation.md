# Delivery Matrix Reconciliation — Validation Report

**Scope:** `src/dsdd/delivery_matrix.py`, `src/dsdd/deliver.py`  
**Date:** 2026-12-03  
**Working tree:** `/Users/igoribanez/Documents/Personal/DSDD`  
**Environment:** `.venv` Python 3.15.2, macOS, `PYTHONDONTWRITEBYTECODE=1`  
**Verdict:** Safe to continue with this slice, subject to the limits below.  
**Not established:** completion of the entire DSDD plan.

---

## 1. Executive summary

The selection/candidate reconciliation changes work for the scenarios requested:

- A material selection change or a relevant candidate change creates a new matrix generation and preserves the previous file.
- Manual results remain applicable only while their original input signature still matches.
- Pending edits in the previous generation are recorded against that generation's pinned points, candidates and contracts before switching.
- Missing or ambiguous previous context blocks the operation and preserves both files and local state.
- Interruptions before/after recording edits and before/after switching the active generation recover idempotently from the journal, without duplicate decisions or file loss.
- Detected concurrent edits to active or retired matrices block without overwriting user work.
- Independent state directories cannot silently claim the same delivery; the original state can continue.
- Selection confirmation and final closure confirmation remain separate, and a candidate change invalidates both appropriately.

No production code change was required. One stale test assertion was corrected; the behavior it exercised was already correct.

---

## 2. Test runs

### Full suite

```bash
cd /Users/igoribanez/Documents/Personal/DSDD
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest discover -s tests -v
```

Result:

```text
Ran 157 tests in 736.520s
OK
```

### Focused reconciliation suite

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest tests.test_delivery_matrix_reconciliation -v
```

Result:

```text
Ran 15 tests in 3.593s
OK
```

### Existing matrix tests

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest \
  tests.test_delivery_matrix \
  tests.test_delivery_matrix_reconciliation \
  tests.test_delivery_confirmation -v
```

All matrix, reconciliation and confirmation tests passed. The new module was re-run after its final edit and passed.

---

## 3. Verified behavior

### 3.1 New generation without overwriting the previous file

Covered by:

- `test_material_shape_change_creates_generation_and_preserves_previous`
- `test_relevant_candidate_change_keeps_only_applicable_manual_results`
- `test_unrelated_candidate_change_keeps_the_active_generation`
- `test_candidate_change_generates_matrix_and_invalidates_confirmations` (workflow)

Verified:

- A change to point shape creates a new `matrix-<uuid>.yaml` generation.
- A relevant candidate change creates a new generation.
- An unrelated candidate change does **not** create a new generation.
- The previous file remains byte-for-byte unchanged.
- The previous bytes are archived under the local state's matrix history.
- Local state switches `active_matrix` atomically to the new generation.
- `retired_matrices` records the old path, digest and archive location.

### 3.2 Manual results only apply under their original signature

Verified with two manual points, one depending on `server` and one on `client`:

- After the server candidate changes, the server manual result becomes `pending`.
- The client manual result remains `passed` because its signature still matches.
- `_matrix` uses the recorded signature and does not apply stale decisions.

End-to-end workflow evidence shows the same result with a real delivery:

```text
("API", "api"): passed
("Device", "device"): passed   # client manual result, unchanged signature
("Device", "ops"): pending     # server manual result, old candidate signature
```

### 3.3 Pending edits recorded against the previous pinned context

Covered by:

- `test_unrecorded_edit_is_recorded_against_pinned_inputs_before_generation`
- `test_unrecorded_exception_is_recorded_against_pinned_selection`
- `test_candidate_change_generates_matrix_and_invalidates_confirmations` (workflow)

Verified:

- A manual result edited in the old matrix is recorded before the generation switch.
- The recorded signature is computed from the previous point definition, previous candidate SHAs and previous contract value.
- The recorded signature differs from the signature produced by the new selection.
- Manual exceptions are recorded the same way.
- The new matrix starts with empty manual fields.
- Stale results remain in local history but are not applied to the new generation.

### 3.4 Missing or ambiguous context blocks and preserves

Covered by:

- `test_missing_context_blocks_without_switching_or_rewriting`
- `test_ambiguous_context_blocks_without_generation`
- `test_deleting_a_recorded_result_blocks_generation_change`

Verified:

- Removing `matrix_context` blocks when pending edits exist.
- An invalid `matrix_context` blocks with a prior-input diagnostic.
- No new generation is created.
- The edited matrix is not rewritten.
- The state file is not modified.
- No manual evidence is recorded.
- Deleting a previously recorded result blocks instead of silently dropping it.

### 3.5 Interruption and journal recovery

Covered by:

- `test_interruption_before_recording_edits_preserves_both_inputs`
- `test_interruption_after_recording_edits_before_switch_is_idempotent`
- `test_interruption_after_switch_is_idempotent`
- `test_interrupted_journal_is_recovered_before_generation_change`
- `test_edit_during_reconciliation_blocks_and_preserves_journal`

Verified:

| Interruption point | Result |
|---|---|
| Before journal write / before recording | Old matrix and state preserved; retry records exactly once |
| After journal write, before manual write | Journal remains; recovery applies the prepared `after` state |
| After manual write, before state write | Journal remains; recovery completes the transition |
| After recording edits, before generation switch | Decision remains recorded once; retry creates the new generation idempotently |
| After generation switch | Retry returns the active generation with no duplicate file/decision |
| External edit during reconciliation | Operation blocks; edited file and journal are preserved; recovery reports ambiguity instead of guessing |

Recovery is idempotent: repeated retries do not duplicate manual decisions, and the old matrix file remains intact.

### 3.6 Concurrent edits from separate processes

Covered by workflow and unit tests:

- `test_external_matrix_edit_during_automatic_results_blocks_without_loss`
- `test_external_matrix_edit_near_publication_blocks_without_loss`
- `test_retired_matrix_edit_in_another_process_blocks_and_preserves`
- Retired-file edit near publication inside `test_candidate_change_generates_matrix_and_invalidates_confirmations`

Verified:

- An external process editing the active matrix during automatic suite execution is detected; delivery blocks and the edited file is preserved.
- An external process editing the active matrix near publication is detected; no `release.yaml` is published and the edit remains.
- An external process editing a retired matrix is detected by `verify_retired`; both the retired and active files are preserved.
- Editing the retired matrix during the close/publication path blocks before publication and preserves both files.

### 3.7 Independent state directories

Covered by the existing process test plus:

- `test_original_state_can_continue_after_another_state_is_rejected`

Verified:

- A second state directory cannot claim a delivery already owned by another state.
- The original state can still open the matrix, read its manual edit, and continue after the second state is rejected.
- The owner marker continues to reference the original state.

### 3.8 Selection vs. closure confirmation

Covered by:

- `test_candidate_change_generates_matrix_and_invalidates_confirmations`
- existing workflow confirmation coverage in `test_empty_product_to_delivery_with_external_manual_verification`
- `tests/test_delivery_confirmation.py`

Verified:

- `--confirm` and `--confirm-close` are separate actions; combining them is rejected.
- A candidate change invalidates the previous selection token.
- A candidate change invalidates the previous closure token.
- The old confirmed selection remains stored but cannot authorize the new selection.
- Changing only matrix results invalidates the closure token without invalidating the selection token.
- A delivery does not publish with a stale selection or closure confirmation.

---

## 4. Failure found during validation

### Stale test assertion

Test:

```text
tests.test_delivery_matrix.EditableMatrixTests.test_selection_change_blocks_without_destroying_manual_input
```

Before correction, the test expected the diagnostic to contain `changed`. The implementation now reports:

```text
Editable matrix has unrecorded decisions; preserve and incorporate <path> before changing selection
```

Reproduction command:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest \
  tests.test_delivery_matrix.EditableMatrixTests.test_selection_change_blocks_without_destroying_manual_input -v
```

Observed before correction:

```text
AssertionError: "changed" does not match "Editable matrix has unrecorded decisions; ..."
```

Assessment: test-only failure. The behavior under test was already correct: it blocked and preserved the edited matrix. The assertion was updated to `unrecorded decisions`. The test now passes.

---

## 5. Remaining limits / assumptions

These are not covered by the implementation or by the tests above:

1. **Non-cooperating editor after the final check**
   - A process can still write to the active or retired matrix after the final `verify_unchanged` / `verify_retired` calls and before or during `git.publish`.
   - The edited file is preserved, but the delivery may publish using the previously computed evidence.
   - This race window is reduced but not eliminated.

2. **Interrupted owner marker**
   - A truncated `dsdd-matrix-owners/<hash>.json` blocks even the original state directory.
   - This prevents silent takeover, but recovery requires manual inspection/removal.
   - There is no automatic ownership recovery.

3. **Trusted local state**
   - Direct deletion or editing of local state, owner markers, matrix history or the shared Git directory is outside the guarantee.
   - Separate hosts, separate clones, or different `/tmp`/lock authorities are also outside it.

4. **Cooperative delivery operations**
   - Delivery operations for the same release are serialized by local locks.
   - Direct concurrent calls to `open_matrix` outside the delivery lock are not a supported public workflow.

5. **Scope**
   - This report validates matrix reconciliation, generation switching, journal recovery, concurrent-edit detection and confirmation separation.
   - It does **not** claim completion of the entire DSDD plan.

---

## 6. Changes made during validation

- Added `tests/test_delivery_matrix_reconciliation.py` with 15 focused tests.
- Added two workflow scenarios to `tests/test_workflow.py`.
- Updated one stale assertion in `tests/test_delivery_matrix.py`.
- Appended the verification result and remaining limits to `docs/implementation-risk-checkpoint.md`.

No production code was modified and no commits were made.
