from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

from dsdd import git
from dsdd.delivery_matrix import open_matrix, snapshot, verify_unchanged
from dsdd.errors import Blocked
from dsdd.points import Point
from dsdd.storage import Store, yaml_bytes, yaml_data


class EditableMatrixTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.repo = self.root / 'docs'
        self.repo.mkdir()
        git.run(self.repo, 'init', '-b', 'main')
        self.product = SimpleNamespace(root=self.repo)
        point = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Ready', ('server',), ())
        self.delivery = SimpleNamespace(id='r1', points={point.key: point}, reasons={point.key: 'proposal'})
        self.store = Store(self.root / 'state1')

    def test_user_edits_are_read_and_never_overwritten(self):
        path, raw, manual, exceptions, created = open_matrix(self.product, self.store, self.delivery)
        self.assertTrue(created)
        self.assertEqual(manual, [])
        content = yaml_data(raw, 'matrix')
        content['rows'][0]['points'][0]['manual'] = {'result': 'omitted', 'reason': 'Decision'}
        edited = yaml_bytes(content)
        path.write_bytes(edited)
        with self.assertRaisesRegex(Blocked, 'changed during'):
            verify_unchanged(path, raw)
        _, _, manual, _, created = open_matrix(self.product, self.store, self.delivery)
        self.assertFalse(created)
        self.assertEqual(manual, [{'point': 'CORE-001/review', 'result': 'omitted', 'reason': 'Decision'}])
        self.assertEqual(path.read_bytes(), edited)
        content['rows'][0]['points'][0]['expected'] = 'tampered automated context'
        path.write_bytes(yaml_bytes(content))
        with self.assertRaisesRegex(Blocked, 'automatic fields changed'):
            open_matrix(self.product, self.store, self.delivery)
        self.assertEqual(path.read_bytes(), yaml_bytes(content))

    def test_other_state_is_blocked_and_snapshots_never_replace(self):
        path, raw, *_ = open_matrix(self.product, self.store, self.delivery)
        with self.assertRaisesRegex(Blocked, 'another state'):
            open_matrix(self.product, Store(self.root / 'state2'), self.delivery)
        target = snapshot(self.product, self.delivery, {'status': 'passed'})
        before = target.read_bytes()
        self.assertEqual(snapshot(self.product, self.delivery, {'status': 'passed'}), target)
        self.assertEqual(target.read_bytes(), before)
        self.assertEqual(path.read_bytes(), raw)

    def test_independent_processes_cannot_claim_same_matrix(self):
        import os
        import subprocess
        import sys
        code = '''
import pathlib, sys, time
from types import SimpleNamespace
from dsdd.delivery_matrix import open_matrix
from dsdd.errors import Blocked
from dsdd.points import Point
from dsdd.storage import Store
root=pathlib.Path(sys.argv[1]); state=pathlib.Path(sys.argv[2]); gate=pathlib.Path(sys.argv[3])
while not gate.exists(): time.sleep(.01)
p=Point('CORE-001','review','manual','API','Check','Ready',('server',),())
d=SimpleNamespace(id='r1',points={p.key:p},reasons={p.key:'proposal'})
try:
    open_matrix(SimpleNamespace(root=root), Store(state), d)
    print('claimed')
except Blocked:
    print('blocked')
'''
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'src'))
        gate = self.root / 'go'
        workers = [subprocess.Popen([sys.executable, '-c', code, str(self.repo),
                                     str(self.root / f'worker{i}'), str(gate)],
                                    env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                   for i in range(2)]
        try:
            gate.touch()
            output = [worker.communicate(timeout=10) for worker in workers]
            self.assertTrue(all(worker.returncode == 0 for worker in workers), output)
            self.assertEqual(sorted(stdout.strip() for stdout, _ in output), ['blocked', 'claimed'])
        finally:
            for worker in workers:
                if worker.poll() is None:
                    worker.kill()
                    worker.wait()

    def test_existing_collision_is_preserved_and_blocked(self):
        target = self.repo / 'release/r1/matrix.yaml'
        target.parent.mkdir(parents=True)
        target.write_text('private: user work\n')
        with self.assertRaisesRegex(Blocked, 'unexpected identity'):
            open_matrix(self.product, self.store, self.delivery)
        self.assertEqual(target.read_text(), 'private: user work\n')

    def test_selection_change_blocks_without_destroying_manual_input(self):
        from dataclasses import replace
        path, raw, *_ = open_matrix(self.product, self.store, self.delivery)
        content = yaml_data(raw, 'matrix')
        content['rows'][0]['points'][0]['manual'] = {'result': 'passed', 'reason': None}
        user_bytes = yaml_bytes(content)
        path.write_bytes(user_bytes)
        point = next(iter(self.delivery.points.values()))
        self.delivery.points[point.key] = replace(point, expected='Different behavior')
        with self.assertRaisesRegex(Blocked, 'unrecorded decisions'):
            open_matrix(self.product, self.store, self.delivery)
        self.assertEqual(path.read_bytes(), user_bytes)

    def test_external_editor_change_is_detected_and_preserved(self):
        import subprocess
        import sys
        path, raw, *_ = open_matrix(self.product, self.store, self.delivery)
        changed = raw + b'\n# external editor\n'
        editor = subprocess.run([sys.executable, '-c',
                                 'import pathlib,sys; p=pathlib.Path(sys.argv[1]); p.write_bytes(p.read_bytes()+b"\\n# external editor\\n")',
                                 str(path)], capture_output=True)
        self.assertEqual(editor.returncode, 0, editor.stderr)
        with self.assertRaisesRegex(Blocked, 'changed during'):
            verify_unchanged(path, raw)
        self.assertEqual(path.read_bytes(), changed)

    def test_interrupted_record_update_recovers_only_for_same_matrix(self):
        from dsdd.deliver import _commit_matrix_inputs, _recover_matrix_inputs
        from unittest.mock import patch
        path, raw, *_ = open_matrix(self.product, self.store, self.delivery)
        before = {'manual': [], 'exceptions': []}
        after = {'manual': [{'id': 'new', 'result': 'passed'}], 'exceptions': []}
        seen = {'manual': {'point': 'hash'}, 'exceptions': 'hash', 'exception_entries': []}
        original_write = self.store.write
        def interrupted(name, data):
            if name.endswith('/matrix-inputs.json'):
                raise KeyboardInterrupt()
            return original_write(name, data)
        with patch.object(self.store, 'write', side_effect=interrupted):
            with self.assertRaises(KeyboardInterrupt):
                _commit_matrix_inputs(self.store, 'namespace', path, raw, before, after, seen)
        self.assertEqual(self.store.read('manual/namespace.json'), after)
        path.write_bytes(raw + b'\n# external edit\n')
        with self.assertRaisesRegex(Blocked, 'ambiguous'):
            _recover_matrix_inputs(self.store, 'namespace', path.read_bytes())
        self.assertEqual(self.store.read('manual/namespace.json'), after)
        self.assertIsNotNone(self.store.read('delivery/namespace/matrix-pending.json'))
        path.write_bytes(raw)
        _recover_matrix_inputs(self.store, 'namespace', raw)
        saved = self.store.read('delivery/namespace/matrix-inputs.json')
        self.assertEqual({key: saved[key] for key in seen}, seen)
        self.assertTrue(saved['transaction_id'])
        self.assertIsNone(self.store.read('delivery/namespace/matrix-pending.json'))

    def test_completed_journal_does_not_block_later_user_edit(self):
        from dsdd.deliver import _recover_matrix_inputs
        from dsdd.storage import digest
        path, raw, *_ = open_matrix(self.product, self.store, self.delivery)
        before = {'manual': [], 'exceptions': []}
        after = {'manual': [{'id': 'new'}], 'exceptions': []}
        seen = {'manual': {}, 'transaction_id': 'tx'}
        self.store.write('manual/namespace.json', after)
        self.store.write('delivery/namespace/matrix-inputs.json', seen)
        self.store.write('delivery/namespace/matrix-pending.json', {
            'before_hash': digest(before), 'after_hash': digest(after),
            'matrix_hash': digest(raw), 'transaction_id': 'tx', 'seen': seen})
        path.write_bytes(raw + b'\n# later user edit\n')
        _recover_matrix_inputs(self.store, 'namespace', path.read_bytes())
        self.assertIsNone(self.store.read('delivery/namespace/matrix-pending.json'))
        self.assertEqual(self.store.read('manual/namespace.json'), after)

    def test_process_interruption_after_state_write_recovers(self):
        import os
        import subprocess
        import sys
        from dsdd.deliver import _recover_matrix_inputs
        path, raw, *_ = open_matrix(self.product, self.store, self.delivery)
        code = '''
import os,pathlib,sys
from dsdd.deliver import _commit_matrix_inputs
from dsdd.storage import Store
state=Store(pathlib.Path(sys.argv[1])); path=pathlib.Path(sys.argv[2]); raw=path.read_bytes()
before={'manual': [], 'exceptions': []}; after={'manual': [{'id': 'decision'}], 'exceptions': []}
original=state.write
def stop(name,data):
    original(name,data)
    if name == 'manual/namespace.json': os._exit(23)
state.write=stop
_commit_matrix_inputs(state,'namespace',path,raw,before,after,{'manual': {}, 'exceptions': 'hash'})
'''
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'src'))
        result = subprocess.run([sys.executable, '-c', code, str(self.store.path), str(path)], env=env)
        self.assertEqual(result.returncode, 23)
        self.assertIsNotNone(self.store.read('delivery/namespace/matrix-pending.json'))
        _recover_matrix_inputs(self.store, 'namespace', raw)
        self.assertEqual(self.store.read('manual/namespace.json')['manual'][0]['id'], 'decision')
        self.assertIsNone(self.store.read('delivery/namespace/matrix-pending.json'))

    def test_unavailable_matrix_directory_has_inspectable_diagnostic(self):
        path = self.repo / 'release'
        path.write_text('existing user file')
        with self.assertRaisesRegex(Blocked, 'matrix directory'):
            open_matrix(self.product, self.store, self.delivery)
        self.assertEqual(path.read_text(), 'existing user file')

    def test_invalid_recovery_journal_blocks_without_altering_state(self):
        from dsdd.deliver import _recover_matrix_inputs
        path, raw, *_ = open_matrix(self.product, self.store, self.delivery)
        self.store.write('delivery/namespace/matrix-pending.json', {})
        with self.assertRaisesRegex(Blocked, 'Invalid interrupted matrix update'):
            _recover_matrix_inputs(self.store, 'namespace', raw)
        self.assertEqual(self.store.read('delivery/namespace/matrix-pending.json'), {})
        self.assertEqual(path.read_bytes(), raw)

    def test_interruption_before_state_write_replays_preserved_decisions(self):
        from dsdd.deliver import _commit_matrix_inputs, _recover_matrix_inputs
        from unittest.mock import patch
        path, raw, *_ = open_matrix(self.product, self.store, self.delivery)
        before = {'manual': [], 'exceptions': []}
        after = {'manual': [{'id': 'decision', 'result': 'passed'}], 'exceptions': []}
        original_write = self.store.write
        def interrupted(name, data):
            if name == 'manual/namespace.json':
                raise KeyboardInterrupt()
            return original_write(name, data)
        with patch.object(self.store, 'write', side_effect=interrupted):
            with self.assertRaises(KeyboardInterrupt):
                _commit_matrix_inputs(self.store, 'namespace', path, raw, before, after,
                                      {'manual': {}, 'exceptions': 'hash'})
        self.assertIsNone(self.store.read('manual/namespace.json'))
        _recover_matrix_inputs(self.store, 'namespace', raw)
        self.assertEqual(self.store.read('manual/namespace.json'), after)
        self.assertIsNone(self.store.read('delivery/namespace/matrix-pending.json'))
