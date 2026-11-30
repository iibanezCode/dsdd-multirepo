from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dsdd.catalog import parse
from dsdd.show import main
from dsdd.specs import _review_scope
from dsdd.storage import digest


SPEC = """# CORE — Core

## 4. Functional requirements

### CORE-R01 · Main test
- **Statement:** A user reads a report.

#### CORE-001 · A report opens
- **Type:** Success
- **Given** a report exists
- **When** a user opens it
- **Then** shows the report
- **Verification:** Web: Manual

### CORE-R02 · Other behavior
- **Statement:** A user saves a report.
"""


class ShowTests(unittest.TestCase):
    def test_draft_item_is_selective(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "CORE.md"
            path.write_text(SPEC)
            output = StringIO()
            with redirect_stdout(output):
                self.assertEqual(main(["--file", str(path), "CORE-001"]), 0)
            self.assertIn("shows the report", output.getvalue())
            self.assertNotIn("Other behavior", output.getvalue())

    def test_changed_case_rechecks_its_requirement_not_other_items(self):
        before = parse(SPEC, "CORE.md")
        past = {"context": {}, "verified": [item.id for item in before.items],
                "items": {item.id: digest(item.render()) for item in before.items}}
        after = parse(SPEC.replace("shows the report", "shows the saved report"), "CORE.md")
        self.assertEqual(_review_scope(after, {}, past), ({"CORE-001", "CORE-R01"}, {"CORE-R02"}))
