import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

from dsdd import git
from dsdd.publish import read_mapping


class ConcurrentFindingTests(TestCase):
    def test_two_states_create_distinct_findings_in_real_git(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            repo.mkdir()
            git.run(repo, 'init', '-b', 'main')
            git.run(repo, 'config', 'user.name', 'Fixture')
            git.run(repo, 'config', 'user.email', 'fixture@example.test')
            git.run(repo, 'commit', '--allow-empty', '-m', 'base')
            code = '''
import json, pathlib, sys, time
from types import SimpleNamespace
from dsdd import tasks
from dsdd.cli import _dispatch
from dsdd.storage import Store
root=pathlib.Path(sys.argv[1]); state=pathlib.Path(sys.argv[2]); gate=pathlib.Path(sys.argv[3]); label=sys.argv[4]
repo=SimpleNamespace(path=root, name='server')
proposal=SimpleNamespace(id='p', tasks={('T01','server'): {}})
product=SimpleNamespace(key='fixture', actor='Owner', resolve_repo=lambda name: repo)
tasks.task_context=lambda *args: (proposal,repo,{})
tasks._worktree=lambda *args,**kwargs: root
args=SimpleNamespace(command='finding', proposal='p', task='T01', repo='server', summary=label,
                     evidence='fixture evidence', blocking=True, affected=[], phase=None)
while not gate.exists(): time.sleep(.01)
print(json.dumps(_dispatch(args,product,root,Store(state),None)))
'''
            env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'src'))
            gate = root / 'go'
            workers = [subprocess.Popen([sys.executable, '-c', code, str(repo), str(root / f'state{i}'),
                                         str(gate), f'finding {i}'], env=env, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, text=True) for i in range(2)]
            try:
                gate.touch()
                outputs = [worker.communicate(timeout=20) for worker in workers]
                self.assertTrue(all(worker.returncode == 0 for worker in workers), outputs)
                created = [json.loads(out)['finding']['id'] for out, _ in outputs]
                self.assertEqual(len(set(created)), 2)
                saved = read_mapping(repo, git.resolve(repo, 'HEAD'), 'docs/plans/p/T01/findings.yaml')
                self.assertEqual({entry['id'] for entry in saved['findings']}, set(created))
                self.assertEqual(len(git.refs(repo, 'refs/dsdd/findings/p/T01/server/')), 2)
                from types import SimpleNamespace
                from dsdd.proposals import findings
                repository = SimpleNamespace(path=repo, head=lambda: git.resolve(repo, 'HEAD'))
                product = SimpleNamespace(resolve_repo=lambda name: repository)
                proposal = SimpleNamespace(id='p', tasks={('T01', 'server'): {}})
                self.assertEqual(set(findings(product, proposal)), set(created))
            finally:
                for worker in workers:
                    if worker.poll() is None:
                        worker.kill()
                        worker.wait()

    def test_restart_preserves_old_finding_without_reusing_its_decision(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from dsdd import proposals, tasks
        from dsdd.deliver import _unresolved_findings
        from dsdd.storage import Store, yaml_bytes
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo_path = root / 'repo'
            repo_path.mkdir()
            git.run(repo_path, 'init', '-b', 'main')
            git.run(repo_path, 'config', 'user.name', 'Fixture')
            git.run(repo_path, 'config', 'user.email', 'fixture@example.test')
            git.run(repo_path, 'commit', '--allow-empty', '-m', 'base')
            base = git.resolve(repo_path, 'HEAD')
            old = {'id': 'server-T01-F01', 'summary': 'old', 'evidence': 'old evidence',
                   'repo': 'server', 'task': 'T01', 'source': base,
                   'affected': [['T01', 'server']], 'blocks': True, 'actor': 'Owner'}
            target = repo_path / 'docs/plans/p/T01/findings.yaml'
            target.parent.mkdir(parents=True)
            target.write_bytes(yaml_bytes({'findings': [old]}))
            old_commit = git.commit(repo_path, ['docs/plans/p/T01/findings.yaml'], 'old finding')
            git.run(repo_path, 'update-ref', f'refs/dsdd/snapshots/p/T01/server/rev/{old_commit}', old_commit)
            git.run(repo_path, 'reset', '--hard', base)
            repository = SimpleNamespace(path=repo_path, name='server', head=lambda: git.resolve(repo_path, 'HEAD'))
            product = SimpleNamespace(actor='Owner', resolve_repo=lambda name: repository)
            proposal = SimpleNamespace(id='p', tasks={('T01', 'server'): {}},
                                       data={'decisions': [{'finding': old['id'], 'decision': 'resolved'}]})
            with patch('dsdd.tasks.task_context', return_value=(proposal, repository, {})), \
                 patch('dsdd.tasks._worktree', return_value=repo_path):
                result = tasks.finding(product, Store(root / 'state'), 'p', 'T01', 'server',
                                       summary='new', evidence='new evidence', blocking=True, affected=[])
            new = result['finding']
            self.assertNotEqual(new['id'], old['id'])
            self.assertEqual(set(proposals.findings(product, proposal)), {old['id'], new['id']})
            self.assertEqual(set(_unresolved_findings(product, proposal)), {new['id']})
            self.assertTrue(_unresolved_findings(product, proposal)[new['id']]['blocks'])
