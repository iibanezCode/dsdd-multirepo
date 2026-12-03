from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from dsdd import git
from dsdd.errors import Blocked
from dsdd.storage import Store
from dsdd.tasks import _review_entry, _restart_task, _restart_record, _restart_ref, _snapshot_ref
from dsdd.workspace import Repo


class RestartRepairTests(TestCase):
    def test_intermediate_review_is_not_lost_after_unrelated_review(self):
        affected = {'task': 'T01', 'repo': 'server', 'reason': 'changed case'}
        base = SimpleNamespace(id='p', revision='base', data={})
        first = SimpleNamespace(id='p', revision='first', data={'previous': 'base', 'review': {
            'proposal_changed': True, 'affected': [affected]}})
        last = SimpleNamespace(id='p', revision='last', data={'previous': 'first', 'review': {
            'proposal_changed': False, 'affected': []}})
        history = {'first': first, 'base': base}
        with patch('dsdd.proposals.frozen', side_effect=lambda p, r, at: history[at]):
            self.assertEqual(_review_entry(None, last, 'T01', 'server', since='base'), affected)
            self.assertIsNone(_review_entry(None, last, 'T01', 'server', since='first'))
            with self.assertRaisesRegex(Blocked, 'not in the proposal review history'):
                _review_entry(None, last, 'T01', 'server', since='unknown')

    def test_prepared_restart_at_candidate_finishes_activation_without_replaying(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo_path = root / 'repo'
            repo_path.mkdir()
            git.run(repo_path, 'init', '-b', 'main')
            git.run(repo_path, 'config', 'user.name', 'Fixture')
            git.run(repo_path, 'config', 'user.email', 'fixture@example.test')
            git.run(repo_path, 'commit', '--allow-empty', '-m', 'base')
            candidate = git.resolve(repo_path, 'HEAD')
            git.run(repo_path, 'checkout', '-b', 'dsdd/p/T01')
            (repo_path / 'old.txt').write_text('preserve history')
            previous = git.commit(repo_path, ['old.txt'], 'old progress')
            git.run(repo_path, 'reset', '--hard', candidate)
            repo = Repo('server', repo_path, 'refs/heads/main', 'python', ('API',))
            product = SimpleNamespace(key='fixture')
            proposal = SimpleNamespace(id='p', revision='rev', data={})
            store = Store(root / 'state')
            snapshot = _snapshot_ref(proposal, 'T01', 'server', 'rev', previous)
            restart = _restart_ref(proposal, 'T01', 'server', 'rev')
            git.run(repo_path, 'update-ref', snapshot, previous)
            key = _restart_record(product, proposal, 'T01', 'server')
            store.write(key, {'state': 'prepared', 'candidate': candidate, 'previous': previous,
                              'base': candidate, 'dependencies': {}, 'snapshot': snapshot, 'restart': restart})
            with patch('dsdd.tasks._review_entry', return_value={'reason': 'review'}):
                self.assertEqual(_restart_task(product, store, proposal, {'depends_on': []}, repo, 'T01', repo_path), candidate)
            self.assertEqual(store.read(key)['state'], 'activated')
            self.assertEqual(git.resolve(repo_path, restart), candidate)
            self.assertEqual(git.resolve(repo_path, snapshot), previous)
            self.assertFalse((repo_path / 'old.txt').exists())

    def test_dependency_evidence_is_revalidated_before_use(self):
        from dsdd.tasks import _dependency_bases
        proposal = SimpleNamespace(id='p', tasks={('T01', 'server'): {'id': 'T01'}})
        repo = SimpleNamespace(name='server', path=Path('/fixture'))
        state = {'state': 'implemented', 'tested': 'tested'}
        with patch('dsdd.tasks.git.resolve', side_effect=lambda path, ref, **kw: 'source' if ref != 'tested' else 'tested'), \
             patch('dsdd.tasks.git.ancestor', return_value=True), \
             patch('dsdd.tasks.state_at', return_value=state), \
             patch('dsdd.tasks.agreement_usable', return_value=True), \
             patch('dsdd.tasks.verify_local_evidence', side_effect=Blocked('evidence altered')) as verify:
            with self.assertRaisesRegex(Blocked, 'evidence altered'):
                _dependency_bases(None, None, proposal, repo, 'T02', {'depends_on': ['T01']})
            verify.assert_called_once()

    def test_restart_activates_with_git_transaction_and_preserves_old_commit(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo_path, cwd = root / 'repo', root / 'task'
            repo_path.mkdir()
            git.run(repo_path, 'init', '-b', 'main')
            git.run(repo_path, 'config', 'user.name', 'Fixture')
            git.run(repo_path, 'config', 'user.email', 'fixture@example.test')
            git.run(repo_path, 'commit', '--allow-empty', '-m', 'base')
            base = git.resolve(repo_path, 'HEAD')
            git.run(repo_path, 'worktree', 'add', '-b', 'dsdd/p/T01', str(cwd), 'main')
            (cwd / 'progress.txt').write_text('kept in snapshot')
            previous = git.commit(cwd, ['progress.txt'], 'old progress')
            repo = Repo('server', repo_path, 'refs/heads/main', 'python', ('API',))
            product = SimpleNamespace(key='fixture')
            proposal = SimpleNamespace(id='p', revision='rev', data={})
            store = Store(root / 'state')
            with patch('dsdd.tasks._review_entry', return_value={'reason': 'changed'}), \
                 patch('dsdd.tasks.state_at', return_value={'state': 'planned', 'revision': 'old'}):
                self.assertEqual(_restart_task(product, store, proposal, {'depends_on': []}, repo, 'T01', cwd), base)
            snapshot = _snapshot_ref(proposal, 'T01', 'server', 'rev', previous)
            self.assertEqual(git.resolve(repo_path, snapshot), previous)
            self.assertEqual(git.resolve(cwd, 'HEAD'), base)
            self.assertFalse((cwd / 'progress.txt').exists())
            self.assertEqual(store.read(_restart_record(product, proposal, 'T01', 'server'))['state'], 'activated')

    def test_restart_blocks_when_base_advances_before_ref_transaction(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo_path, cwd = root / 'repo', root / 'task'
            repo_path.mkdir()
            git.run(repo_path, 'init', '-b', 'main')
            git.run(repo_path, 'config', 'user.name', 'Fixture')
            git.run(repo_path, 'config', 'user.email', 'fixture@example.test')
            git.run(repo_path, 'commit', '--allow-empty', '-m', 'base')
            base = git.resolve(repo_path, 'HEAD')
            git.run(repo_path, 'worktree', 'add', '-b', 'dsdd/p/T01', str(cwd), 'main')
            (cwd / 'progress.txt').write_text('kept')
            previous = git.commit(cwd, ['progress.txt'], 'progress')
            repo = Repo('server', repo_path, 'refs/heads/main', 'python', ('API',))
            product = SimpleNamespace(key='fixture')
            proposal = SimpleNamespace(id='p', revision='rev', data={})
            store = Store(root / 'state')
            original = git.run
            def advance(path, *args, **kwargs):
                if args[:2] == ('update-ref', '--stdin'):
                    tree = git.text(original(repo_path, 'rev-parse', f'{base}^{{tree}}'))
                    new = git.text(original(repo_path, 'commit-tree', tree, '-p', base, '-m', 'advance'))
                    original(repo_path, 'update-ref', 'refs/heads/main', new, base)
                return original(path, *args, **kwargs)
            with patch('dsdd.tasks._review_entry', return_value={'reason': 'changed'}), \
                 patch('dsdd.tasks.state_at', return_value={'state': 'planned', 'revision': 'old'}), \
                 patch('dsdd.tasks.git.run', side_effect=advance):
                with self.assertRaisesRegex(Blocked, 'task ref changed'):
                    _restart_task(product, store, proposal, {'depends_on': []}, repo, 'T01', cwd)
            self.assertEqual(git.resolve(cwd, 'HEAD'), previous)
            self.assertEqual((cwd / 'progress.txt').read_text(), 'kept')
            self.assertEqual(git.resolve(repo_path, _snapshot_ref(proposal, 'T01', 'server', 'rev', previous)), previous)
