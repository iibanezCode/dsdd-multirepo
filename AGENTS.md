# DSDD harness

DSDD is a product-agnostic, local multirepository harness. Work in this
repository for changes to its skills, scripts, reference model, and tests.
Use product repositories only when the task explicitly concerns them or a
generic behavior requires a fixture; do not assume any particular product is
in scope. Keep product-specific instructions and configuration in the product.

Consult `docs/history/remaining-work-plan.md` for pending harness work and
`reference/data-model.md` for the current data contract. Preserve existing
uncommitted changes and use isolated fixtures for tests.
