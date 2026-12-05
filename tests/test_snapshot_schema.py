import json
from pathlib import Path
from unittest import TestCase
from snapshot_schema_support import validate

ROOT=Path(__file__).resolve().parents[1]

class SnapshotSchemaTests(TestCase):
    def test_examples(self):
        schema=json.loads((ROOT/'reference/snapshot-schema.json').read_text())
        for category in ('valid','partial','invalid'):
            examples=sorted((ROOT/'reference/snapshot-examples'/category).glob('*.json'))
            self.assertGreaterEqual(len(examples),8 if category=='invalid' else (3 if category=='partial' else 2))
            for path in examples:
                with self.subTest(path=path.name):
                    value=json.loads(path.read_text())
                    if category=='invalid':
                        reasons={'missing-product':'required','wrong-type':'type','duplicate-key':'duplicate key','unsupported-version':'const','blockers-array':'enum','missing-consistency':'required','component-status':'enum','error-missing-scope':'required'}
                        with self.assertRaisesRegex(ValueError,reasons.get(path.stem, {'invariant-blockers':'blockers invariant','invariant-action':'action invariant','invariant-phases':'phases invariant','invariant-error':'oneOf','unknown-blocker-kind':'enum','phase-ready':'additionalProperties','missing-plan-status':'required','bad-findings-status':'enum','bad-operations':'type','bad-opening':'type','bad-phase-findings':'type','bad-operation-links':'type','consistency-checked':'const','consistency-count':'consistency count','consistency-stable-changed':'stable changed','consistency-unstable-empty':'unstable unchanged'}[path.stem] if path.stem not in reasons else reasons[path.stem])): validate(value,schema)
                    else: validate(value,schema)

    def test_non_string_identity_rejected_as_validation_error(self):
        schema=json.loads((ROOT/'reference/snapshot-schema.json').read_text())
        value=json.loads((ROOT/'reference/snapshot-examples/valid/implicit.json').read_text())
        value['tasks'][0]['id']=1
        with self.assertRaisesRegex(ValueError,'identity type'): validate(value,schema)
