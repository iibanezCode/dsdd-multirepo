"""Experimental read-only snapshot of product progress (not a coherent view)."""

from datetime import date, datetime, timezone
import hashlib
from pathlib import Path
import re
import time

from . import git, proposals, tasks, version
from .errors import Blocked, DSDDError, Invalid
from .publish import read_mapping


def _error(code, component, scope, exc):
    message = str(exc)
    if len(message) > 2000:
        message = message[:1989] + '…[truncado]'
    return {'code': code, 'component': component, 'scope': scope, 'message': message,
            'retryable': isinstance(exc, (OSError, Blocked)) and not isinstance(exc, Invalid)}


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
        data = path.readlink().as_posix().encode() if path.is_symlink() else path.read_bytes()
        h.update(len(data).to_bytes(8, 'big')); h.update(data)
    return {**current, 'commit': commit, 'dirty_hash': h.hexdigest()}


def run(product):
    start = time.monotonic()
    components = {name: {'status': 'ok' if name in ('product', 'proposals', 'tasks', 'sprints') else 'not-implemented', 'errors': []}
                  for name in ('product', 'proposals', 'tasks', 'sprints', 'plans', 'findings', 'operations', 'drafts')}
    result = {'schema': {'name': 'dsdd.snapshot', 'version': 0, 'experimental': True},
              'generated_at': datetime.now(timezone.utc).isoformat(), 'duration_ms': 0,
              'harness': _harness(), 'product': {'name': product.name, 'root': str(product.root),
              'docs_repo': product.docs.name, 'actor': product.actor,
              'repos': [name for name in product.repos if name != product.docs.name]},
              'consistency': {'checked': False}, 'components': components, 'proposals': [], 'tasks': [],
              'findings': None, 'operations': None, 'opening': None}
    def report(code, component, scope, exc):
        error = _error(code, component, scope, exc)
        components[component]['status'] = 'error'; components[component]['errors'].append(error)
        return error
    head = product.docs.head()
    try:
        release_paths = git.files(product.root, head, 'release')
    except (DSDDError, OSError, UnicodeError) as exc:
        report('release-unreadable', 'proposals', 'release/unknown', exc)
        result['proposals'] = result['tasks'] = None
        result['duration_ms'] = int((time.monotonic()-start)*1000)
        return result
    for path in release_paths:
        if re.fullmatch(r'release/[^/]+/release\.yaml', path):
            try:
                record = read_mapping(product.root, head, path, {})
                if record.get('state') == 'delivered':
                    result.setdefault('_delivered', set()).update(record.get('proposals', {}))
            except (DSDDError, OSError, UnicodeError) as exc:
                report('release-unreadable', 'proposals', 'release/' + path.split('/')[1], exc)
                result['proposals'] = result['tasks'] = None
                result.pop('_delivered', None); result['duration_ms'] = int((time.monotonic()-start)*1000)
                return result
    delivered = result.pop('_delivered', set())
    try:
        names = [path.split('/')[1] for path in git.files(product.root, head, 'propose')
                 if re.fullmatch(r'propose/[a-z0-9][a-z0-9-]*/propose\.yaml', path)]
    except (DSDDError, OSError, UnicodeError) as exc:
        report('proposal-list-unreadable', 'proposals', 'product', exc)
        result['proposals'] = result['tasks'] = None
        result['duration_ms'] = int((time.monotonic()-start)*1000)
        return result
    loaded = []
    for ref in names:
        if ref in delivered: continue
        try:
            proposal = proposals.frozen(product, ref, at=head)
            opened = proposal.data.get('opened')
            try:
                if not isinstance(opened, str): raise ValueError('missing opened date')
                if date.fromisoformat(opened).isoformat() != opened: raise ValueError('invalid opened date')
                sort_key = (0, opened, ref)
            except ValueError:
                report('proposal-invalid-opened', 'proposals', 'proposal/'+ref, Invalid('Missing or invalid opened date'))
                sort_key = (1, '', ref)
            loaded.append((sort_key, proposal, None))
        except (DSDDError, OSError, UnicodeError) as exc:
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
                row['state'], row['commit'] = tasks.task_status(product, proposal, tid, product.resolve_repo(repo))
            except (DSDDError, OSError, UnicodeError) as exc:
                row['status'] = 'error'; row['error'] = report('task-state-unreadable', 'tasks', 'task/'+key, exc)
            states[tid, repo] = row['state']; result['tasks'].append(row)
        sprints = []
        for group in groups:
            members = [states[key] for key in group['tasks']]; cancelled = members.count('cancelled'); unknown = None in members
            sprints.append({'id': group['id'], 'implicit': proposal.data.get('sprints') is None,
                            'integrated': None if unknown else members.count('integrated'), 'total': len(members),
                            'cancelled': cancelled, 'ready_to_test': None if unknown else bool(members) and all(s == 'integrated' for s in members),
                            'note': f'{cancelled} cancelada(s): DSDD no la cuenta como integrada' if cancelled else None})
        result['proposals'].append({'id': proposal.id, 'status': 'ok', 'title': proposal.data['title'],
                                    'opened': proposal.data.get('opened') if isinstance(proposal.data.get('opened'), str) else None, 'revision': proposal.revision, 'sprints': sprints})
    result['duration_ms'] = int((time.monotonic()-start)*1000)
    return result
