"""Deterministic real-Git checks for snapshot consistency and deadlines."""
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock
import os,subprocess,time
from dsdd import git,snapshot,cli
from dsdd.snapshot_consistency import Reader,UnpinnedRead

class ConsistencyTests(TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name);self.repo=self.root/'repo';self.repo.mkdir()
        self.git('init','--initial-branch=main');self.git('config','user.name','Fixture');self.git('config','user.email','fixture@example.test');(self.repo/'a').write_text('one');self.git('add','a');self.git('commit','-m','one');self.first=self.git('rev-parse','HEAD');self.git('commit','--allow-empty','-m','two');self.second=self.git('rev-parse','HEAD');self.git('switch','-c','side');self.git('update-ref','refs/heads/main',self.first)
        self.repository=SimpleNamespace(name='server',path=self.repo,branch='refs/heads/main');self.product=SimpleNamespace(repos={'server':self.repository},key='fixture');self.state=self.root/'state';self.state.mkdir();self.store=SimpleNamespace(path=self.state)
    def git(self,*args):return subprocess.check_output(['git','-C',str(self.repo),*args],stderr=subprocess.DEVNULL,text=True).strip()
    def run_with(self,hook,attempts=3,budget=30):
        count=0
        def read(product,store,harness):
            nonlocal count
            count+=1;sha=git.resolve(self.repo,'refs/heads/main');hook(count);return {'sha':sha}
        with mock.patch.object(snapshot,'_harness',return_value={}),mock.patch.object(snapshot,'_read_once',side_effect=read):return snapshot.run(self.product,self.store,attempts=attempts,budget=budget)
    def test_integration_ref_advance_retries_with_head_elsewhere(self):
        result=self.run_with(lambda n:self.git('update-ref','refs/heads/main',self.second) if n==1 else None)
        self.assertEqual(self.git('symbolic-ref','HEAD'),'refs/heads/side');self.assertEqual(result['sha'],self.second);self.assertEqual(result['consistency']['attempts'],2);self.assertTrue(result['consistency']['stable'])
    def test_persistent_movement_yields_unstable(self):
        result=self.run_with(lambda n:self.git('update-ref','refs/heads/main',self.second if n%2 else self.first),attempts=2)
        self.assertEqual(result['consistency']['attempts'],2);self.assertFalse(result['consistency']['stable']);self.assertIn('integration/server',result['consistency']['changed'])
    def test_refs_and_local_state_changes_detected(self):
        (self.state/'operations').mkdir();(self.state/'drafts/fixture').mkdir(parents=True)
        def change(n):
            self.git('update-ref','refs/heads/dsdd/alpha/T01',self.first);self.git('update-ref','refs/dsdd/findings/alpha/T01/server/one',self.second);(self.state/'operations/a.json').write_text('{}');(self.state/'drafts/fixture/a.json').write_text('{}');(self.state/'products.json').write_text('{}');(self.state/'product-branches.json').write_text('{}')
        result=self.run_with(change,attempts=1);self.assertEqual(set(result['consistency']['changed']),{'refs/server','state/operations','state/drafts','state/products.json','state/product-branches.json'})
    def test_aba_is_a_documented_limit(self):
        def change(n):self.git('update-ref','refs/heads/main',self.second);self.git('update-ref','refs/heads/main',self.first)
        self.assertTrue(self.run_with(change,attempts=1)['consistency']['stable'])
    def test_unpinned_reads_rejected_and_functions_restored(self):
        reader=Reader(self.product,self.store,time.monotonic()+10);_,table,branches=reader.fingerprint();original=(git.run,git.resolve,git.refs)
        with self.assertRaises(UnpinnedRead):
            with reader.pinned(table,branches):git.resolve(self.repo,'other-branch')
        self.assertEqual((git.run,git.resolve,git.refs),original)
    def test_missing_ref_and_sha_peel(self):
        reader=Reader(self.product,self.store,time.monotonic()+10);_,table,branches=reader.fingerprint()
        with reader.pinned(table,branches):
            self.assertEqual(git.resolve(self.repo,'refs/heads/main'),self.first);self.assertIsNone(git.resolve(self.repo,'dsdd/missing/T01',required=False));self.assertEqual(git.resolve(self.repo,self.second+'^1'),self.first)
    def test_deadline_kills_git_process_group(self):
        folder=self.root/'fake';folder.mkdir();pid=self.root/'pid';script=folder/'git';script.write_text('#!/bin/sh\necho $$ > "$F3_PID"\nsleep 10\n');script.chmod(0o755)
        with mock.patch.dict(os.environ,{'PATH':str(folder)+':'+os.environ['PATH'],'F3_PID':str(pid)}),mock.patch.object(snapshot,'_harness',return_value={}):result=snapshot.run(self.product,self.store,budget=1)
        self.assertEqual((result['exit_code'],result['code'],result['retryable']),(5,'cycle-timeout',True));number=int(pid.read_text())
        with self.assertRaises(ProcessLookupError):os.kill(number,0)
    def test_invalid_cli_flag_values_rejected(self):
        with redirect_stderr(StringIO()),self.assertRaises(SystemExit) as caught:cli.main(['snapshot','--attempts','0'])
        self.assertEqual(caught.exception.code,2)
        with redirect_stderr(StringIO()),self.assertRaises(SystemExit) as caught:cli.main(['snapshot','--budget','601'])
        self.assertEqual(caught.exception.code,2)

    def test_ref_creation_movement_and_deletion(self):
        reader=Reader(self.product,self.store,time.monotonic()+20);base,_,_=reader.fingerprint();ref='refs/dsdd/findings/alpha/T01/server/example'
        self.git('update-ref',ref,self.first);created,_,_=reader.fingerprint();self.git('update-ref',ref,self.second);moved,_,_=reader.fingerprint();self.git('update-ref','-d',ref);deleted,_,_=reader.fingerprint()
        self.assertNotEqual(base['refs/server'],created['refs/server']);self.assertNotEqual(created['refs/server'],moved['refs/server']);self.assertEqual(deleted['refs/server'],base['refs/server'])
    def test_file_replacement_deletion_and_metadata_aba(self):
        folder=self.state/'operations';folder.mkdir();path=folder/'a.json';path.write_text('aaa');reader=Reader(self.product,self.store,time.monotonic()+20);before,_,_=reader.fingerprint();old=path.stat();path.write_text('bbb');os.utime(path,ns=(old.st_atime_ns,old.st_mtime_ns));aba,_,_=reader.fingerprint();self.assertEqual(before['state/operations'],aba['state/operations']);path.write_text('longer');changed,_,_=reader.fingerprint();self.assertNotEqual(before['state/operations'],changed['state/operations']);path.unlink();removed,_,_=reader.fingerprint();self.assertNotEqual(changed['state/operations'],removed['state/operations'])
    def test_discarded_attempt_does_not_leak_errors(self):
        folder=self.state/'operations';folder.mkdir();path=folder/'a.json';calls=0
        def read(product,store,harness):
            nonlocal calls
            calls+=1
            if calls==1:path.write_text('{');return {'errors':['truncated']}
            return {'errors':[]}
        with mock.patch.object(snapshot,'_harness',return_value={}),mock.patch.object(snapshot,'_read_once',side_effect=read):result=snapshot.run(self.product,self.store)
        self.assertEqual(result['errors'],[]);self.assertEqual(result['consistency']['attempts'],2);self.assertTrue(result['consistency']['stable'])
    def test_eight_inflight_git_processes_are_collected(self):
        folder=self.root/'fake8';folder.mkdir();pid=self.root/'pids';script=folder/'git';script.write_text('#!/bin/sh\necho $$ >> "$F3_PIDS"\nsleep 10\n');script.chmod(0o755)
        repos={f'repo{i}':SimpleNamespace(name=f'repo{i}',path=self.repo,branch='refs/heads/main') for i in range(8)};product=SimpleNamespace(repos=repos,key='fixture')
        with mock.patch.dict(os.environ,{'PATH':str(folder)+':'+os.environ['PATH'],'F3_PIDS':str(pid)}),mock.patch.object(snapshot,'_harness',return_value={}):result=snapshot.run(product,self.store,budget=1)
        self.assertEqual(result['exit_code'],5);numbers=[int(x) for x in pid.read_text().splitlines()];self.assertEqual(len(numbers),8)
        for number in numbers:
            with self.assertRaises(ProcessLookupError):os.kill(number,0)
    def test_batched_object_reads_by_full_id_are_immutable_and_others_rejected(self):
        reader=Reader(self.product,self.store,time.monotonic()+10);_,table,branches=reader.fingerprint();oid=self.git('rev-parse',self.first+':a')
        with reader.pinned(table,branches):
            self.assertEqual(git.run(self.repo,'cat-file','--batch',data=(oid+'\n').encode()).stdout,f'{oid} blob 3\none\n'.encode());self.assertEqual(len(reader.cache),1)
            with self.assertRaises(UnpinnedRead):git.run(self.repo,'cat-file','--batch',data=b'main:a\n')
            with self.assertRaises(UnpinnedRead):git.run(self.repo,'cat-file','--batch',data=oid[:10].encode()+b'\n')
    def test_cache_is_attempt_local(self):
        reader=Reader(self.product,self.store,time.monotonic()+10);_,table,branches=reader.fingerprint()
        with reader.pinned(table,branches):
            git.resolve(self.repo,self.first);first=len(reader.cache);git.resolve(self.repo,self.first);self.assertEqual(len(reader.cache),first);self.assertGreater(first,0)
        with reader.pinned(table,branches):self.assertEqual(reader.cache,{})
        with reader.pinned(table,branches), self.assertRaises(UnpinnedRead):git.run(self.repo,'merge-base',self.first,'main')
    def test_budget_can_stop_before_retry_and_return_unstable(self):
        clock=[100.0]
        def read(product,store,harness):
            value=git.resolve(self.repo,'refs/heads/main');self.git('update-ref','refs/heads/main',self.second);clock[0]+=0.7;return {'sha':value}
        with mock.patch.object(snapshot.time,'monotonic',side_effect=lambda:clock[0]),mock.patch.object(snapshot,'_harness',return_value={}),mock.patch.object(snapshot,'_read_once',side_effect=read):result=snapshot.run(self.product,self.store,attempts=3,budget=1)
        self.assertEqual(result['consistency']['attempts'],1);self.assertFalse(result['consistency']['stable']);self.assertIn('integration/server',result['consistency']['changed'])
