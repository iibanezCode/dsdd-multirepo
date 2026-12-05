"""Validate shapes of persisted data read by snapshot boundaries."""
from .errors import Invalid


def expect(value, kind, path, *, nonempty=False):
    if not isinstance(value, kind) or (kind is int and type(value) is not int) or (nonempty and not value):
        raise Invalid(f'{path}: expected {getattr(kind, "__name__", str(kind))}, got {type(value).__name__}')
    return value


def field(data, key, kind, path, *, default=None, required=False, nonempty=False):
    if key not in data and not required:
        return default
    return expect(data.get(key), kind, f'{path}.{key}', nonempty=nonempty)


def strings(value, path):
    for i, item in enumerate(expect(value, list, path)):
        expect(item, str, f'{path}[{i}]')


def proposal(data):
    path='propose.yaml'; expect(data, dict, path)
    field(data,'state',str,path,required=True); field(data,'base',str,path,required=True,nonempty=True)
    for k in ('title','opened'): field(data,k,str,path,required=True)
    for i,task in enumerate(field(data,'tasks',list,path,required=True)):
        q=f'{path}.tasks[{i}]'; expect(task,dict,q)
        for k in ('id','repo','title'): field(task,k,str,q,required=True,nonempty=True)
        field(task,'priority',int,q,default=0)
        for k in ('depends_on','cases'): strings(task.get(k,[]),f'{q}.{k}')
        if 'state' in task and task['state'] not in ('active','cancelled'): raise Invalid(f'{q}.state: invalid state')
    for key, entry in field(data,'contracts',dict,path,default={}).items():
        q=f'{path}.contracts.{key}';expect(entry,dict,q)
        for k in ('path','sha256','revision'): field(entry,k,str,q,required=True,nonempty=True)
    for k in ('decisions','points'):
        for i,entry in enumerate(field(data,k,list,path,default=[])):
            q=f'{path}.{k}[{i}]';expect(entry,dict,q)
            if k=='decisions':
                for name in ('finding','decision'): field(entry,name,str,q,required=True)
            else:
                for name in ('case','id','mode','platform','steps','expected'):
                    field(entry,name,str,q,required=True)
                strings(entry.get('participants',[]),f'{q}.participants')
                for j,link in enumerate(field(entry,'tests',list,q,default=[])):
                    linkpath=f'{q}.tests[{j}]';expect(link,dict,linkpath)
                    for name in ('repo','suite','classname','name'): field(link,name,str,linkpath,required=True)
                if entry.get('contract') is not None: expect(entry['contract'],str,f'{q}.contract')
    if 'review' in data: expect(data['review'],dict,f'{path}.review')
    if 'sprints' in data:
        for i,sprint in enumerate(field(data,'sprints',list,path)):
            q=f'{path}.sprints[{i}]';expect(sprint,dict,q);field(sprint,'id',str,q,required=True)
            for j,item in enumerate(field(sprint,'tasks',list,q,required=True)):
                x=f'{q}.tasks[{j}]';expect(item,dict,x)
                for k in ('task','repo'): field(item,k,str,x,required=True)


def release(data):
    p='release.yaml';expect(data,dict,p);field(data,'state',str,p,required=True)
    selected=data.get('proposals',{});expect(selected,(dict,list),f'{p}.proposals')
    for key in selected: expect(key,str,f'{p}.proposals')


def plan(data):
    p='plan.yaml';expect(data,dict,p);field(data,'state',str,p,required=True,nonempty=True)
    for i,item in enumerate(field(data,'phases',list,p,default=[])):
        q=f'{p}.phases[{i}]';expect(item,dict,q);field(item,'id',str,q,required=True,nonempty=True)
    strings(data.get('completed_phases',[]),f'{p}.completed_phases')


def findings(data):
    p='findings.yaml';expect(data,dict,p)
    for i,item in enumerate(field(data,'findings',list,p,required=True)):
        q=f'{p}.findings[{i}]';expect(item,dict,q)
        for k in ('id','summary'): field(item,k,str,q,required=True)
        if 'blocks' in item and type(item['blocks']) is not bool: raise Invalid(f'{q}.blocks: expected boolean')
        if item.get('phase') is not None: expect(item['phase'],str,f'{q}.phase')
        for k in ('repo','task'):
            if k in item: field(item,k,str,q)
        for j,pair in enumerate(field(item,'affected',list,q,default=[])):
            if not isinstance(pair,list) or len(pair)!=2 or not all(isinstance(x,str) for x in pair): raise Invalid(f'{q}.affected[{j}]: expected task/repo pair')
