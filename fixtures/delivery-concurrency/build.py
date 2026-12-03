#!/usr/bin/env python3
"""Build a synthetic, disposable concurrency fixture. Never points at real products."""
import argparse
import importlib.util
import json
import shutil
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
spec = importlib.util.spec_from_file_location('workflow_fixture_helpers', ROOT / 'tests/test_workflow.py')
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
from dsdd import git
from dsdd.storage import yaml_bytes

p = argparse.ArgumentParser()
p.add_argument('directory', type=Path, help='new empty directory outside this checkout')
a = p.parse_args()
home = a.directory.resolve()
temp_roots = [Path('/tmp').resolve(), Path(tempfile.gettempdir()).resolve()]
if not any(root in home.parents for root in temp_roots) or (home.exists() and any(home.iterdir())):
    p.error('directory must be empty and outside the harness checkout')
home.mkdir(parents=True, exist_ok=True)
f = mod.WorkflowTests('test_two_proposals_share_one_regression_attempt')
f.home, f.docs, f.server, f.client, f.state = home, home/'docs', home/'server', home/'client', home/'state'
f.calls = []
for repo in (f.docs, f.server, f.client):
    repo.mkdir()
    git.run(repo, 'init', '-b', 'main')
    git.run(repo, 'config', 'user.name', 'Synthetic Fixture')
    git.run(repo, 'config', 'user.email', 'fixture@example.test')
    (repo/'base.txt').write_text('Synthetic base\n')
    if repo != f.docs:
        (repo/'run_tests.py').write_text('''from pathlib import Path
from xml.etree import ElementTree as ET
root = ET.Element("testsuite")
contract = Path("contracts/health.txt")
if contract.exists():
    assert contract.read_text().strip() == "ready"
for path in sorted(Path(".").glob("case_*.py")):
    ns = {}
    exec(path.read_text(), ns)
    assert ns["works"]
    ET.SubElement(root, "testcase", classname="Fixture", name=path.stem)
ET.ElementTree(root).write("report.xml")
''')
    git.commit(repo, ['base.txt'] + (['run_tests.py'] if repo != f.docs else []), 'synthetic baseline')
suite = {'default': {'command': [sys.executable, 'run_tests.py'], 'junit': ['report.xml']}}
f.manifest = f.input('manifest.yaml', {'schema': 1, 'product': 'synthetic', 'docs': 'docs', 'actor': 'Synthetic owner', 'repos': [
    {'name':'docs', 'path':'.', 'integration':'main', 'stack':'python'},
    *[{'name':name, 'path':'../'+name, 'integration':'main', 'stack':'python', 'platform':platform, 'suites':suite} for name,platform in [('server','API'),('client','Device')]] ]})
f.cli('setup', '--manifest', f.manifest, '--confirm')
contract = f.docs/'contracts'/'health.txt'
contract.parent.mkdir(exist_ok=True)
contract.write_text('ready\n')
git.commit(f.docs, ['contracts/health.txt'], 'synthetic contract')
bases = {name: git.resolve(getattr(f,name), 'HEAD') for name in ('server','client')}
def handler(role, inputs, cwd):
    if role == 'implement':
        name = f"case_{inputs['proposal']}_{inputs['task'].lower()}"
        return {'status':'complete', 'summary':'Synthetic implementation', 'files':[{'path':name+'.py','content':'works = True\n'}], 'questions':[], 'findings':[]}
    return {'status':'complete', 'summary':'Synthetic plan verification', 'files':[], 'questions':[], 'findings':[]}
f.handler = handler
for ref, module in [('alpha','ALPHA'), ('beta','BETA')]:
    case = module+'-001'
    tasks = [{'id':'T01','repo':repo,'title':ref+' '+repo,'cases':[case]} for repo in ('server','client')]
    if ref == 'alpha':
        tasks.append({'id':'T02','repo':'server','title':'dependent server task','cases':[case], 'depends_on':['T01']})
    links = [{'repo':repo,'suite':'default','classname':'Fixture','name':f'case_{ref}_t01'} for repo in ('server','client')]
    points = [{'case':case,'id':'shared','mode':'automated','platform':'API','participants':['server','client'], 'contract':'health', 'tests':links,'steps':'Check both participants','expected':'Ready'}]
    if True:
        points.append({'case':case,'id':'manual','mode':'manual','platform':'Device','participants':['client'],'steps':'Inspect synthetic display','expected':'Ready'})
    agreement = f.input(ref+'.yaml', {'title':ref, 'objective':'Synthetic independent behavior', 'new_spec_modules':{module:ref}, 'tasks':tasks, 'contracts':{'health':{'path':'health.txt'}}, 'points':points})
    delta = f.input('delta_'+module+'.md', mod.SPEC.replace('CORE',module).replace('## 4. Functional requirements','## '+module))
    f.cli('propose',ref,'--file',agreement,'--delta',delta,'--freeze')
    for task in tasks:
        repo, tid = task['repo'], task['id']
        name = f'case_{ref}_{tid.lower()}'
        link = {'repo':repo,'suite':'default','classname':'Fixture','name':name}
        plan = f.input(f'{ref}-{repo}-{tid}.yaml', {'phases':[{'id':'work','goal':'Implement synthetic behavior','paths':[name+'.py']}], 'verification_parts':[{'case':case,'description':'Check local contribution','mode':'automated','tests':[link]}], 'evidence':[{'requirement':module+'-R01','path':name+'.py','line':1}]})
        f.cli('plan',ref,tid,repo,'--file',plan,'--close')
        f.cli('implement',ref,tid,repo)
    for task in tasks:
        repo, tid = task['repo'], task['id']
        approval = f.cli('integrate',ref,tid,repo,exit=3)['approval']
        f.cli('integrate',ref,tid,repo,'--approve',approval)
    if ref == 'alpha':
        alpha = {name:git.resolve(getattr(f,name),'HEAD') for name in bases}
        for name in bases:
            git.run(getattr(f,name),'reset','--hard',bases[name])
    else:
        beta = {name:git.resolve(getattr(f,name),'HEAD') for name in bases}
        for name in bases:
            repo_path = getattr(f,name)
            merged = git.run(repo_path,'merge','--no-ff','--no-edit',alpha[name],check=False)
            if merged.returncode:
                conflicts = git.text(git.run(repo_path,'diff','--name-only','--diff-filter=U')).splitlines()
                if conflicts != ['contracts.lock']:
                    raise RuntimeError(f'unexpected merge conflict: {conflicts}')
                git.run(repo_path,'checkout','--ours','--','contracts.lock')
                git.run(repo_path,'add','contracts.lock')
                git.run(repo_path,'commit','--no-edit')
candidates = {'alpha':alpha,'beta':beta}
# Clone the completed implementation state before preparing any delivery. These
# are separate stores over the same repositories, not shared delivery attempts.
for label in ('independent-alpha', 'independent-beta'):
    shutil.copytree(home/'state', home/('state-'+label))
for label, refs in [('shared', ('alpha','beta')), ('independent-alpha', ('alpha',)), ('independent-beta', ('beta',))]:
    f.state = home/('state' if label == 'shared' else 'state-'+label)
    for ref in refs:
        args = sum((['--candidate',name+'='+sha] for name,sha in candidates[ref].items()),[])
        preview = f.cli('deliver',ref+'-release','--propose',ref,*args,'--preview')
        # A missing manual result keeps this preparation from publishing.
        blocked = f.cli('deliver',ref+'-release','--propose',ref,*args,'--confirm',preview['confirmation_token'],exit=3)
        assert blocked['blockers'] == [ref.upper()+'-001/manual: pending'], blocked
        assert all(item['attempt'] for item in blocked['suites']), blocked
        (home/(label+'-'+ref+'-preview.json')).write_text(json.dumps(preview,indent=2)+'\n')
        (home/(label+'-'+ref+'-blocked.json')).write_text(json.dumps(blocked,indent=2)+'\n')
for ref in candidates:
    (home/(ref+'-manual.yaml')).write_bytes(yaml_bytes({'manual':[{'point':ref.upper()+'-001/manual','result':'passed','instance':'Synthetic display'}]}))
(home/'fixture.json').write_text(json.dumps({'specs':git.resolve(f.docs,'HEAD'),'bases':bases,'candidates':candidates,'integration_heads':{n:git.resolve(getattr(f,n),'HEAD') for n in bases}},indent=2)+'\n')
print((home/'fixture.json').read_text())
