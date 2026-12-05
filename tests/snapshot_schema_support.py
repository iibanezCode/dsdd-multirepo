"""Minimal JSON Schema subset used by the snapshot contract tests."""
from datetime import datetime, timedelta
import re

def validate(value, schema, root=None, path='$'):
    root = root or schema
    if '$ref' in schema:
        target=root
        for key in schema['$ref'].removeprefix('#/').split('/'): target=target[key]
        return validate(value,target,root,path)
    types={'object':dict,'array':list,'string':str,'integer':int,'boolean':bool,'null':type(None)}
    allowed=schema.get('type')
    if allowed:
        allowed=[allowed] if isinstance(allowed,str) else allowed
        if not any((type(value) is types[t] if t in ('integer','boolean') else isinstance(value,types[t])) for t in allowed): raise ValueError(path+': type')
    if 'const' in schema and (value != schema['const'] or type(value) is not type(schema['const'])): raise ValueError(path+': const')
    if 'enum' in schema and value not in schema['enum']: raise ValueError(path+': enum')
    if 'minimum' in schema and value < schema['minimum']: raise ValueError(path+': minimum')
    if 'maxLength' in schema and len(value) > schema['maxLength']: raise ValueError(path+': maxLength')
    if isinstance(value,str) and 'pattern' in schema and not re.search(schema['pattern'],value): raise ValueError(path+': pattern')
    if isinstance(value,str) and schema.get('format')=='date-time':
        try:
            parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
            if parsed.utcoffset()!=timedelta(0): raise ValueError('not UTC')
        except ValueError: raise ValueError(path+': date-time')
    if 'oneOf' in schema:
        matches=0
        for variant in schema['oneOf']:
            try: validate(value,variant,root,path); matches+=1
            except ValueError: pass
        if matches!=1: raise ValueError(path+': oneOf')
    if isinstance(value,dict):
        if schema.get('x-consistency-invariants'):
            if len(value.get('attempt_ms', [])) != value.get('attempts'): raise ValueError(path+': consistency count')
            if value.get('stable') is True and value.get('changed'): raise ValueError(path+': stable changed')
            if value.get('stable') is False and not value.get('changed'): raise ValueError(path+': unstable unchanged')
        if schema.get('x-f2-invariants'):
            if (value.get('blockers') is None) != value.get('blockers_incomplete'): raise ValueError(path+': blockers invariant')
            if value.get('action_unknown') and value.get('action') is not None: raise ValueError(path+': action invariant')
            if (value.get('phases') is not None) != (value.get('plan_status') == 'ok'): raise ValueError(path+': phases invariant')
            if value.get('status') == 'error' and (value.get('state') is not None or value.get('commit') is not None): raise ValueError(path+': error invariant')
        for k in schema.get('required',[]):
            if k not in value: raise ValueError(path+'.'+k+': required')
        for k,v in value.items():
            spec=schema.get('properties',{}).get(k,schema.get('additionalProperties',{}))
            if spec is False: raise ValueError(path+'.'+k+': additionalProperties')
            if isinstance(spec,dict): validate(v,spec,root,path+'.'+k)
    if isinstance(value,list):
        if 'minItems' in schema and len(value)<schema['minItems']: raise ValueError(path+': minItems')
        if 'maxItems' in schema and len(value)>schema['maxItems']: raise ValueError(path+': maxItems')
        if schema.get('x-uniqueBy'):
            if any(not isinstance(v,dict) or schema['x-uniqueBy'] not in v for v in value): raise ValueError(path+': missing key')
            keys=[v[schema['x-uniqueBy']] for v in value]
            if len(keys)!=len(set(keys)): raise ValueError(path+': duplicate key')
        if schema.get('x-identityBy'):
            for item in value:
                if all(key in item for key in schema['x-identityBy']):
                    parts=[item[k] for k in schema['x-identityBy']]
                    if not all(isinstance(part,str) for part in parts): raise ValueError(path+': identity type')
                    if item.get('key')!='/'.join(parts): raise ValueError(path+': identity')
        for item in value: validate(item,schema.get('items',{}),root,path+'[]')
