"""Exercise the snapshot contract on independently constructed Git fixtures."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
import hashlib
import json
import os
import subprocess
import sys

from dsdd.cli import main
from dsdd.storage import yaml_bytes
from snapshot_schema_support import validate

SPEC = '''# CORE — Core

## CORE

### CORE-R01 · Return a status
- **Delta:** new
- **Statement:** A service responds with "ready".

#### CORE-001 · A caller receives ready
- **Delta:** new
- **Type:** Success
- **Priority:** High
- **Given** a deployed service
- **When** a caller reads its status
- **Then** the response includes ready
- **Verification:** API: Automated
'''


class SnapshotIntegrationTests(TestCase):
    def test_real_proposals_partial_errors_and_readonly(self):
        with TemporaryDirectory() as temporary:
            root=Path(temporary); docs=root/'docs'; server=root/'server'; state=root/'state'
            env={'DSDD_STATE_DIR':str(state),'DSDD_HOOK_STATE':str(root/'hooks'),
                 'GIT_CONFIG_GLOBAL':'/dev/null','GIT_CONFIG_SYSTEM':'/dev/null'}
            with mock.patch.dict(os.environ,env):
                def git(repo,*args):
                    return subprocess.check_output(['git','-C',str(repo),*args],stderr=subprocess.STDOUT,text=True).strip()
                for repo in (docs,server):
                    repo.mkdir(); git(repo,'init','--initial-branch=main'); git(repo,'config','user.name','Fixture'); git(repo,'config','user.email','fixture@example.test')
                def input_file(name,data):
                    path=root/name; path.write_bytes(data.encode() if isinstance(data,str) else yaml_bytes(data)); return path
                manifest=input_file('manifest.yaml',{'schema':1,'product':'fixture','docs':'docs','actor':'Owner','repos':[{'name':'docs','path':'.','integration':'main','stack':'python'},{'name':'server','path':'../server','integration':'main','stack':'python','platform':'API','suites':{'default':{'command':[sys.executable,'run_tests.py'],'junit':['report.xml']}}}]})
                def invoke(*args, roles=True, structured=True):
                    cmd=list(map(str,args))
                    for _ in range(10):
                        out=StringIO(); options=['--root',str(docs),'--state-dir',str(state)]+(['--json'] if structured else [])
                        with redirect_stdout(out): code=main(options+cmd)
                        result=json.loads(out.getvalue())
                        if result.get('state')!='waiting-role' or not roles: return code,result
                        request=json.loads(Path(result['request']['path']).read_text())
                        response={'request':request['request'],'status':'complete','summary':'Fixture result','files':[],'questions':[],'findings':[],'review':{'examined':['plan'],'evidence':['fixture'],'conclusion':'No data changes.','data_changes':[]}}
                        result_file=root/'role-result.json'; result_file.write_text(json.dumps(response)); cmd=['resume',result['operation'],'--result',str(result_file)]
                    self.fail('role did not settle')
                code,result=invoke('setup','--manifest',manifest,'--confirm'); self.assertEqual(code,0,result)
                for module,opened in [('ALPHA','2021-01-01'),('BETA','2020-01-01')]:
                    ref=module.lower(); entries=[{'id':'T01','title':'First','repo':'server','cases':[f'{module}-001'],'priority':1}]
                    if module=='ALPHA': entries.append({'id':'T02','title':'Second','repo':'server','cases':[f'{module}-001'],'priority':3})
                    agreement={'title':ref,'objective':'Fixture coverage','opened':opened,'new_spec_modules':{module:module},'tasks':entries,'points':[{'case':f'{module}-001','id':'api','mode':'automated','platform':'API','steps':'request','expected':'ready','participants':['server'],'tests':[{'repo':'server','suite':'default','classname':'Service','name':f'test_{module}_001'}]}]}
                    source=input_file(ref+'-agreement.yaml',agreement); delta=input_file('delta_'+module+'.md',SPEC.replace('CORE',module))
                    code,result=invoke('propose',ref,'--file',source,'--delta',delta); self.assertEqual(code,0,result)
                    code,result=invoke('propose',ref,'--freeze'); self.assertEqual(code,0,result)
                plan=input_file('plan.yaml',{'phases':[{'id':'skeleton','goal':'Establish behavior','paths':['service.py']}], 'verification_parts':[{'case':'ALPHA-001','mode':'automated','tests':[{'repo':'server','suite':'default','classname':'Service','name':'test_ALPHA_001'}]}], 'evidence':[{'requirement':'ALPHA-R01','path':'service.py','line':1,'symbol':'status'}]})
                plan.with_suffix('.md').write_text('# Fixture plan\n\n## Phase skeleton\nEstablish behavior.\n')
                code,result=invoke('plan','alpha','T01','server','--file',plan,'--close'); self.assertEqual(code,0,result); task_worktree=Path(result['worktree'])
                code,view=invoke('snapshot',structured=False); self.assertEqual(code,0,view)
                schema=json.loads((Path(__file__).resolve().parents[1]/'reference/snapshot-schema.json').read_text()); validate(view,schema)
                self.assertEqual([p['id'] for p in view['proposals']],['beta','alpha'])
                self.assertEqual([x['key'] for x in view['tasks']],['beta/T01/server','alpha/T02/server','alpha/T01/server'])
                code,status=invoke('status'); self.assertEqual(code,0,status)
                by_key={(t['proposal'],t['task'],t['repo']):(t['state'],t['commit']) for t in status['tasks']}
                self.assertEqual({(t['proposal'],t['id'],t['repo']):(t['state'],t['commit']) for t in view['tasks']},by_key)
                for t in view['tasks']:
                    self.assertEqual(t['blockers'],[]); self.assertFalse(t['blockers_incomplete']); self.assertFalse(t['action_unknown']); self.assertIn(t['plan_status'],('ok','none'))
                def corrupt(repo,path,content):
                    before=git(repo,'rev-parse','HEAD'); target=repo/path; target.parent.mkdir(parents=True,exist_ok=True); target.write_text(content); git(repo,'add',str(path)); git(repo,'commit','-m','fixture malformed'); return before
                broken='broken: [unterminated\n'; task_path=Path('docs/plans/alpha/T01/plan.yaml')
                for repo,path,component,scope,content in [(docs,Path('propose/beta/propose.yaml'),'proposals','proposal/beta',broken),(docs,Path('propose/beta/propose.yaml'),'proposals','proposal/beta','state: frozen\n'),(task_worktree,task_path,'tasks','task/alpha/T01/server',broken),(task_worktree,task_path,'tasks','task/alpha/T01/server','{}\n'),(task_worktree,task_path,'tasks','task/alpha/T01/server','unrelated: value\n'),(task_worktree,task_path,'tasks','task/alpha/T01/server','state: mystery\n'),(docs,Path('release/fault/release.yaml'),'proposals','release/fault',broken)]:
                    before=corrupt(repo,path,content)
                    try:
                        code,partial=invoke('snapshot'); self.assertEqual(code,0,partial); self.assertEqual(partial['components'][component]['errors'][0]['scope'],scope)
                        if scope.startswith('release/'): self.assertIsNone(partial['proposals']); self.assertIsNone(partial['tasks'])
                        elif scope.startswith('task/'): self.assertEqual(next(t for t in partial['tasks'] if t['key']=='alpha/T01/server')['status'],'error')
                        else: self.assertEqual(next(p for p in partial['proposals'] if p['id']=='beta')['status'],'error')
                    finally: git(repo,'reset','--hard',before)
                operation=state/'operations/ffffffffffffffff.json'; operation.write_text('{"id":')
                try:
                    code,_=invoke('status'); self.assertEqual(code,2)
                    code,result=invoke('snapshot'); self.assertEqual(code,0,result); self.assertEqual(result['components']['operations']['status'],'error'); self.assertEqual(result['components']['operations']['errors'][0]['scope'],'operation/ffffffffffffffff.json')
                finally: operation.unlink()
                def fingerprint(): return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file() and not p.is_symlink()}
                before=fingerprint()
                for _ in range(20): self.assertEqual(invoke('snapshot')[0],0)
                self.assertEqual(before,fingerprint())
