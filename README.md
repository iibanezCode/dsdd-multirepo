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

See the [workflow helper formats](docs/workflow.md). The [remaining work plan](docs/history/remaining-work-plan.md) tracks pending implementation and verification.

Run the fixture tests with PyYAML installed:

```sh
PYTHONPATH=src python -m unittest discover -s tests -v
```

Run the tests with Python 3.14: PyYAML 6.0.3 ships libyaml (the C loader that
`storage.py` uses when available) for 3.14 but not for 3.15, and the scripts
declare `requires-python = ">=3.11,<3.15"` so `uv run --script` picks a
compatible interpreter. Without libyaml the loader falls back to pure Python
with the same behaviour, only slower.

```sh
PYTHONPATH=src uv run --no-project --python 3.14 --with PyYAML==6.0.3 \
    python -m unittest discover -s tests -v
```

## Development checkout

Work on DSDD from this standalone checkout. Products consume these skill
sources through their own agent skill directories and resolve the helper
scripts from this checkout. For a local checkout, create relative links from
the product's `.agents/skills/` and `.claude/skills/` to the required
directories under `skills/`. Product paths and runners remain in the product.
This development arrangement does not require publishing or installing a
versioned plugin.
