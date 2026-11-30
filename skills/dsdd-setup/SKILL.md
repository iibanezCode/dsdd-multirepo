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
`setup --manifest FILE --confirm`. Request explicit approval before replacing
an independent Claude instruction file. For a committed legacy manifest,
show the proposed field changes and add `--migrate-manifest` after approval. Give each existing test suite a repo
`dsdd.yaml` and require its JUnit reports. In an empty repo, agree the base and
leave build and test scaffolding to the first proposal.
