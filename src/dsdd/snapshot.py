"""Experimental read-only snapshot of product progress (not a coherent view)."""

from datetime import date, datetime, timezone
import hashlib
from pathlib import Path
import re
import time

from . import git, proposals, tasks, version, snapshot_shapes as shapes
from .errors import Blocked, DSDDError, Invalid
from .publish import read_mapping
from .snapshot_consistency import UnpinnedRead


def _error(code, component, scope, exc):
    message = str(exc)
    if len(message) > 2000:
        message = message[:1989] + '…[truncado]'
    return {'code': code, 'component': component, 'scope': scope, 'message': message,
            'retryable': isinstance(exc, (OSError, Blocked)) and not isinstance(exc, Invalid)}


def _validate_proposal_shape(proposal):
    data = proposal.data
    if not isinstance(data.get('title'), str) or not isinstance(data.get('tasks'), list):
        raise Invalid('Proposal title or task list is invalid')
    for task in data['tasks']:
        if (not isinstance(task, dict) or any(not isinstance(task.get(k), str) for k in ('id', 'repo', 'title'))
                or type(task.get('priority', 0)) is not int or not isinstance(task.get('depends_on', []), list)
                or any(not isinstance(dep, str) for dep in task.get('depends_on', []))):
            raise Invalid('Proposal task shape is invalid')


def _harness():
    root = version.checkout()
    try:
        canonical = git.root(root)
        if not canonical.samefile(root):
            raise Invalid('Not a checkout root')
    except Invalid:
        return {**version.current(), 'commit': None, 'dirty_hash': None}
    root = canonical
    current = version.current(root)
    commit = git.resolve(root, 'HEAD')
    h = hashlib.sha256()
    h.update(git.run(root, 'diff', '--cached', '--binary', '--no-ext-diff', '--no-textconv', 'HEAD', '--').stdout)
    h.update(git.run(root, 'diff', '--binary', '--no-ext-diff', '--no-textconv', '--').stdout)
    names = git.run(root, 'ls-files', '--others', '--exclude-standard', '-z').stdout.split(b'\0')
    for raw in sorted(filter(None, names)):
        path = root / raw.decode('utf-8', errors='surrogateescape')
        h.update(len(raw).to_bytes(8, 'big')); h.update(raw)
        if path.is_symlink():
            data = path.readlink().as_posix().encode()
        elif path.is_dir():
            data = b'<directory>'  # untracked nested repository: listed by git as a directory
        else:
            data = path.read_bytes()
        h.update(len(data).to_bytes(8, 'big')); h.update(data)
    return {**current, 'commit': commit, 'dirty_hash': h.hexdigest()}


def _read_once(product, store, harness):
    start = time.monotonic()
    components = {name: {'status': 'ok', 'errors': []}
                  for name in ('product', 'proposals', 'tasks', 'sprints', 'plans', 'findings', 'operations', 'drafts')}
    result = {'schema': {'name': 'dsdd.snapshot', 'version': 0, 'experimental': True},
              'generated_at': datetime.now(timezone.utc).isoformat(), 'duration_ms': 0,
              'harness': harness, 'product': {'name': product.name, 'root': str(product.root),
              'docs_repo': product.docs.name, 'actor': product.actor,
              'repos': [name for name in product.repos if name != product.docs.name]},
              'consistency': {'checked': False}, 'components': components, 'proposals': [], 'tasks': [],
              'findings': [], 'operations': [], 'opening': []}
    def report(code, component, scope, exc):
        error = _error(code, component, scope, exc)
        components[component]['status'] = 'error'; components[component]['errors'].append(error)
        return error
    def unavailable():
        from .snapshot_derived import _operations
        result['proposals'] = result['tasks'] = result['findings'] = result['opening'] = None
        report('findings-unreadable', 'findings', 'product', Invalid('Proposals are unavailable'))
        report('draft-unreadable', 'drafts', 'product', Invalid('Proposal membership is unavailable'))
        _operations(product, store, result, {}, report)
        result['duration_ms'] = int((time.monotonic()-start)*1000)
        return result
    head = product.docs.head()
    try:
        release_paths = git.files(product.root, head, 'release')
    except (DSDDError, OSError, UnicodeError) as exc:
        report('release-unreadable', 'proposals', 'release/unknown', exc)
        return unavailable()
    for path in release_paths:
        if re.fullmatch(r'release/[^/]+/release\.yaml', path):
            try:
                record = read_mapping(product.root, head, path, {})
                shapes.release(record)
                if record.get('state') == 'delivered':
                    result.setdefault('_delivered', set()).update(record.get('proposals', {}))
            except (DSDDError, OSError, UnicodeError) as exc:
                report('release-unreadable', 'proposals', 'release/' + path.split('/')[1], exc)
                result.pop('_delivered', None)
                return unavailable()
    delivered = result.pop('_delivered', set())
    try:
        names = [path.split('/')[1] for path in git.files(product.root, head, 'propose')
                 if re.fullmatch(r'propose/[a-z0-9][a-z0-9-]*/propose\.yaml', path)]
    except (DSDDError, OSError, UnicodeError) as exc:
        report('proposal-list-unreadable', 'proposals', 'product', exc)
        return unavailable()
    loaded = []
    for ref in names:
        if ref in delivered: continue
        try:
            proposal = proposals.frozen(product, ref, at=head)
            shapes.proposal(proposal.data)
            _validate_proposal_shape(proposal)
            opened = proposal.data.get('opened')
            try:
                if not isinstance(opened, str): raise ValueError('missing opened date')
                if date.fromisoformat(opened).isoformat() != opened: raise ValueError('invalid opened date')
                sort_key = (0, opened, ref)
            except ValueError:
                report('proposal-invalid-opened', 'proposals', 'proposal/'+ref, Invalid('Missing or invalid opened date'))
                sort_key = (1, '', ref)
            loaded.append((sort_key, proposal, None))
        except (KeyError, TypeError, AttributeError, ValueError, IndexError):
            try:
                shapes.proposal(read_mapping(product.root, head, f'propose/{ref}/propose.yaml'))
            except Invalid as exc:
                error = report('proposal-unreadable', 'proposals', 'proposal/'+ref, exc)
                loaded.append(((1, '', ref), None, {'id': ref, 'status': 'error', 'error': error}))
            else:
                raise
        except UnpinnedRead as exc:
            error = report('proposal-unreadable', 'proposals', 'proposal/'+ref, Invalid(f'Proposal reads an unpinned revision: {exc}'))
            loaded.append(((1, '', ref), None, {'id': ref, 'status': 'error', 'error': error}))
        except (DSDDError, OSError, UnicodeError) as exc:
            if isinstance(exc, (Blocked, Invalid)):
                try:
                    shapes.proposal(read_mapping(product.root, head, f'propose/{ref}/propose.yaml'))
                except Invalid as invalid:
                    exc = invalid
                except (DSDDError, OSError, UnicodeError):
                    pass
            error = report('proposal-unreadable', 'proposals', 'proposal/'+ref, exc)
            loaded.append(((1, '', ref), None, {'id': ref, 'status': 'error', 'error': error}))
    for _, proposal, broken in sorted(loaded, key=lambda x:x[0]):
        if broken:
            result['proposals'].append(broken); continue
        try:
            groups = proposals.sprint_groups(proposal.data, proposal.tasks)
        except (DSDDError, OSError, UnicodeError) as exc:
            error = report('proposal-unreadable', 'proposals', 'proposal/'+proposal.id, exc)
            result['proposals'].append({'id': proposal.id, 'status': 'error', 'error': error})
            continue
        membership = {(tid, repo): group['id'] for group in groups for tid, repo in group['tasks']}
        states = {}
        for definition in sorted(proposal.tasks.values(), key=lambda task:-task.get('priority', 0)):
            tid, repo = definition['id'], definition['repo']; key = f'{proposal.id}/{tid}/{repo}'
            row = {'key': key, 'proposal': proposal.id, 'id': tid, 'repo': repo, 'title': definition['title'],
                   'status': 'ok', 'state': None, 'commit': None, 'priority': definition.get('priority', 0),
                   'depends_on': definition.get('depends_on', []), 'sprint': membership[tid, repo],
                   'blockers': None, 'blockers_incomplete': True, 'action': None, 'action_unknown': True, 'phases': None}
            try:
                repository = product.resolve_repo(repo)
                row['state'], row['commit'] = tasks.task_status(product, proposal, tid, repository)
                if row['state'] == 'planning' and row['commit'] is not None:
                    plan = tasks.record_path(proposal.id, tid)
                    if plan in git.files(repository.path, row['commit'], plan):
                        raise Invalid('Task plan has no state')
                if row['state'] not in {'pending', 'planning', 'draft', 'planned', 'implementing', 'implemented', 'integrated', 'cancelled'}:
                    raise Invalid(f'Unknown task state: {row["state"]}')
            except (KeyError, TypeError, AttributeError, ValueError, IndexError):
                try:
                    branch_head = git.resolve(repository.path, proposals.task_ref(proposal.id, tid), required=False)
                    for sha in (branch_head, repository.head()):
                        record = tasks.state_at(proposal, repository, tid, sha)
                        if record is not None:
                            shapes.plan(record)
                except Invalid as exc:
                    row['state'] = row['commit'] = None
                    row['status'] = 'error'; row['error'] = report('task-state-unreadable', 'tasks', 'task/'+key, exc)
                else:
                    raise
            except (DSDDError, OSError, UnicodeError) as exc:
                row['state'] = row['commit'] = None
                row['status'] = 'error'; row['error'] = report('task-state-unreadable', 'tasks', 'task/'+key, exc)
            states[tid, repo] = row['state']; result['tasks'].append(row)
        sprints = []
        for group in groups:
            members = [states[key] for key in group['tasks']]; cancelled = members.count('cancelled'); unknown = None in members
            sprints.append({'id': group['id'], 'implicit': proposal.data.get('sprints') is None,
                            'integrated': None if unknown else members.count('integrated'), 'total': len(members),
                            'cancelled': cancelled, 'ready_to_test': None if unknown else bool(members) and all(s == 'integrated' for s in members),
                            'note': ('1 cancelada: DSDD no la cuenta como integrada' if cancelled == 1 else f'{cancelled} canceladas: DSDD no las cuenta como integradas') if cancelled else None})
        result['proposals'].append({'id': proposal.id, 'status': 'ok', 'title': proposal.data['title'],
                                    'opened': proposal.data.get('opened') if isinstance(proposal.data.get('opened'), str) else None, 'revision': proposal.revision, 'sprints': sprints})
    from .snapshot_derived import enrich
    enrich(product, store, result, {p.id:p for _, p, _ in loaded if p is not None}, delivered, head, report)
    result['duration_ms'] = int((time.monotonic()-start)*1000)
    return result


def run(product, store=None, *, attempts=3, budget=30, consistency=True):
    from .snapshot_consistency import Reader, CycleTimeout
    start=time.monotonic();reader=Reader(product,store,start+budget)
    try:
        # Harness discovery is outside pinned reads, but its Git processes share the deadline.
        original=git.run
        try:
            if consistency: git.run=reader.run
            harness=_harness()
        finally: git.run=original
        if not consistency:
            result=_read_once(product,store,harness)
            result['consistency']={'checked':True,'stable':True,'attempts':1,'attempt_ms':[0],'changed':[]}
            return result
        times=[]
        for number in range(attempts):
            begin=time.monotonic();before,table,branches=reader.fingerprint()
            with reader.pinned(table,branches): result=_read_once(product,store,harness)
            after,_,_=reader.fingerprint();times.append(int((time.monotonic()-begin)*1000))
            changed=sorted(k for k in before.keys() | after.keys() if before.get(k)!=after.get(k))
            result['consistency']={'checked':True,'stable':not changed,'attempts':len(times),'attempt_ms':times[:],'changed':changed}
            if not changed or number+1==attempts or time.monotonic()+times[-1]/1000>=reader.deadline:break
        result['duration_ms']=int((time.monotonic()-start)*1000)
        return result
    except CycleTimeout:
        return {'error':'snapshot cycle timed out','exit_code':5,'code':'cycle-timeout','retryable':True}
