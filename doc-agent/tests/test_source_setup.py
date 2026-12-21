import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from docagent import source_setup as setup
from docagent.library import Store
from docagent.sources import Sources, SourcePolicy


class FirstRunTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.store = Store(self.base / 'workspace')
        self.paths = [str(self.base / name) for name in ['Orders', 'Client Files']]
        for path in self.paths:
            Path(path).mkdir()
        environment = patch.dict(os.environ, DOCAGENT_SOURCE_ROOTS='[]')
        environment.start()
        self.addCleanup(environment.stop)

    def test_setup_survives_reopen_without_scan(self):
        self.assertTrue(setup.needs_setup(self.store))
        setup.configure(self.store, self.paths)
        reopened = Store(self.base / 'workspace')
        self.assertFalse(setup.needs_setup(reopened))
        self.assertEqual(setup.roots(reopened), self.paths)
        sources = Sources(reopened, SourcePolicy(setup.roots(reopened)))
        self.assertEqual(len(sources.list()), 2)
        self.assertTrue(all(s['last_scan_at'] is None for s in sources.list()))
        with self.assertRaises(ValueError):
            setup.configure(reopened, [str(self.base)])

    def test_reject_invalid_without_partial_save(self):
        for path in ['relative', self.paths[0], str(self.base / 'absent')]:
            with self.assertRaises(ValueError):
                setup.configure(self.store, [self.paths[0], path])
            self.assertTrue(setup.needs_setup(self.store))
        setup.configure(self.store, self.paths, register=False)
        sources = Sources(self.store, SourcePolicy(setup.roots(self.store)))
        self.assertEqual(sources.list(), [])

    def test_admin_precedence(self):
        for value in ['not JSON', json.dumps(self.paths)]:
            with patch.dict(os.environ, DOCAGENT_SOURCE_ROOTS=value):
                self.assertFalse(setup.needs_setup(self.store))
                with self.assertRaises(ValueError):
                    setup.configure(self.store, [str(self.base)])

    def test_existing_registration_is_preserved(self):
        sources = Sources(self.store, SourcePolicy(self.paths))
        row = sources.save(dict(path=self.paths[0], name='Existing', source_type='local', enabled=False))
        setup.configure(self.store, self.paths)
        self.assertEqual(len(sources.list()), 2)
        self.assertFalse(sources.get(row['id'])['enabled'])
