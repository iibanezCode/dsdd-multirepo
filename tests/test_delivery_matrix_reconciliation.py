from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import subprocess
import sys

from dsdd import git
from dsdd.deliver import (_commit_matrix_inputs, _incorporate_previous_matrix, _manual, _matrix,
                          _recover_matrix_inputs)
from dsdd.delivery_matrix import open_matrix, verify_retired
from dsdd.errors import Blocked
from dsdd.points import Point, point_signature
from dsdd.storage import Store, digest, inside, yaml_bytes, yaml_data


class MatrixReconciliationTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.repo = self.root / 'docs'
        self.repo.mkdir()
        git.run(self.repo, 'init', '-b', 'main')
        git.run(self.repo, 'config', 'user.name', 'Fixture')
        git.run(self.repo, 'config', 'user.email', 'fixture@example.test')
        (self.repo / 'base.txt').write_text('base\n')
        self.sha = git.commit(self.repo, ['base.txt'], 'base')
        self.store = Store(self.root / 'state')

    def product(self):
        return SimpleNamespace(root=self.repo, key='fixture', actor='Owner',
                               docs=SimpleNamespace(head=lambda: self.sha, branch='refs/heads/main'))

    def delivery(self, points, candidates, contracts=None, suites=None):
        return SimpleNamespace(id='r1', parent=self.sha, points={point.key: point for point in points},
                               reasons={point.key: 'proposal' for point in points},
                               candidates=candidates, contracts=contracts or {},
                               suites=suites or {})

    def editable(self):
        return self.repo / 'release/r1/matrix.yaml'

    def matrix_files(self):
        return sorted((self.repo / 'release/r1').glob('matrix*.yaml'))

    def reconcile(self, delivery):
        def callback(target, raw, manual, exceptions, seen):
            _incorporate_previous_matrix(self.store, 'fixture-r1', self.product(), delivery,
                                         target, raw, manual, exceptions, seen)
        return callback

    def record_state(self, delivery, point, result='passed', reason=None, persist=True):
        entry = {'point': point.key, 'result': result, **({'reason': reason} if reason else {})}
        return _manual(self.store, 'fixture-r1', delivery, self.product(), [entry], [],
                        persist=persist)

    def test_material_shape_change_creates_generation_and_preserves_previous(self):
        point = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Ready', ('server',), ())
        first = self.delivery([point], {'server': 'one'})
        path, raw, *_ = open_matrix(self.product(), self.store, first)
        self.assertTrue(path.samefile(self.editable()))

        changed = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Different behavior', ('server',), ())
        second = self.delivery([changed], {'server': 'one'})
        new_path, new_raw, manual, exceptions, created = open_matrix(
            self.product(), self.store, second, reconcile=self.reconcile(second))
        self.assertTrue(created)
        self.assertNotEqual(new_path, path)
        self.assertEqual(path.read_bytes(), raw)
        self.assertEqual(manual, [])
        self.assertEqual(exceptions, [])
        self.assertIn({'point': 'CORE-001/review', 'result': None, 'reason': None},
                      [{'point': entry['key'], **entry['manual']}
                       for entry in yaml_data(new_raw, 'matrix')['rows'][0]['points']])

        state = self.store.read('delivery/fixture-r1/matrix-inputs.json')
        self.assertEqual(state['active_matrix'], new_path.relative_to(self.repo).as_posix())
        retired, = state['retired_matrices']
        self.assertEqual(retired['path'], 'release/r1/matrix.yaml')
        self.assertEqual(retired['sha256'], digest(raw))
        self.assertEqual(inside(self.store.path, retired['archive']).read_bytes(), raw)

        again, same_raw, *_ = open_matrix(self.product(), self.store, second, reconcile=self.reconcile(second))
        self.assertEqual(again, new_path)
        self.assertEqual(same_raw, new_raw)

    def test_relevant_candidate_change_keeps_only_applicable_manual_results(self):
        server = Point('CORE-001', 'api', 'manual', 'API', 'Check API', 'Ready', ('server',), ())
        client = Point('CORE-002', 'device', 'manual', 'Device', 'Check client', 'Ready', ('client',), ())
        first = self.delivery([server, client], {'server': 'one', 'client': 'stable'})
        path, raw, *_ = open_matrix(self.product(), self.store, first)
        record = self.record_state(first, server)
        record = _manual(self.store, 'fixture-r1', first, self.product(),
                         [{'point': client.key, 'result': 'passed'}], [])
        self.assertEqual([entry['result'] for entry in record['manual']], ['passed', 'passed'])

        second = self.delivery([server, client], {'server': 'two', 'client': 'stable'})
        new_path, _, manual, _, created = open_matrix(
            self.product(), self.store, second, reconcile=self.reconcile(second))
        self.assertTrue(created)
        self.assertNotEqual(new_path, path)
        self.assertEqual(path.read_bytes(), raw)
        self.assertEqual(manual, [])

        current, blockers = _matrix(second, {}, record)
        self.assertEqual({f"{entry['case']}/{entry['point']}": entry['status'] for entry in current},
                         {'CORE-001/api': 'pending', 'CORE-002/device': 'passed'})
        self.assertEqual(blockers, ['CORE-001/api: pending'])
        old, _ = _matrix(first, {}, record)
        self.assertEqual({entry['status'] for entry in old}, {'passed'})
        self.assertFalse((self.repo / 'release/r1/matrix.yaml').read_bytes() != raw)

    def test_unrecorded_edit_is_recorded_against_pinned_inputs_before_generation(self):
        contract_old = {'path': 'contract.md', 'sha256': 'a' * 64}
        contract_new = {'path': 'contract.md', 'sha256': 'b' * 64}
        point = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Ready', ('server',), (),
                      contract='api')
        first = self.delivery([point], {'server': 'one'}, {'api': contract_old})
        path, raw, *_ = open_matrix(self.product(), self.store, first)
        document = yaml_data(raw, 'matrix')
        document['rows'][0]['points'][0]['manual'] = {'result': 'passed', 'reason': None}
        edited = yaml_bytes(document)
        path.write_bytes(edited)

        changed = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Changed behavior', ('server',), (),
                        contract='api')
        second = self.delivery([changed], {'server': 'two'}, {'api': contract_new})
        new_path, new_raw, manual, _, created = open_matrix(
            self.product(), self.store, second, reconcile=self.reconcile(second))
        self.assertTrue(created)
        self.assertNotEqual(new_path, path)
        self.assertEqual(path.read_bytes(), edited)
        self.assertEqual(manual, [])

        record = self.store.read('manual/fixture-r1.json')
        self.assertEqual(len(record['manual']), 1)
        entry = record['manual'][0]
        self.assertEqual(entry['result'], 'passed')
        self.assertEqual(entry['signature'], point_signature(point, {'server': 'one'}, contract_old))
        self.assertNotEqual(entry['signature'], point_signature(changed, {'server': 'two'}, contract_new))
        self.assertEqual(yaml_data(new_raw, 'matrix')['rows'][0]['points'][0]['manual'],
                         {'result': None, 'reason': None})

        current, blockers = _matrix(second, {}, record)
        self.assertEqual(current[0]['status'], 'pending')
        self.assertEqual(blockers, ['CORE-001/review: pending'])
        state = self.store.read('delivery/fixture-r1/matrix-inputs.json')
        self.assertEqual(state['manual'], {})

    def test_missing_context_blocks_without_switching_or_rewriting(self):
        point = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Ready', ('server',), ())
        first = self.delivery([point], {'server': 'one'})
        path, raw, *_ = open_matrix(self.product(), self.store, first)
        document = yaml_data(raw, 'matrix')
        document['rows'][0]['points'][0]['manual'] = {'result': 'passed', 'reason': None}
        edited = yaml_bytes(document)
        path.write_bytes(edited)
        state_path = 'delivery/fixture-r1/matrix-inputs.json'
        saved = self.store.read(state_path)
        saved.pop('matrix_context')
        self.store.write(state_path, saved)

        changed = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Other', ('server',), ())
        second = self.delivery([changed], {'server': 'one'})
        with self.assertRaisesRegex(Blocked, 'unrecorded decisions'):
            open_matrix(self.product(), self.store, second, reconcile=self.reconcile(second))

        self.assertEqual(path.read_bytes(), edited)
        self.assertEqual(self.matrix_files(), [path])
        self.assertIsNone(self.store.read('manual/fixture-r1.json'))
        self.assertEqual(self.store.read(state_path), saved)

    def test_ambiguous_context_blocks_without_generation(self):
        point = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Ready', ('server',), ())
        first = self.delivery([point], {'server': 'one'})
        path, raw, *_ = open_matrix(self.product(), self.store, first)
        document = yaml_data(raw, 'matrix')
        document['rows'][0]['points'][0]['manual'] = {'result': 'passed', 'reason': None}
        edited = yaml_bytes(document)
        path.write_bytes(edited)
        state_path = 'delivery/fixture-r1/matrix-inputs.json'
        saved = self.store.read(state_path)
        saved['matrix_context'] = {'points': 'not-a-list', 'candidates': {}, 'contracts': {}, 'suites': []}
        self.store.write(state_path, saved)

        changed = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Other', ('server',), ())
        second = self.delivery([changed], {'server': 'one'})
        with self.assertRaisesRegex(Blocked, 'Prior matrix selection inputs'):
            open_matrix(self.product(), self.store, second, reconcile=self.reconcile(second))

        self.assertEqual(path.read_bytes(), edited)
        self.assertEqual(self.matrix_files(), [path])
        self.assertIsNone(self.store.read('manual/fixture-r1.json'))
        self.assertEqual(self.store.read(state_path), saved)

    def interrupted_switch(self, *, after_write):
        point = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Ready', ('server',), ())
        first = self.delivery([point], {'server': 'one'})
        path, raw, *_ = open_matrix(self.product(), self.store, first)
        document = yaml_data(raw, 'matrix')
        document['rows'][0]['points'][0]['manual'] = {'result': 'passed', 'reason': None}
        edited = yaml_bytes(document)
        path.write_bytes(edited)
        changed = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Other', ('server',), ())
        second = self.delivery([changed], {'server': 'one'})

        original = self.store.write
        writes = {'state': 0}
        def write(name, data):
            if name == 'delivery/fixture-r1/matrix-inputs.json':
                writes['state'] += 1
                # The first write belongs to recording the edit; the second is the switch.
                if writes['state'] == 2:
                    if after_write:
                        original(name, data)
                    raise KeyboardInterrupt
            return original(name, data)

        with patch.object(self.store, 'write', side_effect=write):
            with self.assertRaises(KeyboardInterrupt):
                open_matrix(self.product(), self.store, second, reconcile=self.reconcile(second))

        self.assertEqual(path.read_bytes(), edited)
        record = self.store.read('manual/fixture-r1.json')
        self.assertEqual(len(record['manual']), 1)
        self.assertEqual(record['manual'][0]['signature'],
                         point_signature(point, {'server': 'one'}, None))
        state = self.store.read('delivery/fixture-r1/matrix-inputs.json')
        if after_write:
            self.assertEqual(state['manual'], {})
        else:
            self.assertEqual(state['manual']['CORE-001/review'], digest({'point': point.key, 'result': 'passed'}))
        if after_write:
            self.assertNotEqual(state['active_matrix'], 'release/r1/matrix.yaml')
        else:
            self.assertEqual(state['active_matrix'], 'release/r1/matrix.yaml')
        self.assertIsNone(self.store.read('delivery/fixture-r1/matrix-pending.json'))
        return path, edited, second, record

    def test_interruption_after_recording_edits_before_switch_is_idempotent(self):
        path, edited, second, record = self.interrupted_switch(after_write=False)
        self.assertGreaterEqual(len(self.matrix_files()), 2)
        new_path, _, manual, _, created = open_matrix(
            self.product(), self.store, second, reconcile=self.reconcile(second))
        self.assertTrue(created)
        self.assertNotEqual(new_path, path)
        self.assertEqual(path.read_bytes(), edited)
        self.assertEqual(manual, [])
        self.assertEqual(len(self.store.read('manual/fixture-r1.json')['manual']), 1)
        again, _, _, _, created_again = open_matrix(
            self.product(), self.store, second, reconcile=self.reconcile(second))
        self.assertFalse(created_again)
        self.assertEqual(again, new_path)
        self.assertEqual(len(self.store.read('manual/fixture-r1.json')['manual']), 1)

    def test_interruption_after_switch_is_idempotent(self):
        path, edited, second, _ = self.interrupted_switch(after_write=True)
        new_path, raw, manual, _, created = open_matrix(
            self.product(), self.store, second, reconcile=self.reconcile(second))
        self.assertFalse(created)
        self.assertNotEqual(new_path, path)
        self.assertEqual(path.read_bytes(), edited)
        self.assertEqual(manual, [])
        self.assertEqual(len(self.store.read('manual/fixture-r1.json')['manual']), 1)
        self.assertEqual(set(self.matrix_files()), {path, new_path})

    def test_interruption_before_recording_edits_preserves_both_inputs(self):
        point = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Ready', ('server',), ())
        first = self.delivery([point], {'server': 'one'})
        path, raw, *_ = open_matrix(self.product(), self.store, first)
        document = yaml_data(raw, 'matrix')
        document['rows'][0]['points'][0]['manual'] = {'result': 'passed', 'reason': None}
        edited = yaml_bytes(document)
        path.write_bytes(edited)
        changed = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Other', ('server',), ())
        second = self.delivery([changed], {'server': 'one'})

        original = self.store.write
        def write(name, data):
            if name == 'delivery/fixture-r1/matrix-pending.json':
                raise KeyboardInterrupt
            return original(name, data)

        with patch.object(self.store, 'write', side_effect=write):
            with self.assertRaises(KeyboardInterrupt):
                open_matrix(self.product(), self.store, second, reconcile=self.reconcile(second))
        self.assertEqual(path.read_bytes(), edited)
        self.assertEqual(self.matrix_files(), [path])
        self.assertIsNone(self.store.read('manual/fixture-r1.json'))
        self.assertIsNone(self.store.read('delivery/fixture-r1/matrix-pending.json'))

        new_path, _, manual, _, created = open_matrix(
            self.product(), self.store, second, reconcile=self.reconcile(second))
        self.assertTrue(created)
        self.assertNotEqual(new_path, path)
        self.assertEqual(path.read_bytes(), edited)
        self.assertEqual(manual, [])
        self.assertEqual(len(self.store.read('manual/fixture-r1.json')['manual']), 1)
        self.assertEqual(self.store.read('manual/fixture-r1.json')['manual'][0]['signature'],
                         point_signature(point, {'server': 'one'}, None))

    def test_interrupted_journal_is_recovered_before_generation_change(self):
        point = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Ready', ('server',), ())
        first = self.delivery([point], {'server': 'one'})
        path, raw, *_ = open_matrix(self.product(), self.store, first)
        document = yaml_data(raw, 'matrix')
        document['rows'][0]['points'][0]['manual'] = {'result': 'passed', 'reason': None}
        edited = yaml_bytes(document)
        path.write_bytes(edited)
        before = {'manual': [], 'exceptions': []}
        after = self.record_state(first, point, persist=False)
        state_path = 'delivery/fixture-r1/matrix-inputs.json'
        seen = {**self.store.read(state_path),
                'manual': {point.key: digest({'point': point.key, 'result': 'passed'})},
                'exceptions': digest([]), 'exception_entries': []}

        original = self.store.write
        def write(name, data):
            if name == 'manual/fixture-r1.json':
                raise KeyboardInterrupt
            return original(name, data)
        with patch.object(self.store, 'write', side_effect=write):
            with self.assertRaises(KeyboardInterrupt):
                _commit_matrix_inputs(self.store, 'fixture-r1', path, edited, before, after, seen)
        self.assertIsNotNone(self.store.read('delivery/fixture-r1/matrix-pending.json'))
        self.assertIsNone(self.store.read('manual/fixture-r1.json'))

        changed = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Other', ('server',), ())
        second = self.delivery([changed], {'server': 'one'})
        new_path, _, _, _, created = open_matrix(
            self.product(), self.store, second, recover=lambda matrix_raw: __import__(
                'dsdd.deliver', fromlist=['_recover_matrix_inputs'])._recover_matrix_inputs(
                    self.store, 'fixture-r1', matrix_raw),
            reconcile=self.reconcile(second))
        self.assertTrue(created)
        self.assertNotEqual(new_path, path)
        self.assertEqual(path.read_bytes(), edited)
        self.assertIsNone(self.store.read('delivery/fixture-r1/matrix-pending.json'))
        self.assertEqual(self.store.read('manual/fixture-r1.json'), after)

    def test_unrecorded_exception_is_recorded_against_pinned_selection(self):
        point = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Ready', ('server',), ())
        first = self.delivery([point], {'server': 'one'})
        path, raw, *_ = open_matrix(self.product(), self.store, first)
        document = yaml_data(raw, 'matrix')
        document['rows'][0]['points'][0]['manual'] = {'result': 'failed', 'reason': None}
        exception = {'point': point.key, 'attempt': 'manual-result', 'reason': 'Known limitation'}
        document['exceptions'] = [exception]
        edited = yaml_bytes(document)
        path.write_bytes(edited)

        changed = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Other', ('server',), ())
        second = self.delivery([changed], {'server': 'two'})
        new_path, new_raw, _, exceptions, created = open_matrix(
            self.product(), self.store, second, reconcile=self.reconcile(second))
        self.assertTrue(created)
        self.assertNotEqual(new_path, path)
        self.assertEqual(path.read_bytes(), edited)
        self.assertEqual(exceptions, [exception])
        self.assertEqual(yaml_data(new_raw, 'matrix')['exceptions'], [exception])
        record = self.store.read('manual/fixture-r1.json')
        self.assertEqual(record['exceptions'][0]['point'], point.key)
        self.assertEqual(record['exceptions'][0]['attempt'], 'manual-result')
        self.assertEqual(record['exceptions'][0]['reason'], 'Known limitation')
        self.assertEqual(record['manual'][0]['result'], 'failed')
        self.assertEqual(record['manual'][0]['signature'],
                         point_signature(point, {'server': 'one'}, None))

    def test_deleting_a_recorded_result_blocks_generation_change(self):
        point = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Ready', ('server',), ())
        first = self.delivery([point], {'server': 'one'})
        path, raw, *_ = open_matrix(self.product(), self.store, first)
        state_path = 'delivery/fixture-r1/matrix-inputs.json'
        state = self.store.read(state_path)
        state['manual'] = {point.key: digest({'point': point.key, 'result': 'passed'})}
        state['exceptions'] = digest([])
        state['exception_entries'] = []
        self.store.write(state_path, state)

        changed = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Other', ('server',), ())
        second = self.delivery([changed], {'server': 'one'})
        with self.assertRaisesRegex(Blocked, 'Recorded results were deleted'):
            open_matrix(self.product(), self.store, second, reconcile=self.reconcile(second))
        self.assertEqual(path.read_bytes(), raw)
        self.assertEqual(self.matrix_files(), [path])
        self.assertEqual(self.store.read(state_path), state)
        self.assertIsNone(self.store.read('manual/fixture-r1.json'))

    def test_edit_during_reconciliation_blocks_and_preserves_journal(self):
        point = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Ready', ('server',), ())
        first = self.delivery([point], {'server': 'one'})
        path, raw, *_ = open_matrix(self.product(), self.store, first)
        document = yaml_data(raw, 'matrix')
        document['rows'][0]['points'][0]['manual'] = {'result': 'passed', 'reason': None}
        edited = yaml_bytes(document)
        path.write_bytes(edited)

        original = self.store.write
        def write(name, data):
            if name == 'manual/fixture-r1.json':
                path.write_bytes(path.read_bytes() + b'\n# concurrent editor\n')
            return original(name, data)

        changed = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Other', ('server',), ())
        second = self.delivery([changed], {'server': 'one'})
        with patch.object(self.store, 'write', side_effect=write):
            with self.assertRaisesRegex(Blocked, 'changed during delivery'):
                open_matrix(self.product(), self.store, second, reconcile=self.reconcile(second))
        concurrent = edited + b'\n# concurrent editor\n'
        self.assertEqual(path.read_bytes(), concurrent)
        self.assertEqual(self.matrix_files(), [path])
        self.assertIsNotNone(self.store.read('delivery/fixture-r1/matrix-pending.json'))
        self.assertEqual(self.store.read('delivery/fixture-r1/matrix-inputs.json')['active_matrix'],
                         'release/r1/matrix.yaml')
        with self.assertRaisesRegex(Blocked, 'ambiguous'):
            _recover_matrix_inputs(self.store, 'fixture-r1', concurrent)
        self.assertEqual(path.read_bytes(), concurrent)
        self.assertIsNotNone(self.store.read('delivery/fixture-r1/matrix-pending.json'))

    def test_unrelated_candidate_change_keeps_the_active_generation(self):
        point = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Ready', ('server',), ())
        first = self.delivery([point], {'server': 'one', 'other': 'two'})
        path, raw, *_ = open_matrix(self.product(), self.store, first)
        second = self.delivery([point], {'server': 'one', 'other': 'three'})
        again, same_raw, manual, _, created = open_matrix(
            self.product(), self.store, second, reconcile=self.reconcile(second))
        self.assertFalse(created)
        self.assertEqual(again, path)
        self.assertEqual(same_raw, raw)
        self.assertEqual(manual, [])

    def test_retired_matrix_edit_in_another_process_blocks_and_preserves(self):
        point = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Ready', ('server',), ())
        first = self.delivery([point], {'server': 'one'})
        path, raw, *_ = open_matrix(self.product(), self.store, first)
        changed = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Other', ('server',), ())
        second = self.delivery([changed], {'server': 'one'})
        new_path, new_raw, *_ = open_matrix(
            self.product(), self.store, second, reconcile=self.reconcile(second))
        edited = raw + b'\n# late editor\n'
        editor = subprocess.run([sys.executable, '-c',
                                 'import pathlib,sys; p=pathlib.Path(sys.argv[1]); p.write_bytes(p.read_bytes()+b"\\n# late editor\\n")',
                                 str(path)], capture_output=True)
        self.assertEqual(editor.returncode, 0, editor.stderr)
        with self.assertRaisesRegex(Blocked, 'previous matrix changed'):
            verify_retired(self.product(), self.store, second)
        with self.assertRaisesRegex(Blocked, 'previous matrix changed'):
            open_matrix(self.product(), self.store, second, reconcile=self.reconcile(second))
        self.assertEqual(path.read_bytes(), edited)
        self.assertEqual(new_path.read_bytes(), new_raw)
        state = self.store.read('delivery/fixture-r1/matrix-inputs.json')
        self.assertEqual(state['active_matrix'], new_path.relative_to(self.repo).as_posix())

    def test_original_state_can_continue_after_another_state_is_rejected(self):
        point = Point('CORE-001', 'review', 'manual', 'API', 'Check', 'Ready', ('server',), ())
        delivery = self.delivery([point], {'server': 'one'})
        path, raw, *_ = open_matrix(self.product(), self.store, delivery)
        other = Store(self.root / 'other-state')
        with self.assertRaisesRegex(Blocked, 'another state'):
            open_matrix(self.product(), other, delivery)
        document = yaml_data(raw, 'matrix')
        document['rows'][0]['points'][0]['manual'] = {'result': 'passed', 'reason': None}
        edited = yaml_bytes(document)
        path.write_bytes(edited)
        again, _, manual, _, created = open_matrix(self.product(), self.store, delivery)
        self.assertFalse(created)
        self.assertEqual(again, path)
        self.assertEqual(manual, [{'point': 'CORE-001/review', 'result': 'passed'}])
        with self.assertRaisesRegex(Blocked, 'another state'):
            open_matrix(self.product(), other, delivery)
        owner = git.common(self.repo) / 'dsdd-matrix-owners' / (digest('r1') + '.json')
        self.assertIn(str(self.store.path), owner.read_text())
