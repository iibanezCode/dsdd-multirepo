from dataclasses import replace
from types import SimpleNamespace
import unittest
from dsdd.deliver import _closure_payload, _selection
from dsdd.points import Point
from dsdd.storage import digest


class FinalConfirmationTests(unittest.TestCase):
    def test_material_results_change_token_but_unused_history_does_not(self):
        point = Point('CORE-001', 'check', 'manual', 'API', 'Check', 'Ready', ('server',), ())
        delivery = SimpleNamespace(points={point.key: point}, contracts={}, suites={("server", "suite"): None})
        selection = {'actor': 'Owner', 'candidates': {'server': 'abc'}}
        matrix = [{'case': 'CORE-001', 'status': 'passed', 'manual': {'id': 'result-one'}}]
        attempts = {('server', 'suite'): {'id': 'attempt-one', 'complete': True, 'tests': [],
                                          'finished': 'initial time'}}
        token = digest(_closure_payload(selection, delivery, matrix, attempts))
        attempts[('server', 'suite')]['finished'] = 'another historical timestamp'
        delivery.contracts['unrelated'] = {'sha256': 'changed'}
        self.assertEqual(token, digest(_closure_payload(selection, delivery, matrix, attempts)))
        matrix[0]['manual']['id'] = 'result-two'
        self.assertNotEqual(token, digest(_closure_payload(selection, delivery, matrix, attempts)))
        matrix[0]['manual']['id'] = 'result-one'
        attempts[('server', 'suite')]['id'] = 'attempt-two'
        self.assertNotEqual(token, digest(_closure_payload(selection, delivery, matrix, attempts)))
        attempts[('server', 'suite')]['id'] = 'attempt-one'
        delivery.points[point.key] = replace(point, expected='Different result')
        self.assertNotEqual(token, digest(_closure_payload(selection, delivery, matrix, attempts)))

    def test_selection_confirmation_changes_when_point_details_change(self):
        point = Point('CORE-001', 'check', 'manual', 'API', 'Check', 'Ready', ('server',), ())
        product = SimpleNamespace(actor='Owner')
        delivery = SimpleNamespace(candidates={'server': 'abc'}, proposals=[], points={point.key: point},
                                   reasons={point.key: 'regression'}, contracts={}, suites={})
        previous = digest(_selection(product, delivery))
        delivery.points[point.key] = replace(point, expected='Different result')
        self.assertNotEqual(previous, digest(_selection(product, delivery)))
