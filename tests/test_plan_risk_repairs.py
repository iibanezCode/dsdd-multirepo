from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from dsdd import deliver, proposals
from dsdd.errors import Blocked


class HistoricalFindingTests(TestCase):
    def test_snapshots_and_new_archive_preserve_records_and_reject_collision(self):
        repo = SimpleNamespace(path=Path('/fixture'), head=lambda: 'current')
        product = SimpleNamespace(resolve_repo=lambda name: repo)
        proposal = SimpleNamespace(id='demo', tasks={('T01', 'server'): {}})
        old = {'id': 'server-T01-F01', 'summary': 'old', 'source': 'old'}
        new = {'id': 'server-T01-Fnew', 'summary': 'new', 'source': 'new'}
        def refs(path, prefix):
            if '/snapshots/' in prefix:
                return {'snapshot': 'old'}
            if '/findings/' in prefix:
                return {'archive': 'new'}
            return {}
        records = {'current': [new], 'old': [old], 'new': [new]}
        with patch('dsdd.proposals.git.refs', side_effect=refs), \
             patch('dsdd.proposals.git.resolve', return_value=None), \
             patch('dsdd.proposals.read_mapping', side_effect=lambda path, sha, filename, default: {'findings': records[sha]}):
            self.assertEqual(proposals.findings(product, proposal), {old['id']: old, new['id']: new})
            records['new'] = [{**new, 'id': old['id']}]
            records['current'] = records['new']
            with self.assertRaisesRegex(Blocked, 'Ambiguous historical finding'):
                proposals.findings(product, proposal)


class ImpactTests(TestCase):
    def test_missing_baseline_is_unknown_and_evidence_can_identify_impact(self):
        product = SimpleNamespace(root=Path('/docs'), resolve_repo=lambda name: SimpleNamespace(path=Path('/repo')))
        item = SimpleNamespace(id='CORE-R01', parts={'Evidence': ('server@abcdef0 old.py:1',)})
        catalog = SimpleNamespace(items={item.id: item})
        with patch('dsdd.deliver.git.files', return_value=[]), \
             patch('dsdd.deliver.read_mapping', return_value={}), \
             patch('dsdd.deliver.git.resolve', return_value='base'), \
             patch('dsdd.deliver.git.ancestor', return_value=True), \
             patch('dsdd.deliver.git.changed', return_value={'old.py', 'new.py'}):
            affected, untraced = deliver._impact(product, 'parent', {'server': 'candidate'}, catalog, [])
            self.assertEqual(affected, {'CORE-R01'})
            self.assertIsNone(untraced['server'])
        item.parts = {}
        with patch('dsdd.deliver.git.files', return_value=[]), patch('dsdd.deliver.read_mapping', return_value={}):
            affected, untraced = deliver._impact(product, 'parent', {'server': 'candidate'}, catalog, [])
            self.assertEqual(affected, set())
            self.assertIsNone(untraced['server'])

    def test_real_git_evidence_and_multi_commit_rename_without_baseline(self):
        from tempfile import TemporaryDirectory
        from dsdd import git
        with TemporaryDirectory() as temp:
            root = Path(temp)
            docs, code = root / 'docs', root / 'server'
            for path in (docs, code):
                path.mkdir()
                git.run(path, 'init', '-b', 'main')
                git.run(path, 'config', 'user.name', 'Fixture')
                git.run(path, 'config', 'user.email', 'fixture@example.test')
                git.run(path, 'commit', '--allow-empty', '-m', 'base')
            (code / 'old.py').write_text('value = 1\n')
            evidence = git.commit(code, ['old.py'], 'evidence')
            git.run(code, 'mv', 'old.py', 'middle.py')
            git.run(code, 'commit', '-m', 'first rename')
            git.run(code, 'mv', 'middle.py', 'new.py')
            (code / 'new.py').write_text('value = 2\n')
            git.run(code, 'add', '-A')
            git.run(code, 'commit', '-m', 'second rename and change')
            candidate = git.resolve(code, 'HEAD')
            product = SimpleNamespace(root=docs, resolve_repo=lambda name: SimpleNamespace(path=code))
            item = SimpleNamespace(id='CORE-R01', parts={'Evidence': (f'server@{evidence} old.py:1',)})
            catalog = SimpleNamespace(items={item.id: item})
            affected, untraced = deliver._impact(product, git.resolve(docs, 'HEAD'),
                                                 {'server': candidate}, catalog, [])
            self.assertEqual(affected, {'CORE-R01'})
            self.assertIsNone(untraced['server'])
            self.assertEqual(git.changed(code, evidence, candidate), {'old.py', 'new.py'})
            item.parts = {}
            affected, untraced = deliver._impact(product, git.resolve(docs, 'HEAD'),
                                                 {'server': candidate}, catalog, [])
            self.assertEqual(affected, set())
            self.assertIsNone(untraced['server'])
            from dsdd.storage import yaml_bytes
            (docs / 'specs').mkdir()
            map_file = docs / 'specs/_map.yaml'
            map_file.write_bytes(yaml_bytes({'baseline': {'server': 'f' * 40}}))
            missing_base = git.commit(docs, ['specs/_map.yaml'], 'missing baseline')
            _, untraced = deliver._impact(product, missing_base, {'server': candidate}, catalog, [])
            self.assertIsNone(untraced['server'])
            map_file.write_bytes(yaml_bytes({'baseline': {'server': candidate}}))
            equal_base = git.commit(docs, ['specs/_map.yaml'], 'equal baseline')
            _, untraced = deliver._impact(product, equal_base, {'server': candidate}, catalog, [])
            self.assertEqual(untraced['server'], [])

    def test_delivery_diagnoses_missing_trace_while_strict_spec_review_blocks(self):
        from tempfile import TemporaryDirectory
        from dsdd import git, specs
        with TemporaryDirectory() as temp:
            repo = Path(temp)
            git.run(repo, 'init', '-b', 'main')
            git.run(repo, 'config', 'user.name', 'Fixture')
            git.run(repo, 'config', 'user.email', 'fixture@example.test')
            (repo / 'service.py').write_text('value = 1\n')
            base = git.commit(repo, ['service.py'], 'evidence')
            (repo / 'service.py').unlink()
            git.run(repo, 'add', '-A')
            git.run(repo, 'commit', '-m', 'remove path')
            candidate = git.resolve(repo, 'HEAD')
            product = SimpleNamespace(resolve_repo=lambda name: SimpleNamespace(path=repo))
            item = SimpleNamespace(id='CORE-R01', kind='requirement',
                                   parts={'Evidence': (f'- **Evidence** (internal): server@{base} service.py:1',)})
            document = SimpleNamespace(items=[item])
            with self.assertRaisesRegex(Blocked, 'cannot be resolved'):
                specs.evidence(product, document, {'server': candidate})
            diagnostics = []
            specs.evidence(product, document, {'server': candidate}, diagnostics=diagnostics)
            self.assertEqual(len(diagnostics), 1)
            self.assertIn('cannot be resolved', diagnostics[0])

    def test_replaced_items_are_exempt_from_evidence_validation(self):
        from tempfile import TemporaryDirectory
        from dsdd import git, specs
        with TemporaryDirectory() as temp:
            repo = Path(temp)
            git.run(repo, 'init', '-b', 'main')
            git.run(repo, 'config', 'user.name', 'Fixture')
            git.run(repo, 'config', 'user.email', 'fixture@example.test')
            (repo / 'tokens.css').write_text('@media (prefers-color-scheme: dark) {}\n')
            base = git.commit(repo, ['tokens.css'], 'evidence')
            (repo / 'tokens.css').write_text(':root {}\n')
            candidate = git.commit(repo, ['tokens.css'], 'drop media query')
            product = SimpleNamespace(resolve_repo=lambda name: SimpleNamespace(path=repo))
            citation = f'- **Evidence** (internal): server@{base} tokens.css:1 · prefers-color-scheme'
            document = SimpleNamespace(items=[
                SimpleNamespace(id='NAV-R05', kind='requirement', parts={'Evidence': (citation,)}),
                SimpleNamespace(id='NAV-R06', kind='requirement', parts={'Evidence': (citation,)}),
            ])
            with self.assertRaisesRegex(Blocked, 'NAV-R05: evidence symbol'):
                specs.evidence(product, document, {'server': candidate})
            with self.assertRaisesRegex(Blocked, 'NAV-R06: evidence symbol'):
                specs.evidence(product, document, {'server': candidate}, replaced={'NAV-R05'})
            specs.evidence(product, document, {'server': candidate}, replaced={'NAV-R05', 'NAV-R06'})

    def test_delivery_preserves_unresolved_map_entries_and_reports_them(self):
        from tempfile import TemporaryDirectory
        from dsdd import git
        from dsdd.catalog import Catalog
        from dsdd.storage import yaml_bytes, yaml_data
        with TemporaryDirectory() as temp:
            root = Path(temp)
            docs, code = root / 'docs', root / 'server'
            for path in (docs, code):
                path.mkdir()
                git.run(path, 'init', '-b', 'main')
                git.run(path, 'config', 'user.name', 'Fixture')
                git.run(path, 'config', 'user.email', 'fixture@example.test')
                git.run(path, 'commit', '--allow-empty', '-m', 'base')
            (docs / 'specs').mkdir()
            original = {'id': 'old-entry', 'repo': 'server', 'path': 'missing.py', 'requirements': ['CORE-R99']}
            (docs / 'specs/_map.yaml').write_bytes(yaml_bytes({'spec_modules': {}, 'entries': [original]}))
            parent = git.commit(docs, ['specs/_map.yaml'], 'map')
            product = SimpleNamespace(root=docs, resolve_repo=lambda name: SimpleNamespace(path=code))
            delivery = SimpleNamespace(changes={}, plans=[], candidates={'server': git.resolve(code, 'HEAD')},
                                       catalog=Catalog({}), id='release', parent=parent, proposals=[],
                                       published_points={}, contracts={})
            diagnostics = []
            files = deliver._catalog_files(product, delivery, diagnostics)
            self.assertEqual(yaml_data(files['specs/_map.yaml'], 'map')['entries'], [original])
            self.assertIn('Map entry old-entry is missing in the candidate', diagnostics)

    def test_only_unique_identical_renamed_evidence_is_corrected(self):
        from tempfile import TemporaryDirectory
        from dsdd import git, specs
        with TemporaryDirectory() as temp:
            repo = Path(temp)
            git.run(repo, 'init', '-b', 'main')
            git.run(repo, 'config', 'user.name', 'Fixture')
            git.run(repo, 'config', 'user.email', 'fixture@example.test')
            (repo / 'old.py').write_text('def status():\n    return True\n')
            source = git.commit(repo, ['old.py'], 'source')
            git.run(repo, 'mv', 'old.py', 'new.py')
            git.run(repo, 'commit', '-m', 'rename')
            candidate = git.resolve(repo, 'HEAD')
            citation = f'server@{source} old.py:1 · status'
            content = (f'# CORE — Core\n\n## 4. Functional requirements\n\n'
                       f'### CORE-R01 · Status\n- **Statement:** Status exists.\n'
                       f'- **Evidence** (internal): {citation}\n\n'
                       f'Free text also mentions {citation}\n')
            product = SimpleNamespace(resolve_repo=lambda name: SimpleNamespace(path=repo))
            document = specs.parse(content, 'CORE.md')
            repaired, changes = deliver._repair_evidence_renames(product, document, {'server': candidate})
            self.assertEqual(len(changes), 1)
            self.assertIn(f'server@{candidate} new.py:1 · status', repaired)
            self.assertIn(f'Free text also mentions {citation}', repaired)
            (repo / 'copy.py').write_bytes((repo / 'new.py').read_bytes())
            ambiguous = git.commit(repo, ['copy.py'], 'add duplicate')
            repaired, changes = deliver._repair_evidence_renames(product, document, {'server': ambiguous})
            self.assertEqual(changes, [])
            self.assertEqual(repaired, content)

    def test_delivery_materializes_unique_evidence_fix_without_editing_source(self):
        from tempfile import TemporaryDirectory
        from dsdd import git
        from dsdd.catalog import Catalog, Effect
        with TemporaryDirectory() as temp:
            root = Path(temp)
            docs, code = root / 'docs', root / 'server'
            for path in (docs, code):
                path.mkdir()
                git.run(path, 'init', '-b', 'main')
                git.run(path, 'config', 'user.name', 'Fixture')
                git.run(path, 'config', 'user.email', 'fixture@example.test')
                git.run(path, 'commit', '--allow-empty', '-m', 'base')
            (code / 'old.py').write_text('def status():\n    return True\n')
            source = git.commit(code, ['old.py'], 'source')
            git.run(code, 'mv', 'old.py', 'new.py')
            git.run(code, 'commit', '-m', 'rename')
            candidate = git.resolve(code, 'HEAD')
            (docs / 'specs').mkdir()
            original = (f'# CORE — Core\n\n## 4. Functional requirements\n\n'
                        f'### CORE-R01 · Status\n- **Statement:** Status exists.\n'
                        f'- **Evidence** (internal): server@{source} old.py:1 · status\n')
            (docs / 'specs/CORE.md').write_text(original)
            parent = git.commit(docs, ['specs/CORE.md'], 'catalog')
            catalog = Catalog.read(docs, parent)
            item = catalog.items['CORE-R01']
            product = SimpleNamespace(root=docs, resolve_repo=lambda name: SimpleNamespace(path=code))
            delivery = SimpleNamespace(changes={item.id: Effect(item, item)}, plans=[],
                                       candidates={'server': candidate}, catalog=catalog, id='release',
                                       parent=parent, proposals=[], published_points={}, contracts={})
            diagnostics, corrections = [], []
            files = deliver._catalog_files(product, delivery, diagnostics, corrections)
            self.assertIn(f'server@{candidate} new.py:1 · status', files['specs/CORE.md'].decode())
            self.assertEqual(len(corrections), 1)
            self.assertEqual(diagnostics, [])
            self.assertEqual((docs / 'specs/CORE.md').read_text(), original)

    def test_data_phase_link_executes_against_real_git_candidate(self):
        import sys
        from tempfile import TemporaryDirectory
        from dsdd import git
        from dsdd.points import evaluate
        from dsdd.storage import Store
        from dsdd.tasks import _partial_points
        from dsdd.suite_runner.suites import Suite, execute
        from dsdd.workspace import Product, Repo
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo_path = root / 'repo'
            repo_path.mkdir()
            git.run(repo_path, 'init', '-b', 'main')
            git.run(repo_path, 'config', 'user.name', 'Fixture')
            git.run(repo_path, 'config', 'user.email', 'fixture@example.test')
            (repo_path / 'migrate.py').write_text(
                "def migrate(old):\n    return {'version': 2, 'name': old['name'], 'enabled': True}\n")
            (repo_path / 'legacy.json').write_text('{"version": 1, "name": "existing"}')
            (repo_path / 'verify.py').write_text(
                "import json\nfrom pathlib import Path\nfrom migrate import migrate\n"
                "old = json.loads(Path('legacy.json').read_text())\n"
                "new = migrate(old)\nassert new == {'version': 2, 'name': 'existing', 'enabled': True}\n"
                "Path('report.xml').write_text('<testsuite><testcase classname=\"Migration\" name=\"test_previous_data\"/></testsuite>')\n")
            candidate = git.commit(repo_path, ['verify.py', 'migrate.py', 'legacy.json'], 'test')
            repo = Repo('server', repo_path, 'refs/heads/main', 'python', ('API',))
            product = Product(repo_path, 'fixture', repo, {'server': repo}, 'Owner')
            suite = Suite('server', 'default', (sys.executable, 'verify.py'), (0,), ('report.xml',), (), (), (), True)
            plan = {'verification_parts': [], 'phases': [{'id': 'data', 'changes_data': True,
                'test_links': [{'repo': 'server', 'suite': 'default', 'classname': 'Migration', 'name': 'test_previous_data'}]}]}
            points = _partial_points(plan, {'cases': []}, 'server', 'API')
            attempt = execute(Store(root / 'state'), product, 'task', suite, {'server': candidate}, {})
            self.assertTrue(attempt['complete'])
            self.assertEqual(evaluate(points[0], {('server', 'default'): attempt}, {}), 'passed')
