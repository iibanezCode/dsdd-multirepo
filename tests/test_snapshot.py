"""Contract and boundary tests for the experimental snapshot."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock
import json
import os
import subprocess
import hashlib
from dsdd.storage import yaml_bytes
from snapshot_schema_support import validate

from dsdd import cli, snapshot
from dsdd.errors import Blocked, Invalid
from dsdd.snapshot_consistency import UnpinnedRead


class SnapshotTests(TestCase):
    def setUp(self):
        patcher=mock.patch.object(snapshot.proposals,'findings',return_value={}); patcher.start(); self.addCleanup(patcher.stop)

    def product(self):
        docs=SimpleNamespace(name='docs', head=lambda:'a'*40)
        server=SimpleNamespace(name='server',path=Path('/tmp/fixture-server'),head=lambda:'b'*40)
        return SimpleNamespace(name='fixture',root=Path('/tmp/fixture'),docs=docs,actor='Owner',repos={'docs':docs,'server':server},resolve_repo=lambda name:server)

    def proposal(self,ref='alpha',opened='2020-01-01'):
        data={'state':'frozen','base':'a'*40,'title':ref,'opened':opened,'tasks':[{'id':'T01','repo':'server','title':'First','priority':1,'depends_on':[]}]}
        return SimpleNamespace(id=ref,revision='a'*40,data=data,tasks={('T01','server'):data['tasks'][0]})

    def test_partial_task_error_keeps_identity_and_unknowns(self):
        product=self.product(); proposal=self.proposal()
        with mock.patch.object(snapshot.git,'files',side_effect=lambda root,head,folder: [] if folder=='release' else ['propose/alpha/propose.yaml']), mock.patch.object(snapshot.proposals,'frozen',return_value=proposal), mock.patch.object(snapshot.tasks,'task_status',side_effect=Invalid('bad yaml')):
            data=snapshot.run(product, consistency=False)
        task=data['tasks'][0]; self.assertEqual(task['key'],'alpha/T01/server'); self.assertEqual(task['status'],'error'); self.assertIsNone(task['state']); self.assertFalse(task['error']['retryable']); self.assertIsNone(task['blockers']); self.assertTrue(task['blockers_incomplete']); self.assertIsNone(data['proposals'][0]['sprints'][0]['ready_to_test']); self.assertTrue(data['consistency']['checked'])

    def test_release_failure_does_not_invent_empty_proposals(self):
        product=self.product()
        with mock.patch.object(snapshot.git,'files',return_value=['release/r/release.yaml']), mock.patch.object(snapshot,'read_mapping',side_effect=Invalid('bad release')):
            data=snapshot.run(product, consistency=False)
        self.assertIsNone(data['proposals']); self.assertIsNone(data['tasks']); self.assertEqual(data['components']['proposals']['errors'][0]['scope'],'release/r')

    def test_unexpected_error_is_global_four(self):
        out=StringIO()
        with mock.patch.object(cli.workspace,'discover',side_effect=RuntimeError('bug')), redirect_stdout(out):
            code=cli.main(['--state-dir','/tmp/snapshot-unused-state','snapshot'])
        self.assertEqual(code,4); self.assertTrue(json.loads(out.getvalue())['error'].startswith('internal error:'))

    def test_error_retryability(self):
        self.assertFalse(snapshot._error('x','tasks','task/x',Invalid('bad'))['retryable'])
        self.assertTrue(snapshot._error('x','tasks','task/x',Blocked('git'))['retryable'])
        self.assertTrue(snapshot._error('x','tasks','task/x',OSError('io'))['retryable'])

    def test_order_and_sprint_counts(self):
        product=self.product(); alpha=self.proposal('alpha','2021-01-01'); beta=self.proposal('beta','2020-01-01')
        with mock.patch.object(snapshot.git,'files',side_effect=lambda root,head,folder: [] if folder=='release' else ['propose/alpha/propose.yaml','propose/beta/propose.yaml']), mock.patch.object(snapshot.proposals,'frozen',side_effect=lambda product,ref,at: {'alpha':alpha,'beta':beta}[ref]), mock.patch.object(snapshot.tasks,'task_status',return_value=('cancelled',None)):
            data=snapshot.run(product, consistency=False)
        self.assertEqual([p['id'] for p in data['proposals']],['beta','alpha']); sprint=data['proposals'][0]['sprints'][0]; self.assertEqual((sprint['integrated'],sprint['cancelled'],sprint['total'],sprint['ready_to_test']),(0,1,1,False)); self.assertEqual(sprint['note'],'1 cancelada: DSDD no la cuenta como integrada')

    def test_sprint_note_uses_plural_for_multiple_cancellations(self):
        product=self.product(); proposal=self.proposal(); task={'id':'T02','repo':'server','title':'Second','priority':0};proposal.data['tasks'].append(task);proposal.tasks[('T02','server')]=task
        with mock.patch.object(snapshot.git,'files',side_effect=lambda root,head,folder: [] if folder=='release' else ['propose/alpha/propose.yaml']), mock.patch.object(snapshot.proposals,'frozen',return_value=proposal), mock.patch.object(snapshot.tasks,'task_status',return_value=('cancelled',None)):
            data=snapshot.run(product, consistency=False)
        self.assertEqual(data['proposals'][0]['sprints'][0]['note'],'2 canceladas: DSDD no las cuenta como integradas')

    def test_one_unreadable_proposal_remains_visible(self):
        product=self.product(); alpha=self.proposal()
        def load(product,ref,at):
            if ref=='beta': raise Invalid('broken proposal')
            return alpha
        with mock.patch.object(snapshot.git,'files',side_effect=lambda root,head,folder: [] if folder=='release' else ['propose/alpha/propose.yaml','propose/beta/propose.yaml']), mock.patch.object(snapshot.proposals,'frozen',side_effect=load), mock.patch.object(snapshot.tasks,'task_status',return_value=('pending',None)):
            data=snapshot.run(product, consistency=False)
        self.assertEqual([p['status'] for p in data['proposals']],['ok','error']); self.assertEqual(len(data['tasks']),1); self.assertEqual(data['proposals'][1]['error']['scope'],'proposal/beta')

    def test_unpinned_proposal_revision_remains_visible(self):
        product=self.product(); alpha=self.proposal()
        def load(product,ref,at):
            if ref=='beta': raise UnpinnedRead('Unpinned ref: develop')
            return alpha
        with mock.patch.object(snapshot.git,'files',side_effect=lambda root,head,folder: [] if folder=='release' else ['propose/alpha/propose.yaml','propose/beta/propose.yaml']), mock.patch.object(snapshot.proposals,'frozen',side_effect=load), mock.patch.object(snapshot.tasks,'task_status',return_value=('pending',None)):
            data=snapshot.run(product, consistency=False)
        self.assertEqual([p['status'] for p in data['proposals']],['ok','error']); error=data['proposals'][1]['error']; self.assertEqual(error['scope'],'proposal/beta'); self.assertFalse(error['retryable']); self.assertIn('Unpinned ref: develop',error['message'])

    def test_unexpected_programming_error_propagates_from_source(self):
        with mock.patch.object(snapshot.git,'files',side_effect=TypeError('bug')):
            with self.assertRaises(TypeError): snapshot.run(self.product(), consistency=False)

    def test_unrelated_key_error_is_not_converted_to_task_data(self):
        product=self.product(); proposal=self.proposal()
        with mock.patch.object(snapshot.git,'files',side_effect=lambda root,head,folder: [] if folder=='release' else ['propose/alpha/propose.yaml']), mock.patch.object(snapshot.proposals,'frozen',return_value=proposal), mock.patch.object(snapshot.tasks,'task_status',side_effect=KeyError('state')), mock.patch.object(snapshot.git,'resolve',return_value=None), mock.patch.object(snapshot.tasks,'state_at',return_value={'state':'planned'}):
            with self.assertRaises(KeyError): snapshot.run(product, consistency=False)

    def test_unrelated_key_error_is_not_converted_to_proposal_data(self):
        product=self.product()
        with mock.patch.object(snapshot.git,'files',side_effect=lambda root,head,folder: [] if folder=='release' else ['propose/alpha/propose.yaml']), mock.patch.object(snapshot.proposals,'frozen',side_effect=KeyError('base')), mock.patch.object(snapshot,'read_mapping',return_value=self.proposal().data):
            with self.assertRaises(KeyError): snapshot.run(product, consistency=False)

    def test_harness_hash_tracks_versioned_and_untracked_content(self):
        with TemporaryDirectory() as temporary:
            root=Path(temporary)
            def git(*args): return subprocess.run(['git','-C',str(root),*args],check=True,capture_output=True)
            git('init','--initial-branch=main'); (root/'tracked.txt').write_text('one'); git('add','tracked.txt'); git('-c','user.name=Fixture','-c','user.email=fixture@example.test','commit','-m','fixture')
            with mock.patch.object(snapshot.version,'checkout',return_value=root):
                clean=snapshot._harness(); self.assertEqual(clean,snapshot._harness()); self.assertFalse(clean['local_changes'])
                (root/'tracked.txt').write_text('two'); changed=snapshot._harness(); self.assertTrue(changed['local_changes']); self.assertNotEqual(clean['dirty_hash'],changed['dirty_hash'])
                (root/'extra.txt').write_text('new'); added=snapshot._harness(); self.assertNotEqual(changed['dirty_hash'],added['dirty_hash'])
                (root/'extra.txt').unlink(); git('add','tracked.txt'); (root/'tracked.txt').write_text('one'); staged=snapshot._harness(); self.assertNotEqual(clean['dirty_hash'],staged['dirty_hash'])

    def test_harness_hash_accepts_untracked_nested_repository(self):
        with TemporaryDirectory() as temporary:
            root=Path(temporary)
            def git(*args,cwd=root): return subprocess.run(['git','-C',str(cwd),*args],check=True,capture_output=True)
            git('init','--initial-branch=main'); (root/'tracked.txt').write_text('one'); git('add','tracked.txt'); git('-c','user.name=Fixture','-c','user.email=fixture@example.test','commit','-m','fixture')
            with mock.patch.object(snapshot.version,'checkout',return_value=root):
                clean=snapshot._harness()
                (root/'nested').mkdir(); git('init','--initial-branch=main',cwd=root/'nested')
                nested=snapshot._harness()
                self.assertIsNotNone(nested['dirty_hash']); self.assertNotEqual(clean['dirty_hash'],nested['dirty_hash']); self.assertEqual(nested,snapshot._harness())

    def test_harness_outside_git(self):
        with TemporaryDirectory() as temporary, mock.patch.object(snapshot.version,'checkout',return_value=Path(temporary)):
            data=snapshot._harness(); self.assertIsNone(data['commit']); self.assertIsNone(data['dirty_hash'])

    def test_release_listing_error_preserves_unknown(self):
        with mock.patch.object(snapshot.git,'files',side_effect=Blocked('git failed')):
            data=snapshot.run(self.product(), consistency=False)
        self.assertIsNone(data['tasks']); self.assertIsNone(data['proposals']); error=data['components']['proposals']['errors'][0]; self.assertEqual(error['code'],'release-unreadable'); self.assertTrue(error['retryable'])

    def test_priority_order_is_stable(self):
        product=self.product(); proposal=self.proposal(); rows=proposal.data['tasks']; rows.extend([{'id':'T02','repo':'server','title':'Second','priority':3},{'id':'T03','repo':'server','title':'Third','priority':3}]); proposal.tasks.update({(t['id'],t['repo']):t for t in rows})
        with mock.patch.object(snapshot.git,'files',side_effect=lambda root,head,folder: [] if folder=='release' else ['propose/alpha/propose.yaml']), mock.patch.object(snapshot.proposals,'frozen',return_value=proposal), mock.patch.object(snapshot.tasks,'task_status',return_value=('pending',None)):
            data=snapshot.run(product, consistency=False)
        self.assertEqual([x['id'] for x in data['tasks']],['T02','T03','T01'])

    def test_real_empty_product_schema_and_no_writes(self):
        with TemporaryDirectory() as temporary:
            root=Path(temporary); docs=root/'docs'; server=root/'server'; state=root/'state'
            for repo in (docs,server):
                repo.mkdir(); subprocess.run(['git','-C',str(repo),'init','--initial-branch=main'],check=True,capture_output=True)
                for key,value in [('user.name','Fixture'),('user.email','fixture@example.test')]: subprocess.run(['git','-C',str(repo),'config',key,value],check=True)
            manifest=root/'manifest.yaml'; manifest.write_bytes(yaml_bytes({'schema':1,'product':'fixture','docs':'docs','actor':'Owner','repos':[{'name':'docs','path':'.','integration':'main','stack':'python'},{'name':'server','path':'../server','integration':'main','stack':'python','platform':'API'}]}))
            def invoke(*args):
                output=StringIO()
                with redirect_stdout(output): code=cli.main(['--root',str(docs),'--state-dir',str(state),'--json',*map(str,args)])
                return code,json.loads(output.getvalue())
            with mock.patch.dict(os.environ,{'DSDD_STATE_DIR':str(state),'DSDD_HOOK_STATE':str(root/'hooks')}):
                code,result=invoke('setup','--manifest',manifest,'--confirm'); self.assertEqual(code,0,result)
                def fingerprint():
                    return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file() and not p.is_symlink()}
                before=fingerprint()
                schema=json.loads((Path(__file__).resolve().parents[1]/'reference/snapshot-schema.json').read_text())
                for _ in range(20):
                    code,result=invoke('snapshot'); self.assertEqual(code,0,result); validate(result,schema); self.assertEqual(result['tasks'],[]); self.assertTrue(result['consistency']['checked'])
                self.assertEqual(before,fingerprint())
