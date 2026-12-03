"""User-owned delivery matrix and immutable generated result snapshots.

The helper creates the editable file once and never rewrites it. A persistent
owner marker prevents independent state directories from silently diverging.
"""
from hashlib import sha256
from pathlib import Path
import json
import os
import stat
import uuid

from . import git
from .errors import Blocked, Invalid
from .points import mappings
from .storage import digest, inside, yaml_bytes, yaml_data


def _exclusive_write(path: Path, content: bytes) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    except FileExistsError:
        return False
    except OSError as error:
        raise Blocked(f'Cannot create matrix artifact {path}: {error}') from error
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
    except OSError as error:
        # Preserve a partial file for inspection; never silently replace it.
        raise Blocked(f'Cannot finish matrix artifact {path}; preserve and inspect it: {error}') from error
    return True


def _read(path: Path) -> bytes:
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
        with os.fdopen(fd, 'rb') as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode):
                raise Blocked(f'Matrix is not a regular file: {path}')
            content = stream.read()
            after = os.fstat(stream.fileno())
        if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
                after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise Blocked(f'Matrix changed while reading; preserve and retry: {path}')
        second_fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
        with os.fdopen(second_fd, 'rb') as second:
            after_open = os.fstat(second.fileno())
            if (after_open.st_dev, after_open.st_ino) != (before.st_dev, before.st_ino) or second.read() != content:
                raise Blocked(f'Matrix changed while reading; preserve and retry: {path}')
        return content
    except OSError as error:
        raise Blocked(f'Cannot safely read delivery matrix {path}: {error}') from error


def _shape(delivery):
    groups = {}
    for key, point in sorted(delivery.points.items()):
        entry = {'key': key, 'mode': point.mode, 'steps': point.steps,
                 'expected': point.expected, 'inclusion': delivery.reasons[key],
                 'tests': [{'repo': link.repo, 'suite': link.suite, 'classname': link.classname,
                            'name': link.name} for link in point.links]}
        if point.mode == 'manual':
            entry['manual'] = {'result': None, 'reason': None}
        groups.setdefault((point.case, point.platform), []).append(entry)
    return [{'case': case, 'platform': platform, 'points': entries}
            for (case, platform), entries in sorted(groups.items())]


def _context(delivery):
    points = [point for _, point in sorted(delivery.points.items())]
    participants = {repo for point in points for repo in point.participants}
    contracts = {point.contract for point in points if point.contract}
    candidates = getattr(delivery, 'candidates', {})
    available_contracts = getattr(delivery, 'contracts', {})
    if candidates and participants - candidates.keys():
        raise Blocked('Selected matrix participants are missing candidate commits')
    if contracts - available_contracts.keys():
        raise Blocked('Selected matrix contracts are unavailable')
    return {'points': mappings(points),
            'candidates': {repo: candidates[repo] for repo in sorted(participants) if repo in candidates},
            'contracts': {key: available_contracts[key] for key in sorted(contracts)},
            'suites': [list(key) for key in sorted(getattr(delivery, 'suites', {}))]}


def _validate_document(data, expected, target, release):
    if (set(data) != {'schema', 'release', 'results', 'rows', 'exceptions'}
            or data.get('schema') != 1 or data.get('release') != release
            or data.get('results') != 'results/'):
        raise Blocked(f'Existing matrix has an unexpected identity or schema: {target}')
    actual = data.get('rows')
    if not isinstance(actual, list) or len(actual) != len(expected):
        raise Blocked(f'Matrix selection changed; preserve and reconcile {target}')
    manual = []
    for row, baseline_row in zip(actual, expected):
        if (not isinstance(row, dict) or set(row) != {'case', 'platform', 'points'}
                or row.get('case') != baseline_row['case'] or row.get('platform') != baseline_row['platform']
                or not isinstance(row.get('points'), list) or len(row['points']) != len(baseline_row['points'])):
            raise Blocked(f'Matrix selection changed; preserve and reconcile {target}')
        for entry, original in zip(row['points'], baseline_row['points']):
            if not isinstance(entry, dict):
                raise Blocked(f'Invalid matrix point in {target}')
            immutable = {key: value for key, value in entry.items() if key != 'manual'}
            baseline = {key: value for key, value in original.items() if key != 'manual'}
            if immutable != baseline or ('manual' in entry) != ('manual' in original):
                raise Blocked(f'Matrix selection or automatic fields changed; preserve and reconcile {target}')
            if 'manual' in entry:
                value = entry['manual']
                if not isinstance(value, dict) or set(value) != {'result', 'reason'}:
                    raise Blocked(f'Invalid editable manual fields for {entry["key"]} in {target}')
                result, reason = value['result'], value['reason']
                if result is None:
                    if reason is not None:
                        raise Blocked(f'Reason without a result for {entry["key"]} in {target}')
                elif not isinstance(result, str) or result not in {'passed', 'failed', 'pending', 'blocked', 'omitted'}:
                    raise Blocked(f'Invalid manual result for {entry["key"]} in {target}')
                else:
                    if result in {'blocked', 'omitted'} and (not isinstance(reason, str) or not reason.strip()):
                        raise Blocked(f'Missing reason for {entry["key"]} in {target}')
                    if result not in {'blocked', 'omitted'} and reason is not None:
                        raise Blocked(f'Unexpected reason for {entry["key"]} in {target}')
                    manual.append({'point': entry['key'], 'result': result, **({'reason': reason} if reason else {})})
    exceptions = data.get('exceptions')
    if not isinstance(exceptions, list) or not all(isinstance(item, dict) for item in exceptions):
        raise Blocked(f'Invalid matrix exceptions in {target}')
    return manual, exceptions


def open_matrix(product, store, delivery, *, recover=None, reconcile=None):
    """Use a new immutable-generation file when the selected shape changes."""
    folder = inside(product.root, f'release/{delivery.id}')
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise Blocked(f'Cannot create delivery matrix directory {folder}: {error}') from error
    owner_path = git.common(product.root) / 'dsdd-matrix-owners' / (digest(delivery.id) + '.json')
    owner = {'product': str(product.root.resolve()), 'release': delivery.id, 'state': str(store.path)}
    content = (json.dumps(owner, sort_keys=True) + '\n').encode()
    if not _exclusive_write(owner_path, content) and _read(owner_path) != content:
        raise Blocked(f'Delivery matrix is owned by another state directory; inspect {owner_path}')
    namespace = f"{getattr(product, 'key', digest(str(product.root.resolve()))[:24])}-{delivery.id}"
    state_path = f'delivery/{namespace}/matrix-inputs.json'
    state = store.read(state_path, {'manual': {}, 'exceptions': None})
    if not isinstance(state, dict) or not isinstance(state.get('manual', {}), dict):
        raise Blocked(f'Invalid matrix input state; preserve and inspect {inside(store.path, state_path)}')
    name = state.get('active_matrix', f'release/{delivery.id}/matrix.yaml')
    prefix = f'release/{delivery.id}/'
    if not isinstance(name, str) or not name.startswith(prefix) or '/' in name[len(prefix):]:
        raise Blocked(f'Invalid active matrix path in {inside(store.path, state_path)}')
    target = inside(product.root, name)
    if 'active_matrix' in state and not target.is_file():
        raise Blocked(f'Active matrix is missing; preserve and inspect {target}')
    verify_retired(product, store, delivery)
    expected = _shape(delivery)
    document = {'schema': 1, 'release': delivery.id, 'results': 'results/', 'rows': expected, 'exceptions': []}
    created = _exclusive_write(target, yaml_bytes(document))
    raw = _read(target)
    try:
        data = yaml_data(raw, str(target))
    except Invalid as error:
        raise Blocked(f'Invalid editable matrix; preserve and repair {target}: {error}') from error
    if store.read(f'delivery/{namespace}/matrix-pending.json') is not None and recover is not None:
        recover(raw)
        state = store.read(state_path, {'manual': {}, 'exceptions': None})
        if not isinstance(state, dict) or not isinstance(state.get('manual', {}), dict):
            raise Blocked(f'Invalid recovered matrix state; preserve and inspect {inside(store.path, state_path)}')
        if state.get('active_matrix', name) != name:
            raise Blocked(f'Matrix generation changed during recovery; inspect {target}')
    previous_shape = state.get('matrix_shape')
    previous_context = state.get('matrix_context')
    current_context = _context(delivery)
    changed_selection = (previous_shape is not None and
                         (previous_shape != expected or
                          (previous_context is not None and previous_context != current_context)))
    if changed_selection:
        if store.read(f'delivery/{namespace}/matrix-pending.json') is not None:
            raise Blocked(f'Interrupted matrix input must be recovered before changing selection: {target}')
        if not isinstance(previous_shape, list):
            raise Blocked(f'Invalid matrix selection history; inspect {inside(store.path, state_path)}')
        previous_manual, previous_exceptions = _validate_document(data, previous_shape, target, delivery.id)
        seen = state.get('manual', {})
        changed = (set(seen) != {entry['point'] for entry in previous_manual}
                   or any(seen.get(entry['point']) != digest(entry) for entry in previous_manual)
                   or previous_exceptions != state.get('exception_entries', []))
        if changed and reconcile is not None and state.get('matrix_context') is not None:
            reconcile(target, raw, previous_manual, previous_exceptions, state)
            state = store.read(state_path, {})
            seen = state.get('manual', {})
            changed = (set(seen) != {entry['point'] for entry in previous_manual}
                       or any(seen.get(entry['point']) != digest(entry) for entry in previous_manual)
                       or previous_exceptions != state.get('exception_entries', []))
        if changed:
            raise Blocked(f'Editable matrix has unrecorded decisions; preserve and incorporate {target} before changing selection')
        document['exceptions'] = previous_exceptions
        new_name = f'release/{delivery.id}/matrix-{uuid.uuid4().hex}.yaml'
        new_target = inside(product.root, new_name)
        if not _exclusive_write(new_target, yaml_bytes(document)):
            raise Blocked(f'New matrix path already exists; preserve and inspect {new_target}')
        verify_unchanged(target, raw)
        # One atomic state write switches both active generation and its consumed inputs.
        previous_retired = state.get('retired_matrices', [])
        if not isinstance(previous_retired, list):
            raise Blocked(f'Invalid retired matrix history; inspect {inside(store.path, state_path)}')
        archive_name = f'delivery/{namespace}/matrix-history/{digest(raw)}.yaml'
        archive = inside(store.path, archive_name)
        if not _exclusive_write(archive, raw) and _read(archive) != raw:
            raise Blocked(f'Matrix history collides with existing file; inspect {archive}')
        verify_unchanged(target, raw)
        retired = [*previous_retired, {'path': name, 'sha256': digest(raw), 'archive': archive_name}]
        state = {'manual': {}, 'exceptions': digest(previous_exceptions),
                 'exception_entries': previous_exceptions, 'active_matrix': new_name,
                 'matrix_shape': expected, 'matrix_context': current_context,
                 'retired_matrices': retired}
        store.write(state_path, state)
        target, raw, data, created = new_target, _read(new_target), document, True
    else:
        current_manual, _ = _validate_document(data, expected, target, delivery.id)
        if previous_shape is None or previous_context is None:
            recorded = state.get('manual', {})
            if any(recorded.get(entry['point']) != digest(entry) for entry in current_manual):
                raise Blocked(f'Previous matrix selection inputs are unavailable; preserve and inspect {target}')
            store.write(state_path, {**state, 'active_matrix': name, 'matrix_shape': expected,
                                     'matrix_context': current_context})
    manual, exceptions = _validate_document(data, expected, target, delivery.id)
    return target, raw, manual, exceptions, created


def verify_retired(product, store, delivery):
    """Detect late edits to prior generations without ever replacing them."""
    namespace = f"{getattr(product, 'key', digest(str(product.root.resolve()))[:24])}-{delivery.id}"
    state = store.read(f'delivery/{namespace}/matrix-inputs.json', {})
    prefix = f'release/{delivery.id}/'
    history = state.get('retired_matrices', [])
    if not isinstance(history, list):
        raise Blocked('Invalid retired matrix history; preserve and inspect local delivery state')
    for entry in history:
        if (not isinstance(entry, dict) or set(entry) not in ({'path', 'sha256'}, {'path', 'sha256', 'archive'})
                or not isinstance(entry['path'], str) or not entry['path'].startswith(prefix)
                or '/' in entry['path'][len(prefix):] or not isinstance(entry['sha256'], str)):
            raise Blocked('Invalid retired matrix history; preserve and inspect local delivery state')
        archive_name = entry.get('archive')
        if archive_name is not None:
            archive_prefix = f'delivery/{namespace}/matrix-history/'
            if not isinstance(archive_name, str) or not archive_name.startswith(archive_prefix):
                raise Blocked('Invalid matrix history archive; preserve and inspect local delivery state')
            archive = inside(store.path, archive_name)
            if digest(_read(archive)) != entry['sha256']:
                raise Blocked(f'Matrix history archive changed; preserve and inspect {archive}')
        target = inside(product.root, entry['path'])
        if digest(_read(target)) != entry['sha256']:
            reference = f'; original is preserved at {inside(store.path, archive_name)}' if archive_name else ''
            raise Blocked(f'A previous matrix changed after reconciliation; preserve and inspect {target}{reference}')


def verify_unchanged(path: Path, original: bytes):
    if _read(path) != original:
        raise Blocked(f'Matrix changed during delivery; preserve and retry: {path}')


def snapshot(product, delivery, result):
    """Append a generated snapshot without replacing any user's file."""
    raw = yaml_bytes(result)
    name = f'release/{delivery.id}/results/{sha256(raw).hexdigest()}.yaml'
    target = inside(product.root, name)
    if not _exclusive_write(target, raw) and _read(target) != raw:
        raise Blocked(f'Generated result snapshot collides with existing file: {target}')
    return target
