from unittest import TestCase

from dsdd.errors import Blocked, Invalid
from dsdd.plan_document import fingerprints, verify


class PlanDocumentTests(TestCase):
    def setUp(self):
        self.plan = {'phases': [{'id': 'one', 'goal': 'A', 'paths': ['a.py'], 'review_depends_on': []},
                                {'id': 'two', 'goal': 'B', 'paths': ['b.py'], 'review_depends_on': []}],
                     'verification_parts': [], 'agreement': 'scope'}
        self.markdown = '# Plan\n\nAudit and regression.\n\n## Phase one\nChange A.\n\n## Phase two\nChange B.\n'

    def test_selective_fingerprints_and_shared_context(self):
        full, first = fingerprints(self.plan, self.markdown)
        changed, second = fingerprints(self.plan, self.markdown.replace('Change A.', 'Change A again.'))
        self.assertNotEqual(full, changed)
        self.assertNotEqual(first['one'], second['one'])
        self.assertEqual(first['two'], second['two'])
        _, third = fingerprints(self.plan, self.markdown.replace('Audit and regression.', 'New context.'))
        self.assertNotEqual(first['one'], third['one'])
        self.assertNotEqual(first['two'], third['two'])
        self.plan['verification_parts'] = [{'case': 'CORE-001'}]
        _, fourth = fingerprints(self.plan, self.markdown)
        self.assertNotEqual(first['two'], fourth['two'])

    def test_unknown_and_declared_dependencies_propagate(self):
        self.plan['phases'][1].pop('review_depends_on')
        _, before = fingerprints(self.plan, self.markdown)
        _, after = fingerprints(self.plan, self.markdown.replace('Change A.', 'Changed.'))
        self.assertNotEqual(before['two'], after['two'])
        self.plan['phases'][1]['review_depends_on'] = ['one']
        _, before = fingerprints(self.plan, self.markdown)
        _, after = fingerprints(self.plan, self.markdown.replace('Change A.', 'Changed.'))
        self.assertNotEqual(before['two'], after['two'])
        self.plan['phases'][1]['review_depends_on'] = ['missing']
        with self.assertRaisesRegex(Invalid, 'review_depends_on'):
            fingerprints(self.plan, self.markdown)

    def test_review_binding_and_legacy(self):
        full, phases = fingerprints(self.plan, self.markdown)
        with self.assertRaisesRegex(Blocked, 'historical plan'):
            verify(self.plan, None)
        self.plan.update(markdown_sha256=full, phase_reviews={key: {'fingerprint': value, 'review': {'conclusion': 'ok'}}
                                                             for key, value in phases.items()})
        verify(self.plan, self.markdown.encode())
        with self.assertRaisesRegex(Blocked, 'reverify'):
            verify(self.plan, self.markdown.replace('Change A.', 'Edited.').encode())
        self.plan['phase_reviews'].pop('one')
        with self.assertRaisesRegex(Blocked, 'reverify'):
            verify(self.plan, self.markdown.encode())

    def test_headings_and_fenced_code(self):
        content = self.markdown.replace('Change A.', 'Change A.\n```\n## Phase fake\n```')
        self.assertEqual(set(fingerprints(self.plan, content)[1]), {'one', 'two'})
        with self.assertRaisesRegex(Invalid, 'match'):
            fingerprints(self.plan, content.replace('## Phase two', '## Phase missing'))
        with self.assertRaisesRegex(Invalid, 'Duplicate'):
            fingerprints(self.plan, self.markdown + '\n## Phase one\nDuplicate.\n')
        with self.assertRaisesRegex(Invalid, 'Unclosed'):
            fingerprints(self.plan, self.markdown + '\n```\n')
