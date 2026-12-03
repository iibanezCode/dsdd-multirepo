"""Exercise reviewed Markdown with isolated Git repositories and role exchange."""
from pathlib import Path
from unittest import TestCase

from dsdd import git
from dsdd.storage import yaml_data
import test_workflow as workflow_fixture


class PlanMarkdownWorkflowTests(TestCase):
    def test_selective_review_and_committed_markdown(self):
        fixture = workflow_fixture.WorkflowTests('runTest')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.cli('setup', '--manifest', fixture.manifest, '--confirm')
        agreement = fixture.input('agreement.yaml', {
            'title': 'Task', 'objective': 'Add status', 'new_spec_modules': {'CORE': 'Core'},
            'tasks': [{'id': 'T01', 'title': 'Implement', 'repo': 'server', 'cases': ['CORE-001']}],
            'points': [{'case': 'CORE-001', 'id': 'api', 'mode': 'automated', 'platform': 'API',
                        'steps': 'Request status', 'expected': 'Returns ready', 'participants': ['server'],
                        'tests': [{'repo': 'server', 'suite': 'default', 'classname': 'Service',
                                   'name': 'test_CORE_001'}]}]})
        delta = fixture.input('delta_CORE.md', workflow_fixture.SPEC.replace('## 4. Functional requirements', '## CORE').replace('API: Automated · Device: Manual', 'API: Automated'))
        fixture.cli('propose', 'sample', '--file', agreement, '--delta', delta)
        fixture.cli('propose', 'sample', '--freeze')
        source = fixture.input('plan.yaml', {
            'phases': [{'id': 'one', 'goal': 'First', 'paths': ['a.py'], 'review_depends_on': []},
                       {'id': 'two', 'goal': 'Second', 'paths': ['b.py'], 'review_depends_on': []}],
            'verification_parts': [{'case': 'CORE-001', 'description': 'Partial', 'mode': 'automated', 'tests': [{'repo': 'server', 'suite': 'default', 'classname': 'Service', 'name': 'test_CORE_001'}]}]})
        markdown = source.with_suffix('.md')
        markdown.write_text('# Plan\nAudit and regression.\n## Phase one\nFirst change.\n'
                            '## Phase two\nSecond change.\n')
        calls = []
        original = fixture.handler
        def handler(role, inputs, cwd):
            if role == 'plan-verifier':
                calls.append(inputs['verify_phases'])
            return original(role, inputs, cwd)
        fixture.handler = handler
        first = fixture.cli('plan', 'sample', 'T01', 'server', '--file', source, '--close')
        self.assertEqual(calls, [['one', 'two']])
        cwd = Path(first['worktree'])
        self.assertIsNotNone(git.blob(cwd, first['commit'], 'docs/plans/sample/T01/plan.md'))
        markdown.write_text(markdown.read_text().replace('First change.', 'First change revised.'))
        second = fixture.cli('plan', 'sample', 'T01', 'server', '--file', source, '--close')
        self.assertEqual(calls[-1], ['one'])
        record = yaml_data(git.blob(cwd, second['commit'], 'docs/plans/sample/T01/plan.yaml'), 'plan')
        self.assertEqual(set(record['phase_reviews']), {'one', 'two'})
        markdown.write_text(markdown.read_text().replace('Audit and regression.', 'Shared context changed.'))
        fixture.cli('plan', 'sample', 'T01', 'server', '--file', source, '--close')
        self.assertEqual(calls[-1], ['one', 'two'])
