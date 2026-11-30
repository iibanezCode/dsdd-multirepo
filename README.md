# Delta SDD Multirepo

DSDD runs a local, specification-driven delivery workflow across Git repositories.
It uses local integration branches, pinned code and contracts, isolated test
worktrees, and one commit to publish a verified catalog and release.

Install with Python 3.11 or later and Git 2.38 or later:

```sh
python -m pip install .
dsdd --help
```

[Use the CLI and configure a product](docs/cli.md). See the
[Batura migration inventory](docs/batura-migration.md) for the historical
baseline and porting decisions.

Run the tests with:

```sh
PYTHONPATH=src python -m unittest discover -s tests -v
```
