import unittest

from dsdd.catalog import Catalog, effects, materialize, parse
from dsdd.errors import Blocked


CATALOG = """# ALPHA — Alpha

## 4. Functional requirements

### ALPHA-R01 · Read a report
- **Statement:** A user reads a report.

#### ALPHA-001 · Report opens
- **Type:** Success
- **Given** a report exists
- **When** the user opens it
- **Then** it appears
- **Verification:** Web: Manual

### ALPHA-R02 · Save a report
- **Statement:** A user saves a report.
"""


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.catalog = Catalog({"ALPHA": parse(CATALOG, "ALPHA.md")})

    def test_requirement_move_keeps_ids_and_parent(self):
        delta = parse("""# Move
## ALPHA
### ALPHA-R01 · Read a report
- **Delta:** moved
- **Origin:** ALPHA
- **Destination:** BETA
""", "delta_ALPHA.md", is_delta=True)
        changed = effects(self.catalog, [delta])
        self.assertEqual(set(changed), {"ALPHA-R01", "ALPHA-001"})
        written = materialize(self.catalog, changed, "next")
        catalog = Catalog({name.rsplit("/", 1)[-1][:-3]: parse(content, name)
                           for name, content in written.items()})
        catalog.require_valid()
        self.assertEqual(catalog.items["ALPHA-001"].spec_module, "BETA")
        self.assertEqual(catalog.items["ALPHA-001"].parent, "ALPHA-R01")
        self.assertIn("ALPHA-R02", catalog.items)

    def test_requirement_removal_reserves_children(self):
        delta = parse("""# Remove
## ALPHA
### ALPHA-R01 · Read a report
- **Delta:** removed
""", "delta_ALPHA.md", is_delta=True)
        changed = effects(self.catalog, [delta])
        self.assertEqual(changed["ALPHA-001"].operation, "removed")
        written = materialize(self.catalog, changed, "next")
        catalog = Catalog({"ALPHA": parse(written["specs/ALPHA.md"], "ALPHA.md")})
        self.assertEqual(catalog.retired, {"ALPHA-R01", "ALPHA-001"})
        self.assertEqual(set(catalog.items), {"ALPHA-R02"})

    def test_duplicate_ids_are_reported(self):
        duplicate = Catalog({**self.catalog.documents, "BETA": parse(CATALOG, "BETA.md")})
        with self.assertRaisesRegex(Blocked, "ID is already reserved"):
            duplicate.require_valid()
