---
name: dsdd-setup
description: Incorporate an existing or empty multirepo product into DSDD and confirm its integration branches, decision identity, and test suites.
---

Resolve `DSDD` to the checkout containing this skill. Run the named
helpers with `uv run --script "$DSDD/scripts/HELPER.py" --root DOCS`. Run `uv run --script
"$DSDD/scripts/workflow.py" --root DOCS --json setup` to inspect the product
and local Git configuration. Read model section 4.1 with `show.py --model`.

Prepare the manifest with the confirmed repo roots, actor, and local
integration branches. Confirm these selections with the user before invoking
`setup --manifest FILE --confirm`. Propose suites under each platform repo in
the manifest from its instructions, scripts, CI and dependencies; explain the
source of each proposal and identify missing runners. Require JUnit reports.
An existing `dsdd.yaml` requires review. In an empty repo, agree the base and
leave build and test scaffolding to the first proposal.

For a later manifest update, obtain `--preview-update` for the draft and show
its before and after against the current specs commit. After explicit
confirmation, use `--update --expected SHA --update-token TOKEN --confirm` with
the confirmed draft. Repo additions, checkout relocation, integration branch and
decision identity changes are supported; suite edits use ordinary commits.

Setup and explicit updates stamp the informational `harness` mapping with the
executed version and whether the harness checkout has local changes. Do not ask
the user to manage this value. A manifest without it remains readable, and a
recorded/executed difference is shown by `status` as information only; it never
blocks setup, implementation, or delivery.
