from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from dsdd.errors import Invalid
from dsdd.proposals import sprint_groups, review_impact
from dsdd.queries import sprint_progress
from dsdd.points import Point


class SprintTests(TestCase):
    def setUp(self):
        self.tasks = {(task, repo): {'id': task, 'repo': repo, 'cases': []}
                      for task, repo in [('T01', 'server'), ('T01', 'web'), ('T02', 'server')]}
        self.groups = [{'id': 'S1', 'tasks': [{'task': 'T01', 'repo': 'server'},
                                               {'task': 'T01', 'repo': 'web'}]},
                       {'id': 'S2', 'tasks': [{'task': 'T02', 'repo': 'server'}]}]

    def test_explicit_and_implicit_groups_validate_pairs(self):
        self.assertEqual(len(sprint_groups({}, self.tasks)[0]['tasks']), 3)
        self.assertEqual(sprint_groups({'sprints': self.groups}, self.tasks)[0]['tasks'],
                         [('T01', 'server'), ('T01', 'web')])
        with self.assertRaisesRegex(Invalid, 'every task'):
            sprint_groups({'sprints': self.groups[:1]}, self.tasks)
        with self.assertRaisesRegex(Invalid, 'duplicated'):
            sprint_groups({'sprints': self.groups + [self.groups[0] | {'id': 'S3'}]}, self.tasks)
        with self.assertRaisesRegex(Invalid, 'unknown task'):
            sprint_groups({'sprints': [{'id': 'S', 'tasks': [{'task': 'T09', 'repo': 'server'}]}]}, self.tasks)

    def test_later_sprint_can_be_integrated_before_earlier_one(self):
        proposal = SimpleNamespace(tasks=self.tasks, data={'sprints': self.groups})
        product = SimpleNamespace(resolve_repo=lambda repo: SimpleNamespace(name=repo))
        states = {('T01', 'server'): ('integrated', 'head'), ('T01', 'web'): ('planning', 'task'),
                  ('T02', 'server'): ('integrated', 'head')}
        with patch('dsdd.queries.tasks.task_status', side_effect=lambda p, q, t, r: states[t, r.name]):
            first, second = sprint_progress(product, proposal)
            self.assertFalse(first['ready_to_test'])
            self.assertTrue(second['ready_to_test'])
            self.assertTrue(first['commits']['server']['includes_later_sprint'])
            states['T01', 'web'] = ('cancelled', None)
            self.assertFalse(sprint_progress(product, proposal)[0]['ready_to_test'])

    def test_group_change_is_reviewed_but_does_not_restart_tasks(self):
        original = SimpleNamespace(tasks=self.tasks, deltas={}, points={}, contracts={}, data={})
        impact = review_impact(original, {'tasks': list(self.tasks.values()), 'points': [],
                                         'sprints': self.groups}, {}, self.tasks,
                               reason='organize', actor='Owner')
        self.assertTrue(impact['proposal_changed'])
        self.assertEqual(impact['affected'], [])

    def test_removed_verification_marks_its_task_affected(self):
        point = Point('CORE-001', 'check', 'manual', 'API', 'Check', 'Ready', ('server',), ())
        task = {'id': 'T01', 'repo': 'server', 'cases': ['CORE-001']}
        entries = {('T01', 'server'): task}
        original = SimpleNamespace(tasks=entries, deltas={}, points={point.key: point}, contracts={}, data={})
        impact = review_impact(original, {'tasks': [task], 'points': []}, {}, entries,
                               reason='remove', actor='Owner')
        self.assertEqual([(x['task'], x['repo']) for x in impact['affected']], [('T01', 'server')])
        self.assertIn('verification changed', impact['affected'][0]['reason'])

    def test_progress_uses_real_git_integration_approval(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from dsdd import git
        from dsdd.storage import digest, yaml_bytes
        from dsdd.workspace import Repo

        with TemporaryDirectory() as temp:
            repo_path = Path(temp)
            git.run(repo_path, 'init', '-b', 'main')
            git.run(repo_path, 'config', 'user.name', 'Fixture')
            git.run(repo_path, 'config', 'user.email', 'fixture@example.test')
            git.run(repo_path, 'commit', '--allow-empty', '-m', 'base')
            base = git.resolve(repo_path, 'HEAD')
            entries = {(task, 'server'): {'id': task, 'repo': 'server', 'cases': []}
                       for task in ('T01', 'T02')}
            groups = [{'id': 'S1', 'tasks': [{'task': 'T01', 'repo': 'server'}]},
                      {'id': 'S2', 'tasks': [{'task': 'T02', 'repo': 'server'}]}]
            proposal = SimpleNamespace(id='sample', tasks=entries, data={'sprints': groups})
            repository = Repo('server', repo_path, 'refs/heads/main', 'python', ('API',))
            product = SimpleNamespace(resolve_repo=lambda name: repository)
            plan = repo_path / 'docs/plans/sample/T02/plan.yaml'
            plan.parent.mkdir(parents=True)
            plan.write_bytes(yaml_bytes({'state': 'implemented'}))
            source = git.commit(repo_path, ['docs/plans/sample/T02/plan.yaml'], 'implement later sprint')
            git.run(repo_path, 'update-ref', 'refs/heads/dsdd/sample/T02', source)
            token = digest(['sample', 'T02', 'server', 'refs/heads/main', source, base, 'Owner'])
            approval = {'branch': 'refs/heads/main', 'source': source, 'destination': base,
                        'actor': 'Owner', 'approval': token, 'candidate': source}
            tree = git.text(git.run(repo_path, 'rev-parse', f'{source}^{{tree}}'))
            marker = git.text(git.run(repo_path, 'commit-tree', tree, '-p', source,
                                      '-m', json.dumps(approval)))
            git.run(repo_path, 'update-ref', f'refs/dsdd/integrations/sample/T02/server/{token}', marker)
            first, second = sprint_progress(product, proposal)
            self.assertFalse(first['ready_to_test'])
            self.assertTrue(second['ready_to_test'])
            self.assertEqual(second['commits']['server']['sha'], source)
            self.assertEqual(first['tasks'][0]['state'], 'pending')
            git.run(repo_path, 'update-ref', '-d', f'refs/dsdd/integrations/sample/T02/server/{token}')
            self.assertFalse(sprint_progress(product, proposal)[1]['ready_to_test'])
