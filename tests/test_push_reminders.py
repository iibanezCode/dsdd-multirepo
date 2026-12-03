from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

from dsdd import git, workspace


class PushReminderTests(TestCase):
    def test_only_repositories_with_remotes_are_reported_without_network(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repos = {}
            for name in ('docs', 'server'):
                path = root / name
                path.mkdir()
                git.run(path, 'init', '-b', 'main')
                repos[name] = SimpleNamespace(path=path)
            git.run(repos['docs'].path, 'remote', 'add', 'origin', 'https://example.invalid/repo.git')
            product = SimpleNamespace(resolve_repo=lambda name: repos[name])
            self.assertEqual(workspace.push_reminders(product, ['server', 'docs', 'docs']),
                             [{'repo': 'docs', 'remotes': ['origin']}])
