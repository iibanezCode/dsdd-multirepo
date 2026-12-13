"""Read derived snapshot sources without mutating product or local state."""
from contextlib import redirect_stderr
from datetime import datetime, timezone
from io import StringIO
import json
from pathlib import Path
import shlex

from . import git, proposals, tasks, queries, snapshot_shapes as shapes, snapshot_state
from .errors import DSDDError, Invalid
from .publish import read_mapping
from .storage import orphaned


def _finding_inputs(product, proposal):
    for (task, repo), _ in proposal.tasks.items():
        repository=product.resolve_repo(repo)
        refs=[repository.head(),git.resolve(repository.path,proposals.task_ref(proposal.id,task),required=False)]
        for prefix in ('findings','snapshots'):
            refs.extend(git.refs(repository.path,f'refs/dsdd/{prefix}/{proposal.id}/{task}/{repo}/').values())
        name=f'{proposals.task_prefix(proposal.id,task)}/findings.yaml'
        for sha in dict.fromkeys(filter(None,refs)):
            shapes.findings(read_mapping(repository.path,sha,name,{'findings':[]}))


def enrich(product, store, result, loaded, delivered, head, report):
    if result['proposals'] is None:
        result['findings']=None
        return
    result['findings']=[]
    rows={row['key']:row for row in result['tasks']}
    for row in rows.values():
        row.update(plan_status='none',phase_findings=None,operations=None)
    for item in result['proposals']:
        if item['status']!='ok':
            item['findings_status']='error'
            report('findings-unreadable','findings','findings/'+item['id'],Invalid('Proposal is unavailable'))
            continue
        proposal=loaded[item['id']]; affected=[r for r in rows.values() if r['proposal']==proposal.id]
        for row in affected:
            if row['status']=='error': row['plan_status']='error';continue
            if row['state'] in ('pending','cancelled'): continue
            repo=product.resolve_repo(row['repo']); sha=row['commit']
            try:
                plan=read_mapping(repo.path,sha,tasks.record_path(proposal.id,row['id'])) if sha else None
                if plan is None and row['state']=='planning': continue
                if plan is None: raise Invalid('plan.yaml: expected plan')
                shapes.plan(plan)
                phases=[p['id'] for p in plan.get('phases',[])];done=plan.get('completed_phases',[]);pending=[p for p in phases if p not in done]
                row['plan_status']='ok';row['phases']={'total':len(phases),'completed':[p for p in phases if p in done],'pending':pending,'blocked_by':{},'current':pending[0] if row['state']=='implementing' and len(pending)==1 else None}
            except (DSDDError,OSError,UnicodeError) as exc:
                row['plan_status']='error';report('plan-unreadable','plans','task/'+row['key'],exc)
        try:
            try: found=proposals.findings(product,proposal)
            except (KeyError, TypeError, AttributeError, ValueError, IndexError):
                _finding_inputs(product,proposal)
                raise
            shapes.findings({'findings':list(found.values())})
            item['findings_status']='ok'
        except (DSDDError,OSError,UnicodeError) as exc:
            item['findings_status']='error';item['error']=report('findings-unreadable','findings','findings/'+proposal.id,exc)
            for row in affected:
                if row['phases'] is not None:
                    row['phases']['blocked_by']=None
            continue
        resolved={d.get('finding') for d in proposal.data.get('decisions',[]) if d.get('decision') not in ('deferred','postponed')}
        findings=[v for k,v in found.items() if k not in resolved]
        for f in findings:
            entries=[]
            for task,repo in f.get('affected',[]):
                key=f'{proposal.id}/{task}/{repo}'; target=rows.get(key); phase=f.get('phase'); phases=(target or {}).get('phases')
                accredited=target is not None; phase_ok=bool(phase and phases and phase in phases['completed']+phases['pending'])
                entries.append({'task':task,'repo':repo,'accredited':accredited,'phase_accredited':phase_ok})
                if phase_ok and f.get('blocks'):
                    phases['blocked_by'].setdefault(phase,[]).append(f['id'])
            result['findings'].append({'id':f['id'],'proposal':proposal.id,'summary':f['summary'],'blocking':bool(f.get('blocks')),'phase':f.get('phase'),'repo':f.get('repo', ''),'task':f.get('task',''),'affected':entries})
        for row in affected:
            if row['status']=='error':continue
            row['phase_findings']=[f['id'] for f in findings if f.get('blocks') and f.get('phase') and [row['id'],row['repo']] in f.get('affected',[]) and row['phases'] and f['phase'] in row['phases']['completed']+row['phases']['pending']]
            reasons=[]
            if row['state'] not in ('integrated','cancelled'):
                unknown=False
                definition=proposal.tasks[row['id'],row['repo']]
                for need in definition.get('depends_on',[]):
                    dep=rows.get(f'{proposal.id}/{need}/{row["repo"]}')
                    if dep is None or dep['state'] is None: unknown=True; continue
                    if dep['state'] not in ('implemented','integrated'):
                        msg=f'{need} must be implemented in {row["repo"]}';reasons.append({'kind':'dependency','ref':need,'message':msg,'short':msg.splitlines()[0][:140]})
                for f in findings:
                    if f.get('blocks') and not f.get('phase') and [row['id'],row['repo']] in f.get('affected',[]):
                        msg=f'{f["id"]}: {f["summary"]}';reasons.append({'kind':'finding','ref':f['id'],'message':msg,'short':msg.splitlines()[0][:140]})
                if unknown: continue
            row['blockers']=reasons;row['blockers_incomplete']=False;row['action_unknown']=False
            mapping={'pending':'plan','planning':'plan','draft':'plan','planned':'implement','implementing':'implement','implemented':'integrate'}
            if not reasons and row['state'] in mapping:
                row['action']=queries.action(mapping[row['state']],proposal.id,row['id'],row['repo'],reason=f'{row["id"]} is {row["state"]} in {row["repo"]}')
    _operations(product,store,result,rows,report)
    _drafts(product,store,result,delivered,head,report)


def _files(folder):
    try: return sorted((p for p in folder.iterdir() if p.name.endswith('.json')),key=lambda p:p.name)
    except FileNotFoundError: return []


def _operations(product,store,result,rows,report):
    from .cli import _parser
    result['operations']=[]
    if store is None:
        for row in rows.values(): row['operations']=[]
        return
    try: paths=_files(store.path/'operations')
    except OSError as exc:
        report('state-dir-unreadable','operations','state-dir',exc);result['operations']=None;return
    now=datetime.fromisoformat(result['generated_at']); complete=True
    for path in paths:
        try:
            data=json.loads(snapshot_state.read_text(path));shapes.expect(data,dict,path.name)
            for k in ('id','command','updated','state'): shapes.field(data,k,str,path.name,required=True,nonempty=True)
            shapes.strings(data.get('args'),f'{path.name}.args')
            if 'product' not in data: raise Invalid(f'{path.name}.product: required')
            if data['product'] is not None: shapes.expect(data['product'],str,f'{path.name}.product')
            for k in ('blocker',):
                if data.get(k) is not None: shapes.expect(data[k],str,f'{path.name}.{k}')
            if data.get('pending') is not None:
                shapes.expect(data['pending'],dict,f'{path.name}.pending')
                if data['pending'].get('question') is not None: shapes.expect(data['pending']['question'],str,f'{path.name}.pending.question')
            try:
                updated=datetime.fromisoformat(data['updated'].replace('Z','+00:00'))
                if updated.utcoffset() is None: raise ValueError('missing timezone')
            except ValueError as exc: raise Invalid(f'{path.name}.updated: invalid timestamp') from exc
            if data.get('product') != str(product.root) or data['state'] in {'complete','superseded'}: continue
            line=None;task=None
            key=data.get('task') if isinstance(data.get('task'),str) else None
            try:
                with redirect_stderr(StringIO()): parsed=_parser().parse_args(data['args'])
                if parsed.command==data['command']:
                    positionals=[str(getattr(parsed,k)) for k in ('proposal','task','repo') if getattr(parsed,k,None) is not None]
                    line=shlex.join([data['command'],*positionals])
                    if key is None and data['command'] in ('plan','implement','finding','integrate') and len(positionals)==3:
                        key='/'.join(positionals)
            except SystemExit: pass
            if key in rows: task={'key':key,'accredited':True}
            pending=data.get('pending');reason=data.get('blocker') or ((pending or {}).get('question'))
            state=data['state'];orphan=orphaned(store.path,data,at=now);kind='question' if pending else 'role' if state=='waiting-role' else 'blocked' if state=='blocked' else 'interrupted' if state=='interrupted' or orphan else 'running'
            result['operations'].append({'id':data['id'],'subcommand':data['command'],'line':line,'state':state,'kind':kind,'updated_at':data['updated'],'age_s':int((now-updated).total_seconds()),'task':task,'reason':reason,'short':reason.splitlines()[0][:140] if reason else None,'pending':pending})
        except (json.JSONDecodeError,DSDDError,OSError,UnicodeError) as exc:
            complete=False;report('operation-unreadable','operations','operation/'+path.name,Invalid(f'{path.name}: may belong to another product: {exc}') if not isinstance(exc,OSError) else exc)
    result['operations'].sort(key=lambda op:op['id']);result['operations'].sort(key=lambda op:datetime.fromisoformat(op['updated_at'].replace('Z','+00:00')),reverse=True)
    for row in rows.values(): row['operations']=([op['id'] for op in result['operations'] if op['task'] and op['task']['key']==row['key']] if complete else None)


def _drafts(product,store,result,delivered,head,report):
    result['opening']=[]
    if store is None:return
    try: paths=_files(store.path/'drafts'/product.key)
    except OSError as exc:
        report('state-dir-unreadable','drafts','state-dir',exc);result['opening']=None;return
    frozen={p['id'] for p in result['proposals']}
    for path in paths:
        ref=path.stem
        if ref in frozen or ref in delivered:continue
        try:
            data=json.loads(snapshot_state.read_text(path));shapes.expect(data,dict,path.name);agreement=shapes.field(data,'agreement',dict,path.name,required=True);title=shapes.field(agreement,'title',str,path.name+'.agreement',required=True)
            result['opening'].append({'ref':ref,'status':'ok','title':title,'updated_at':datetime.fromtimestamp(path.stat().st_mtime,timezone.utc).isoformat()})
        except (json.JSONDecodeError,DSDDError,OSError,UnicodeError) as exc:
            error=report('draft-unreadable','drafts','draft/'+ref,Invalid(f'{path.name}: {exc}') if not isinstance(exc,OSError) else exc)
            result['opening'].append({'ref':ref,'status':'error','error':error})
