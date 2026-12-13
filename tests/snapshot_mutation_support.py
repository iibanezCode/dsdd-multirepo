"""Exercise real F2 readers with mutations of synthetic persisted records."""
def mutate_proposal():
    import copy,json,subprocess
    from pathlib import Path
    from types import SimpleNamespace
    from unittest import mock
    from dsdd import snapshot, proposals, tasks, git
    from dsdd.errors import Invalid
    from dsdd.storage import yaml_data
    from snapshot_schema_support import validate
    root=Path('/tmp/snapshot-fixture/docs'); original={'title': 'alpha proposal', 'objective': 'Fixture coverage', 'new_spec_modules': {'ALPHA': 'Alpha'}, 'tasks': [{'id': 'T01', 'title': 'ALPHA task 1', 'repo': 'server', 'cases': ['ALPHA-001']}, {'id': 'T02', 'title': 'ALPHA task 2', 'repo': 'client', 'cases': ['ALPHA-001']}, {'id': 'T03', 'title': 'ALPHA task 3', 'repo': 'server', 'cases': ['ALPHA-001']}, {'id': 'T04', 'title': 'ALPHA task 4', 'repo': 'client', 'cases': ['ALPHA-001']}], 'points': [{'case': 'ALPHA-001', 'id': 'api', 'mode': 'automated', 'platform': 'API', 'steps': 'request', 'expected': 'ready', 'participants': ['server'], 'tests': [{'repo': 'server', 'suite': 'default', 'classname': 'Service', 'name': 'test_ALPHA_001'}]}, {'case': 'ALPHA-001', 'id': 'device', 'mode': 'automated', 'platform': 'Device', 'steps': 'open', 'expected': 'ready', 'participants': ['client'], 'tests': [{'repo': 'client', 'suite': 'default', 'classname': 'Service', 'name': 'test_ALPHA_001'}]}], 'opened': '2026-12-05', 'schema': 1, 'state': 'frozen', 'base': 'de49b3da035db52c9ddaecdfaf7bb1bce03c28a8', 'approved_by': 'Release owner'}; schema=json.loads((Path(__file__).resolve().parents[1]/'reference/snapshot-schema.json').read_text()); sha='a'*40
    repos={name:SimpleNamespace(name=name,path=root,head=lambda:sha) for name in ('server','client','docs')}
    def resolve(name):
     if name not in repos:raise Invalid('unknown repo')
     return repos[name]
    product=SimpleNamespace(name='fixture',root=root,docs=repos['docs'],actor='Owner',repos=repos,resolve_repo=resolve)
    def paths(value,pre=()):
     if isinstance(value,dict):
      for k,v in value.items():yield pre+(k,),v;yield from paths(v,pre+(k,))
     elif isinstance(value,list):
      for i,v in enumerate(value):yield pre+(i,),v;yield from paths(v,pre+(i,))
    def setval(value,path,new):
     for k in path[:-1]:value=value[k]
     value[path[-1]]=copy.deepcopy(new)
    values=[None,0,'',[],{},True,'x'];out=[];total=0
    for path,old in paths(original):
     for new in values:
      if type(old)==type(new) and old==new:continue
      total+=1; data=copy.deepcopy(original);setval(data,path,new)
      try:
       git.clear_cache()
       with mock.patch.object(snapshot,'_harness',return_value={'version':'0','commit':None,'local_changes':False,'dirty_hash':None}),mock.patch.object(git,'files',side_effect=lambda root,head,folder: [] if folder=='release' or folder.endswith('spec-deltas') else ['propose/alpha/propose.yaml']),mock.patch.object(git,'run',return_value=SimpleNamespace(stdout=(sha+'\n').encode())),mock.patch.object(git,'resolve',return_value=sha),mock.patch.object(proposals,'read_mapping',return_value=data),mock.patch.object(snapshot,'read_mapping',return_value=data),mock.patch.object(proposals,'_change_set',return_value={}),mock.patch.object(tasks,'task_status',return_value=('pending',None)),mock.patch.object(proposals,'findings',return_value={}):
        value=snapshot.run(product, consistency=False);validate(value,schema)
        try:
         from dsdd import snapshot_shapes
         snapshot_shapes.proposal(data)
        except Invalid:
         errors=value['components']['proposals']['errors']
         if not errors or errors[0]['scope']!='proposal/alpha' or errors[0]['retryable']:
          raise AssertionError('malformed proposal not localized with non-retryable error')

      except Exception as exc:out.append({'path':'.'.join(map(str,path)),'value':new,'exception':type(exc).__name__,'message':str(exc)})
    return {'structure':'proposal','mutations':total,'failures':out}

def mutate_plan():
    import copy,json
    from pathlib import Path
    from types import SimpleNamespace
    from unittest import mock
    from dsdd import snapshot, snapshot_derived as derived,proposals,tasks,git
    from dsdd.storage import yaml_data
    from snapshot_schema_support import validate
    root=Path('/tmp/snapshot-fixture'); original={'phases': [{'id': 'skeleton', 'goal': 'Establish behavior', 'paths': ['service.py', 'run_tests.py']}], 'verification_parts': [{'case': 'ALPHA-001', 'mode': 'automated', 'tests': [{'repo': 'server', 'suite': 'default', 'classname': 'Service', 'name': 'test_ALPHA_001'}]}], 'evidence': [{'requirement': 'ALPHA-R01', 'path': 'service.py', 'line': 1, 'symbol': 'status'}], 'schema': 1, 'repo': 'server', 'task': 'T01', 'proposal': 'alpha', 'revision': '5763d81c16f890bda0e79670a09ace75e6a68d40', 'base': '1a912179283668f8e0c54ec6dec21229d5458e95', 'agreement': '0acaf08126b310eefcd41a769e57a1a71074344c6bc62d4b0405d00a3ce04910', 'task_definition': {'id': 'T01', 'title': 'ALPHA task 1', 'repo': 'server', 'cases': ['ALPHA-001']}, 'review': {}, 'state': 'planned', 'dependencies': {}, 'independent_review': {'examined': ['plan phases', 'proposal review', 'pinned code'], 'evidence': ['Inspected persisted-data candidates'], 'conclusion': 'No undeclared persisted-data changes.', 'data_changes': []}, 'phase_reviews': {'skeleton': {'fingerprint': '3c73c0070ca5e24fe46c8d75625ff13eb1b885f5c7925ac9f3c9618a482f5925', 'review': {'examined': ['plan phases', 'proposal review', 'pinned code'], 'evidence': ['Inspected persisted-data candidates'], 'conclusion': 'No undeclared persisted-data changes.', 'data_changes': []}}}, 'markdown_sha256': 'b4dea2c90fffa520e63f8ff06e9f1477dc66287331fafb4bf914a0058cee7433', 'completed_phases': []}; schema=json.loads((Path(__file__).resolve().parents[1]/'reference/snapshot-schema.json').read_text()); a='a'*40; b='b'*40
    repo=SimpleNamespace(name='server',path=root/'server',head=lambda:b);docs=SimpleNamespace(name='docs',head=lambda:a);product=SimpleNamespace(name='fixture',root=root/'docs',docs=docs,actor='Owner',repos={'docs':docs,'server':repo},resolve_repo=lambda name:repo);d={'state':'frozen','base':a,'title':'alpha','opened':'2026-01-01','tasks':[{'id':'T01','repo':'server','title':'one','priority':0,'depends_on':[]}]};p=SimpleNamespace(id='alpha',data=d,tasks={('T01','server'):d['tasks'][0]},revision=a)
    def paths(value,pre=()):
     if isinstance(value,dict):
      for k,v in value.items():yield pre+(k,),v;yield from paths(v,pre+(k,))
     elif isinstance(value,list):
      for i,v in enumerate(value):yield pre+(i,),v;yield from paths(v,pre+(i,))
    def setval(value,path,new):
     for k in path[:-1]:value=value[k]
     value[path[-1]]=copy.deepcopy(new)
    values=[None,0,'',[],{},True,'x'];out=[];total=0
    for path,old in paths(original):
     for new in values:
      if type(old)==type(new) and old==new:continue
      total+=1;data=copy.deepcopy(original);setval(data,path,new)
      try:
       def files(root,head,folder):return [] if folder=='release' else ['propose/alpha/propose.yaml'] if folder=='propose' else [folder]
       git.clear_cache()
       with mock.patch.object(snapshot,'_harness',return_value={'version':'0','commit':None,'local_changes':False,'dirty_hash':None}),mock.patch.object(git,'files',side_effect=files),mock.patch.object(git,'resolve',return_value=a),mock.patch.object(proposals,'frozen',return_value=p),mock.patch.object(tasks,'state_at',side_effect=lambda p,r,t,sha:data if sha==a else None),mock.patch.object(derived,'read_mapping',return_value=data),mock.patch.object(proposals,'findings',return_value={}):
        value=snapshot.run(product, consistency=False);validate(value,schema)
      except Exception as exc:out.append({'path':'.'.join(map(str,path)),'value':new,'exception':type(exc).__name__,'message':str(exc)})
    return {'structure':'plan','mutations':total,'failures':out}

def mutate_findings():
    import copy,json
    from pathlib import Path
    from types import SimpleNamespace
    from unittest import mock
    from dsdd import snapshot,snapshot_derived as derived,proposals,tasks,git
    from dsdd.storage import yaml_data
    from snapshot_schema_support import validate
    root=Path('/tmp/snapshot-fixture'); original={'findings': [{'id': 'server-T03-F6fdb90075c5a489fbde77986c8578535', 'summary': 'Fixture finding', 'evidence': 'fixture', 'repo': 'server', 'task': 'T03', 'source': '754e94947faaf26bef4057c05fe0b7c4e4116bfd', 'affected': [['T03', 'server']], 'blocks': True, 'actor': 'Release owner', 'phase': 'finish'}]}; schema=json.loads((Path(__file__).resolve().parents[1]/'reference/snapshot-schema.json').read_text()); a='a'*40
    repo=SimpleNamespace(name='server',path=root/'server',head=lambda:a);docs=SimpleNamespace(name='docs',head=lambda:a);product=SimpleNamespace(name='fixture',root=root/'docs',docs=docs,actor='Owner',repos={'docs':docs,'server':repo},resolve_repo=lambda name:repo);d={'state':'frozen','base':a,'title':'alpha','opened':'2026-01-01','tasks':[{'id':'T03','repo':'server','title':'one','priority':0,'depends_on':[]}]};p=SimpleNamespace(id='alpha',data=d,tasks={('T03','server'):d['tasks'][0]},revision=a)
    def paths(value,pre=()):
     if isinstance(value,dict):
      for k,v in value.items():yield pre+(k,),v;yield from paths(v,pre+(k,))
     elif isinstance(value,list):
      for i,v in enumerate(value):yield pre+(i,),v;yield from paths(v,pre+(i,))
    def setval(value,path,new):
     for k in path[:-1]:value=value[k]
     value[path[-1]]=copy.deepcopy(new)
    values=[None,0,'',[],{},True,'x'];out=[];total=0
    for path,old in paths(original):
     for new in values:
      if type(old)==type(new) and old==new:continue
      total+=1;data=copy.deepcopy(original);setval(data,path,new)
      try:
       git.clear_cache()
       with mock.patch.object(snapshot,'_harness',return_value={'version':'0','commit':None,'local_changes':False,'dirty_hash':None}),mock.patch.object(git,'files',side_effect=lambda root,head,folder: [] if folder=='release' else ['propose/alpha/propose.yaml']),mock.patch.object(git,'resolve',return_value=a),mock.patch.object(git,'refs',return_value={}),mock.patch.object(proposals,'frozen',return_value=p),mock.patch.object(tasks,'task_status',return_value=('pending',None)),mock.patch.object(proposals,'read_mapping',return_value=data),mock.patch.object(derived,'read_mapping',return_value=data):
        value=snapshot.run(product, consistency=False);validate(value,schema)
      except Exception as exc:out.append({'path':'.'.join(map(str,path)),'value':new,'exception':type(exc).__name__,'message':str(exc)})
    return {'structure':'findings','mutations':total,'failures':out}

def _paths(value, pre=()):
    if isinstance(value, dict):
        for key, child in value.items():
            yield pre+(key,), child
            yield from _paths(child, pre+(key,))
    elif isinstance(value, list):
        for key, child in enumerate(value):
            yield pre+(key,), child
            yield from _paths(child, pre+(key,))


def _mutants(value):
    import copy
    for path, old in _paths(value):
        for new in (None, 0, '', [], {}, True, 'x'):
            if type(old) == type(new) and old == new:
                continue
            item=copy.deepcopy(value); target=item
            for key in path[:-1]:target=target[key]
            target[path[-1]]=copy.deepcopy(new)
            yield path, new, item


def mutate_release():
    import json
    from pathlib import Path
    from types import SimpleNamespace
    from unittest import mock
    from dsdd import snapshot, git
    from snapshot_schema_support import validate
    sha='a'*40; root=Path('/tmp/snapshot-fixture');docs=SimpleNamespace(name='docs',head=lambda:sha)
    product=SimpleNamespace(name='fixture',root=root,docs=docs,actor='Owner',repos={'docs':docs})
    schema=json.loads((Path(__file__).resolve().parents[1]/'reference/snapshot-schema.json').read_text());data={'state':'delivered','proposals':{'alpha':{'revision':'a'*40}}};failures=[];total=0
    for path,new,value in _mutants(data):
        total+=1
        try:
            git.clear_cache()
            with mock.patch.object(snapshot,'_harness',return_value={'version':'0','commit':None,'local_changes':False,'dirty_hash':None}), mock.patch.object(git,'files',side_effect=lambda root,head,folder: ['release/r/release.yaml'] if folder=='release' else []),mock.patch.object(snapshot,'read_mapping',return_value=value):
                result=snapshot.run(product, consistency=False);validate(result,schema)
        except Exception as exc: failures.append({'path':path,'value':new,'exception':type(exc).__name__,'message':str(exc)})
    return {'structure':'release','mutations':total,'failures':failures}


def mutate_local(kind):
    import copy,json
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from types import SimpleNamespace
    from dsdd import snapshot_derived as derived
    from snapshot_schema_support import validate
    root=Path(__file__).resolve().parents[1];schema=json.loads((root/'reference/snapshot-schema.json').read_text());template=json.loads((root/'reference/snapshot-examples/valid/implicit.json').read_text());failures=[];total=0
    with TemporaryDirectory() as tmp:
        scratch=Path(tmp);product=SimpleNamespace(root=scratch/'product',key='test-key');store=SimpleNamespace(path=scratch)
        if kind=='operations':
            folder=scratch/'operations';data={'id':'one','command':'plan','args':['plan','alpha','T01','server'],'product':str(product.root),'updated':'2026-01-01T00:00:00+00:00','state':'blocked','pending':{'question':'hello'},'blocker':'blocked'}
        else:
            folder=scratch/'drafts'/product.key;data={'agreement':{'title':'Open'}}
        folder.mkdir(parents=True);file=folder/'one.json'
        for path,new,value in _mutants(data):
            total+=1;file.write_text(json.dumps(value));result=copy.deepcopy(template);result['generated_at']='2026-01-01T00:01:00+00:00';rows={r['key']:r for r in result['tasks']}
            def report(code,component,scope,exc):
                error={'code':code,'component':component,'scope':scope,'message':str(exc)[:2000],'retryable':False};result['components'][component]['status']='error';result['components'][component]['errors'].append(error);return error
            try:
                if kind=='operations':derived._operations(product,store,result,rows,report)
                else:derived._drafts(product,store,result,set(),None,report)
                validate(result,schema)
            except Exception as exc:failures.append({'path':path,'value':new,'exception':type(exc).__name__,'message':str(exc)})
    return {'structure':kind,'mutations':total,'failures':failures}
