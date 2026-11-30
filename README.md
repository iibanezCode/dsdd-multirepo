# Delta SDD Multirepo

DSDD provides shared agent skills for specification-driven delivery across
local Git repositories. The skills coordinate decisions and read relevant
specs. Python helpers handle Git, validation, suites, and release evidence.

Start a Codex or Claude Code session at the product workspace. Invoke
`dsdd-setup` to incorporate it, `dsdd-status` to inspect work, or the skill
for the stage you want to run. The same [skill sources](skills/) work with
both agents through their project skill directories.

The helpers use Git, Python 3.11 or later, and uv. Read the model index or
select only the parts you need:

```sh
uv run --script scripts/show.py --model --list
uv run --script scripts/show.py --model 4.2 4.4
uv run --script scripts/show.py --root /path/to/docs --propose REF --task T01
uv run --script scripts/show.py --root /path/to/docs CORE-001 CORE-R01
```

See the [workflow helper formats](docs/workflow.md) and the
[Batura migration inventory](docs/batura-migration.md).

Run the fixture tests with PyYAML installed:

```sh
PYTHONPATH=src python -m unittest discover -s tests -v
```
