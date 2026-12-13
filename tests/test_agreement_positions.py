from types import SimpleNamespace
from unittest import mock
import unittest

from dsdd import tasks
from dsdd.catalog import Effect, Item


def proposal(line, revision="rev2"):
    case = Item("NAV-011", "Public screens", "NAV", "case", 4, "NAV-R05", {"Then": ("- **Then** x",)}, line=line)
    return SimpleNamespace(id="nature", revision=revision, changes={"NAV-011": Effect(None, case)},
                           points={}, contracts={})


DEFINITION = {"id": "T03", "repo": "web", "cases": ["NAV-011"]}


class AgreementPositionTests(unittest.TestCase):
    def test_moving_a_case_inside_its_delta_keeps_the_agreement(self):
        self.assertEqual(tasks._agreement(proposal(126), DEFINITION), tasks._agreement(proposal(131), DEFINITION))
        self.assertNotEqual(tasks._agreement(proposal(126), DEFINITION, positions=True),
                            tasks._agreement(proposal(131), DEFINITION, positions=True))

    def test_a_changed_case_still_changes_the_agreement(self):
        other = proposal(126)
        item = other.changes["NAV-011"].after
        other.changes["NAV-011"] = Effect(None, Item(**{**item.__dict__, "parts": {"Then": ("- **Then** y",)}}))
        self.assertNotEqual(tasks._agreement(other, DEFINITION), tasks._agreement(proposal(126), DEFINITION))

    def test_plans_sealed_with_positions_keep_matching_after_the_case_moves(self):
        sealed = {"agreement": tasks._agreement(proposal(126, "rev1"), DEFINITION, positions=True),
                  "revision": "rev1", "task_definition": DEFINITION}
        now = proposal(131)
        self.assertFalse(tasks.agreement_matches(None, now, DEFINITION, sealed))
        with mock.patch.object(tasks.proposals, "frozen", return_value=proposal(126, "rev1")):
            self.assertTrue(tasks.agreement_matches(object(), now, DEFINITION, sealed))
        changed = proposal(131)
        changed.changes["NAV-011"] = Effect(None, Item("NAV-011", "Public screens", "NAV", "case", 4, "NAV-R05",
                                                       {"Then": ("- **Then** y",)}, line=131))
        with mock.patch.object(tasks.proposals, "frozen", return_value=proposal(126, "rev1")):
            self.assertFalse(tasks.agreement_matches(object(), changed, DEFINITION, sealed))

    def test_current_seals_ignore_positions(self):
        sealed = {"agreement": tasks._agreement(proposal(126), DEFINITION), "revision": "rev2"}
        self.assertTrue(tasks.agreement_matches(None, proposal(131), DEFINITION, sealed))


if __name__ == "__main__":
    unittest.main()
