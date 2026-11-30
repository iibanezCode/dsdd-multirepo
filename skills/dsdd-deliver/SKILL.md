---
name: dsdd-deliver
description: Preview a DSDD delivery, collect pinned test evidence and reported manual results, and publish its verified catalog and release record.
---

Resolve `DSDD` to the checkout containing this skill. Run the named
helpers with `uv run --script "$DSDD/scripts/HELPER.py" --root DOCS`. Read model sections
4.17 and 4.18 through `show.py --model`. Use `workflow.py deliver RELEASE
--propose REF --preview --json` to inspect the candidates, pending points, and
blockers. Use `show.py` for details of a selected case.

Execute the delivery against the agreed candidates. The helper runs separate
test suites in their repositories, matches shared contract evidence, and
publishes the catalog and delivery record together. Report unresolved manual
points and record the person's declared results with `--manual FILE`.
Retain the failing attempt and require an explicit decision for a known
regression exception. Use `workflow.py resume OPERATION` to continue a
blocked delivery with its evidence.
