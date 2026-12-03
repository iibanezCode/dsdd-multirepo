from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from dsdd.deliver import _candidate_plans, _finding_blockers
from dsdd.errors import Blocked


class DeliveryFindingsTests(TestCase):
    def test_nonblocking_finding_allows_preparation_but_blocks_closure(self):
        proposal = SimpleNamespace(id='p', data={'decisions': []}, tasks={})
        finding = {'id': 'F1', 'blocks': False, 'affected': []}
        with patch('dsdd.proposals.findings', return_value={'F1': finding}):
            self.assertEqual(_candidate_plans(None, [proposal], {}), [])
            self.assertEqual(_finding_blockers(None, [proposal]), ['p: review findings F1'])
        proposal.data['decisions'] = [{'finding': 'F1', 'decision': 'deferred'}]
        with patch('dsdd.proposals.findings', return_value={'F1': finding}):
            self.assertFalse(_finding_blockers(None, [proposal]))
        proposal.data['decisions'][0]['decision'] = 'resolved'
        with patch('dsdd.proposals.findings', return_value={'F1': finding}):
            self.assertFalse(_finding_blockers(None, [proposal]))

    def test_blocking_finding_stops_affected_candidate(self):
        proposal = SimpleNamespace(id='p', data={'decisions': []}, tasks={('T01', 'server'): {}})
        finding = {'id': 'F1', 'blocks': True, 'affected': [['T01', 'server']]}
        with patch('dsdd.proposals.findings', return_value={'F1': finding}):
            with self.assertRaisesRegex(Blocked, 'blocking findings F1'):
                _candidate_plans(None, [proposal], {})

    def test_deferred_blocking_finding_remains_a_task_blocker(self):
        from dsdd.tasks import blockers
        proposal = SimpleNamespace(data={'decisions': [{'finding': 'F1', 'decision': 'deferred'}]})
        definition = {'id': 'T01'}
        finding = {'id': 'F1', 'blocks': True, 'affected': [['T01', 'server']], 'summary': 'unsafe'}
        with patch('dsdd.proposals.findings', return_value={'F1': finding}):
            self.assertEqual(blockers(None, proposal, definition, SimpleNamespace(name='server')), ['F1: unsafe'])

    def test_findings_are_read_from_real_git_and_rechecked(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from dsdd import git
        from dsdd.storage import yaml_bytes
        from dsdd.workspace import Repo
        with TemporaryDirectory() as temp:
            path = Path(temp)
            git.run(path, 'init', '-b', 'main')
            git.run(path, 'config', 'user.name', 'Fixture')
            git.run(path, 'config', 'user.email', 'fixture@example.test')
            git.run(path, 'commit', '--allow-empty', '-m', 'base')
            repo = Repo('server', path, 'refs/heads/main', 'python', ('API',))
            product = SimpleNamespace(resolve_repo=lambda name: repo)
            proposal = SimpleNamespace(id='p', data={'decisions': []}, tasks={('T01', 'server'): {}})
            target = path / 'docs/plans/p/T01/findings.yaml'
            target.parent.mkdir(parents=True)
            target.write_bytes(yaml_bytes({'findings': [{'id': 'F1', 'blocks': False,
                                                         'affected': [['T01', 'server']]}]}))
            git.commit(path, ['docs/plans/p/T01/findings.yaml'], 'record finding')
            self.assertEqual(_finding_blockers(product, [proposal]), ['p: review findings F1'])
            proposal.data['decisions'] = [{'finding': 'F1', 'decision': 'resolved'}]
            self.assertEqual(_finding_blockers(product, [proposal]), [])

    def test_deferred_blocking_finding_remains_blocking_for_closure(self):
        proposal = SimpleNamespace(id='p', data={'decisions': [{'finding': 'F1', 'decision': 'deferred'}]},
                                   tasks={('T01', 'server'): {}})
        finding = {'id': 'F1', 'blocks': True, 'affected': [['T01', 'server']]}
        with patch('dsdd.proposals.findings', return_value={'F1': finding}):
            self.assertEqual(_finding_blockers(None, [proposal]), ['p: review findings F1'])
            with self.assertRaises(Blocked):
                _candidate_plans(None, [proposal], {})

    def test_deferred_finding_on_cancelled_work_is_reviewed_but_unresolved(self):
        proposal = SimpleNamespace(id='p', data={'decisions': [{'finding': 'F1', 'decision': 'deferred'}]},
                                   tasks={('T01', 'server'): {'state': 'cancelled'}})
        finding = {'id': 'F1', 'blocks': True, 'affected': [['T01', 'server']]}
        with patch('dsdd.proposals.findings', return_value={'F1': finding}):
            self.assertEqual(_finding_blockers(None, [proposal]), [])
            self.assertEqual(_candidate_plans(None, [proposal], {}), [])
