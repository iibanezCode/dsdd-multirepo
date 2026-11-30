# Delta SDD Multirepo

DSDD is a local harness for specification-driven delivery across Git repositories.
This checkout contains the migration inventory and the first implementation
component, a JUnit reader for the suite runner. The workflow CLI is planned.

Run the component tests with Python 3.11 or later:

```sh
PYTHONPATH=src python -m unittest discover -s tests -v
```

See the [migration inventory](docs/batura-migration.md) for the upstream
baseline, porting decisions, and the behavior to verify for each component.
