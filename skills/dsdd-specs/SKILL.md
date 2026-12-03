---
name: dsdd-specs
description: Inventory or close a DSDD spec-module from current product behavior, confirm its stable cases and case verifications, and reverify affected items.
---

Resolve `DSDD` to the checkout containing this skill. Run the named
helpers with `uv run --script "$DSDD/scripts/HELPER.py" --root DOCS`. Inspect the product
with `workflow.py --root DOCS --json specs` and read sections 4.2 and 4.17
through `show.py --model`. Start from the spec-module index with `show.py PREFIX`,
then read only the case or requirement IDs being drafted. Use pinned code
citations for each requirement and agreed JUnit links for automated points.

Use `workflow.py specs PREFIX` to draft, or pass an existing draft with
`--file FILE`. Supply point and map references with `--points` and `--map`
where needed. Close with `--close` after the spec-module scope and verifications are
agreed. Follow the [independent review exchange](../../reference/roles.md).
When a review identifies issues, fix the affected items and use the next
request's `verify_ids` to constrain the review.
