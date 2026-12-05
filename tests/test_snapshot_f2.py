"""F2 derived source and malformed-record boundary coverage."""
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock
import json
from dsdd import snapshot_derived as derived, snapshot_shapes as shapes
from dsdd.errors import Blocked, Invalid

class DerivedSnapshotTests(TestCase):
    def test_f1_v1_02_regressions_have_field_paths(self):
        proposal={'state':'frozen','base':'main','title':'Example','opened':'2026-01-01','tasks':[]}
        for field,value in [('base',None),('contracts',5)]:
            with self.subTest(field=field),self.assertRaisesRegex(Invalid,field):shapes.proposal({**proposal,field:value})
        with self.assertRaisesRegex(Invalid,'proposals'):shapes.release({'state':'delivered','proposals':5})

    def test_operations_are_isolated_and_task_association_is_accredited(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp); ops=root/'operations';ops.mkdir(); product=SimpleNamespace(root=root/'product');store=SimpleNamespace(path=root)
            row={'key':'alpha/T01/server','operations':None};rows={row['key']:row}; result={'generated_at':'2026-01-01T00:01:00+00:00'}; errors=[]
            def report(code,component,scope,exc):errors.append((code,component,scope,str(exc)))
            rec={'id':'one','command':'plan','args':['plan','alpha','T01','server'],'updated':'2026-01-01T00:00:00+00:00','state':'blocked','product':str(product.root),'blocker':'first line\nmore'}
            (ops/'one.json').write_text(json.dumps(rec));(ops/'bad.json').write_text('{')
            (ops/'other.json').write_text(json.dumps({**rec,'id':'other','product':'/unrelated'}))
            (ops/'invalid-args.json').write_text(json.dumps({**rec,'id':'invalid-args','args':['plan','--bad']}))
            derived._operations(product,store,result,rows,report)
            self.assertEqual(len(result['operations']),2);by_id={x['id']:x for x in result['operations']};self.assertEqual(by_id['one']['task'],{'key':row['key'],'accredited':True});self.assertEqual(by_id['one']['age_s'],60);self.assertEqual(by_id['one']['short'],'first line');self.assertEqual(by_id['one']['kind'],'blocked');self.assertIsNone(by_id['invalid-args']['line']);self.assertIsNone(row['operations']);self.assertEqual(errors[0][2],'operation/bad.json')

    def test_drafts_skip_frozen_and_report_one_bad_record(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp); product=SimpleNamespace(key='key');folder=root/'drafts/key';folder.mkdir(parents=True);store=SimpleNamespace(path=root);errors=[]
            (folder/'alpha.json').write_text(json.dumps({'agreement':{'title':'hidden'}}));(folder/'open.json').write_text(json.dumps({'agreement':{'title':'Open'}}));(folder/'bad.json').write_text('{')
            result={'proposals':[{'id':'alpha'}]}
            derived._drafts(product,store,result,set(),None,lambda code,component,scope,exc: errors.append(scope) or {'scope':scope})
            self.assertEqual([x['ref'] for x in result['opening']],['bad','open']);self.assertEqual(result['opening'][1]['title'],'Open');self.assertEqual(errors,['draft/bad'])

    def test_findings_called_once_and_phase_does_not_block_task(self):
        repo=SimpleNamespace(name='server',path=Path('/tmp/unneeded'));product=SimpleNamespace(root=Path('/tmp/unneeded'),resolve_repo=lambda name:repo)
        definitions=[{'id':'T01','repo':'server','title':'one','depends_on':[]},{'id':'T02','repo':'server','title':'two','depends_on':['T01']}];p=SimpleNamespace(id='alpha',data={'decisions':[]},tasks={(d['id'],d['repo']):d for d in definitions})
        def row(id,state):return {'key':f'alpha/{id}/server','proposal':'alpha','id':id,'repo':'server','status':'ok','state':state,'commit':None,'blockers':None,'blockers_incomplete':True,'action':None,'action_unknown':True,'phases':None}
        result={'proposals':[{'id':'alpha','status':'ok'}],'tasks':[row('T01','pending'),row('T02','pending')],'generated_at':datetime.now(timezone.utc).isoformat()}
        finding={'id':'F1','summary':'s','blocks':True,'phase':'phase1','affected':[['T02','server']],'repo':'server','task':'T02'}
        with mock.patch.object(derived.proposals,'findings',return_value={'F1':finding}) as call:
            derived.enrich(product,None,result,{'alpha':p},set(),'x',lambda *args:None)
        call.assert_called_once();first,second=result['tasks'];self.assertEqual(first['blockers'],[]);self.assertEqual(second['blockers'][0]['kind'],'dependency');self.assertEqual(len(second['blockers']),1);self.assertEqual(second['phase_findings'],[]);self.assertIsNone(second['action']);self.assertFalse(second['action_unknown'])

    def test_unreadable_findings_leave_phase_blockers_unknown(self):
        repo=SimpleNamespace(name='server',path=Path('/tmp/unneeded'));product=SimpleNamespace(root=Path('/tmp/unneeded'),resolve_repo=lambda name:repo)
        definition={'id':'T01','repo':'server','title':'one','depends_on':[]};p=SimpleNamespace(id='alpha',data={},tasks={('T01','server'):definition});row={'key':'alpha/T01/server','proposal':'alpha','id':'T01','repo':'server','status':'ok','state':'planned','commit':'a'*40,'blockers':None,'blockers_incomplete':True,'action':None,'action_unknown':True,'phases':None};result={'proposals':[{'id':'alpha','status':'ok'}],'tasks':[row],'generated_at':datetime.now(timezone.utc).isoformat()}
        with mock.patch.object(derived.proposals,'findings',side_effect=Blocked('ambiguous')), mock.patch.object(derived,'read_mapping',return_value={'state':'planned','phases':[{'id':'p'}]}):
            derived.enrich(product,None,result,{'alpha':p},set(),'x',lambda code,comp,scope,exc:{'code':code,'scope':scope})
        self.assertIsNone(row['phases']['blocked_by']);self.assertIsNone(row['phase_findings']);self.assertIsNone(row['blockers'])

    def test_ambiguous_findings_do_not_hide_other_proposal(self):
        product=SimpleNamespace(root=Path('/tmp/unneeded')); p=SimpleNamespace(id='alpha',data={},tasks={}); row={'key':'alpha/T01/server','proposal':'alpha','id':'T01','repo':'server','status':'ok','state':'pending','commit':None,'blockers':None,'blockers_incomplete':True,'action':None,'action_unknown':True,'phases':None};result={'proposals':[{'id':'alpha','status':'ok'}],'tasks':[row],'generated_at':datetime.now(timezone.utc).isoformat()}
        with mock.patch.object(derived.proposals,'findings',side_effect=Blocked('ambiguous')):
            derived.enrich(product,None,result,{'alpha':p},set(),'x',lambda code,comp,scope,exc:{'code':code,'scope':scope})
        self.assertEqual(result['proposals'][0]['findings_status'],'error');self.assertIsNone(row['blockers']);self.assertTrue(row['action_unknown']);self.assertIsNone(row['phase_findings'])

class SystematicMutationTests(TestCase):
    def test_proposal_mutations(self):
        from snapshot_mutation_support import mutate_proposal
        result=mutate_proposal();self.assertGreater(result['mutations'],400);self.assertEqual(result['failures'],[])

    def test_plan_mutations(self):
        from snapshot_mutation_support import mutate_plan
        result=mutate_plan();self.assertGreater(result['mutations'],400);self.assertEqual(result['failures'],[])

    def test_findings_mutations(self):
        from snapshot_mutation_support import mutate_findings
        result=mutate_findings();self.assertGreater(result['mutations'],100);self.assertEqual(result['failures'],[])

    def test_release_mutations(self):
        from snapshot_mutation_support import mutate_release
        result=mutate_release();self.assertGreater(result['mutations'],20);self.assertEqual(result['failures'],[])

    def test_operation_mutations(self):
        from snapshot_mutation_support import mutate_local
        result=mutate_local('operations');self.assertGreater(result['mutations'],60);self.assertEqual(result['failures'],[])

    def test_draft_mutations(self):
        from snapshot_mutation_support import mutate_local
        result=mutate_local('drafts');self.assertGreater(result['mutations'],5);self.assertEqual(result['failures'],[])
