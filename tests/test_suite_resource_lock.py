"""Process-level tests for the shared suite resource authority."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
import uuid


class SuiteResourceLockTests(unittest.TestCase):
    def test_independent_states_serialize_and_interruption_releases(self):
        resource = 'fixture-' + uuid.uuid4().hex
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            worker = '''
import pathlib, sys, time
from dsdd.storage import Store, suite_resource_lock
store = Store(pathlib.Path(sys.argv[1]))
with suite_resource_lock(sys.argv[2]):
    pathlib.Path(sys.argv[3]).write_text("acquired")
    while not pathlib.Path(sys.argv[4]).exists(): time.sleep(.02)
'''
            env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'src'))
            first = subprocess.Popen([sys.executable, '-c', worker, str(root/'state1'), resource,
                                      str(root/'one'), str(root/'release')], env=env)
            second = None
            try:
                self.wait_for(root/'one')
                second = subprocess.Popen([sys.executable, '-c', worker, str(root/'state2'), resource,
                                           str(root/'two'), str(root/'release')], env=env)
                time.sleep(.3)
                self.assertFalse((root/'two').exists())
                first.terminate()
                first.wait(timeout=5)
                self.wait_for(root/'two')
                (root/'release').touch()
                self.assertEqual(second.wait(timeout=5), 0)
            finally:
                for process in (first, second):
                    if process is not None and process.poll() is None:
                        process.kill()
                        process.wait()

    def test_real_suite_execution_across_independent_states(self):
        from dsdd import git
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / 'repo'
            repo.mkdir()
            git.run(repo, 'init', '-b', 'main')
            git.run(repo, 'config', 'user.name', 'Fixture')
            git.run(repo, 'config', 'user.email', 'fixture@example.test')
            (repo / 'suite.py').write_text("""
import pathlib, sys, time
pathlib.Path(sys.argv[1]).write_text('started')
while not pathlib.Path(sys.argv[2]).exists(): time.sleep(.02)
pathlib.Path('report.xml').write_text('<testsuite><testcase name=\"ok\"/></testsuite>')
""")
            sha = git.commit(repo, ['suite.py'], 'fixture')
            resource = 'fixture-' + uuid.uuid4().hex
            worker = """
import pathlib, sys
from dsdd.storage import Store
from dsdd.suite_runner.suites import Suite, execute
from dsdd.workspace import Product, Repo
root = pathlib.Path(sys.argv[1]); repo = Repo('app', root, 'refs/heads/main', 'python', ('API',))
product = Product(root, 'fixture', repo, {'app': repo}, 'Fixture')
suite = Suite('app', 'check', (sys.executable, 'suite.py', sys.argv[4], sys.argv[5]), (0,), ('report.xml',), (), (sys.argv[6],), (), True)
result = execute(Store(pathlib.Path(sys.argv[2])), product, 'delivery', suite, {'app': sys.argv[3]}, {})
assert result['complete'], result
"""
            env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'src'))
            def run(state, marker):
                return subprocess.Popen([sys.executable, '-c', worker, str(repo), str(root/state), sha,
                                         str(root/marker), str(root/'release'), resource], env=env)
            first = run('state1', 'one')
            second = None
            try:
                self.wait_for(root/'one')
                second = run('state2', 'two')
                time.sleep(.3)
                self.assertFalse((root/'two').exists())
                (root/'release').touch()
                self.assertEqual(first.wait(timeout=10), 0)
                self.assertEqual(second.wait(timeout=10), 0)
                self.assertTrue((root/'two').exists())
            finally:
                for process in (first, second):
                    if process is not None and process.poll() is None:
                        process.kill()
                        process.wait()

    def wait_for(self, path):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if path.exists():
                return
            time.sleep(.02)
        self.fail(f'timed out waiting for {path.name}')
