from pathlib import Path
from unittest import mock
import os
import subprocess
import sys
import unittest

import yaml

from dsdd import storage
from dsdd.errors import Invalid

SRC = str(Path(__file__).resolve().parents[1] / "src")
NATIVE = hasattr(storage, "_NativeLoader")

CASES = {
    "scalars": "a: 1\nb: [x, 'y']\nc: {d: null}\nd: true\ne: 1.5\n",
    "date-stays-text": "day: 2026-01-02\nstamp: 2026-01-02T03:04:05Z\n",
    "alias": "base: &b {x: 1, y: [1, 2]}\ncopy: *b\n",
    "merge-key": "base: &b {x: 1, y: 2}\nitem:\n  <<: *b\n  z: 3\n",
    "int-keys": "1: one\n2: two\nname: n\n",
    "unicode": "name: ñandú\nlist:\n  - ☃\n",
    "multiline": "text: |\n  one\n  two\nfolded: >\n  a\n  b\n",
}

REJECTED = {
    "duplicate-key": "a: 1\na: 2\n",
    "merge-override": "base: &b {x: 1}\nitem:\n  <<: *b\n  x: 2\n",
    "duplicate-after-merge": "base: &b {x: 1}\nitem:\n  x: 2\n  <<: *b\nother: 1\nother: 2\n",
    "non-scalar-key": "? [1, 2]\n: v\n",
    "float-key": "1.5: v\n",
    "null-key": "~: v\n",
    "python-tag": "a: !!python/object/apply:os.system ['true']\n",
    "unknown-tag": "a: !custom 1\n",
    "unclosed-flow": "a: [1, 2\n",
    "bad-indent": "a:\n  b: 1\n c: 2\n",
    "tab-indent": "a:\n\tb: 1\n",
    "undefined-alias": "a: *missing\n",
    "unterminated-quote": "a: 'open\n",
    "invalid-utf8": b"a: \xff\xfe\n",
}

LOADERS = [("python", storage._PythonLoader)] + ([("native", storage._NativeLoader)] if NATIVE else [])


class YamlLoaderParityTests(unittest.TestCase):
    def load(self, loader, source):
        with mock.patch.object(storage, "_Loader", loader):
            return storage.yaml_data(source, "fixture")

    def test_selected_loader_matches_libyaml_availability(self):
        expected = storage._NativeLoader if NATIVE else storage._PythonLoader
        self.assertIs(storage._Loader, expected)
        self.assertEqual(NATIVE, bool(getattr(yaml, "__with_libyaml__", False)))

    def test_accepted_documents_load_identically(self):
        for name, source in CASES.items():
            with self.subTest(name):
                results = [self.load(loader, source) for _, loader in LOADERS]
                self.assertTrue(all(result == results[0] for result in results))
                for source_type in (source, source.encode()):
                    self.assertEqual(self.load(LOADERS[0][1], source_type), results[0])

    def test_dates_and_timestamps_remain_text(self):
        for label, loader in LOADERS:
            with self.subTest(label):
                data = self.load(loader, CASES["date-stays-text"])
                self.assertEqual(data, {"day": "2026-01-02", "stamp": "2026-01-02T03:04:05Z"})

    def test_aliases_and_merge_keys_expand(self):
        for label, loader in LOADERS:
            with self.subTest(label):
                self.assertEqual(self.load(loader, CASES["alias"])["copy"], {"x": 1, "y": [1, 2]})
                self.assertEqual(self.load(loader, CASES["merge-key"])["item"], {"x": 1, "y": 2, "z": 3})

    def test_rejected_documents_raise_the_domain_error(self):
        for name, source in REJECTED.items():
            for label, loader in LOADERS:
                with self.subTest(name=name, loader=label), self.assertRaises(Invalid) as caught:
                    self.load(loader, source)
                self.assertTrue(str(caught.exception).startswith("fixture: "))

    def test_non_mapping_documents_are_rejected(self):
        for source in ("- 1\n- 2\n", "just text\n", ""):
            for label, loader in LOADERS:
                with self.subTest(source=source, loader=label), self.assertRaises(Invalid):
                    self.load(loader, source)

    def test_python_fallback_when_libyaml_is_missing(self):
        # The selection happens at import time, so check it in a fresh interpreter.
        code = ("import yaml; yaml.__with_libyaml__ = False; from dsdd import storage; "
                "raise SystemExit(0 if storage._Loader is storage._PythonLoader else 1)")
        result = subprocess.run([sys.executable, "-c", code], env={**os.environ, "PYTHONPATH": SRC})
        self.assertEqual(result.returncode, 0)
