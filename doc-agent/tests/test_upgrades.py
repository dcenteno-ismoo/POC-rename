"""Exercise real workspace migration only inside disposable directories."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from docagent import upgrades


class WorkspaceUpgrades(TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix='RICH upgrade ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.library, self.training = [self.root / n for n in upgrades.DATABASES]
        self.library.parent.mkdir(parents=True)
        self.backups = self.root / 'work' / 'upgrade-backups'

    def execute(self, path, sql):
        with closing(sqlite3.connect(path)) as db, db:
            return db.execute(sql).fetchall()

    def child(self, script, expected=0):
        env = {k:v for k,v in os.environ.items() if not k.startswith('DOCAGENT_')}
        env['DOCAGENT_ROOT'] = str(self.root)
        result = subprocess.run([sys.executable, '-c', script], env=env,
                                cwd=Path(__file__).resolve().parents[1], capture_output=True,
                                text=True, timeout=90)
        self.assertEqual(result.returncode, expected, result.stderr)

    def test_previous_workspace_and_second_launch(self):
        self.child("""
from docagent import config
from docagent.library import Store
from docagent.documents import DocumentLibrary
from docagent.sources import Sources, SourcePolicy
from docagent.scanning import Scans
folder = config.ROOT/'docs'
folder.mkdir()
(folder/'order.txt').write_text('PURCHASE ORDER PO-1234')
store = Store(config.WORK_DIR/'library')
DocumentLibrary(store)
sources = Sources(store,SourcePolicy([str(folder)]))
src = sources.save(dict(name='Purchasing',source_type='local',path=str(folder)))
scans = Scans(sources)
scans.lease('test')
scans.run(scans.queue(src['id'])['id'],'test')
with store.db() as db:
    db.execute('CREATE TABLE batch_settings(id INTEGER PRIMARY KEY, data TEXT)')
    db.execute('INSERT INTO batch_settings VALUES (1,?)', ('{"patterns":[]}',))
    db.execute("INSERT INTO tag_rules VALUES ('keyword','Caltex','CTX')")
    db.execute("UPDATE inventory SET state='Rename Success',output='copy.txt'")
    db.execute("INSERT INTO rename_history(batch_id,original,output,status) VALUES ('1','order.txt','copy.txt','Succeeded')")
    db.execute("INSERT INTO classification_books VALUES ('1','Book','today','{}')")
    db.execute('PRAGMA user_version=7')
""")
        self.execute(self.training, 'CREATE TABLE examples(id TEXT PRIMARY KEY, approved INTEGER)')
        self.execute(self.training, "INSERT INTO examples VALUES ('example',1)")
        for name in upgrades.SETTINGS:
            (self.root / name).write_text('{}')
        tables = ['documents','inventory','project_sources','source_file_state','source_scan_jobs',
                  'rename_history','classification_books','batch_settings','tag_rules']
        before = {t:self.execute(self.library, 'SELECT * FROM '+t) for t in tables}
        self.assertTrue(all(before.values()))
        self.assertEqual(self.execute(self.library, 'SELECT status FROM documents'), [('Completed',)])
        self.child('import docagent.web')
        self.child('import docagent.web')
        folder, = self.backups.iterdir()
        for name in upgrades.SETTINGS:
            self.assertEqual((folder / name).read_text(), '{}')
        for t in tables:
            self.assertEqual(before[t], self.execute(self.library, 'SELECT * FROM '+t))
        self.assertEqual(self.execute(self.library, 'PRAGMA user_version'), [(7,)])
        self.assertEqual(self.execute(self.training, 'SELECT id,archived FROM examples'), [('example',1)])
        self.assertEqual(self.execute(folder / upgrades.DATABASES[1], 'SELECT * FROM examples'), [('example',1)])
        self.child("""
from docagent import web, files_api
assert len([r for r in files_api.rule_versions() if r['id']>0]) == 2
assert any(r['kind']=='Document Type · v1' for r in files_api.rule_versions())
files_api.save_classification({'rules':[]})
files_api.save_classification({'rules':[]})
files_api.save_classification({'rules':[], 'fallback':False})
versions = [r for r in files_api.rule_versions() if r['id']>0]
assert len(versions)==4
assert b'true' in files_api.export_version(versions[1]['id']).body
""")

    def test_failed_backup_stops_before_migration(self):
        self.execute(self.library, 'CREATE TABLE documents(id)')
        with patch.object(upgrades, '_copy_db', side_effect=OSError('disk full')):
            with self.assertRaisesRegex(RuntimeError, 'disk full'):
                with upgrades.protect(self.root):
                    self.fail('migration ran')
        self.assertFalse((self.root/'work/workspace-version.json').exists())

    def test_loss_or_exception_restores_both_databases(self):
        for path in (self.library, self.training):
            self.execute(path, 'CREATE TABLE documents(id)')
            self.execute(path, 'INSERT INTO documents VALUES (42)')
        for fail in (True, False):
            with self.assertRaisesRegex(RuntimeError, 'Previous databases restored'):
                with upgrades.protect(self.root):
                    for path in (self.library, self.training):
                        self.execute(path, 'DELETE FROM documents')
                    if fail:
                        raise ValueError('simulate migration failure')
            for path in (self.library, self.training):
                self.assertEqual(self.execute(path, 'SELECT * FROM documents'), [(42,)])

    def test_interrupted_upgrade_restores_wal_and_retries(self):
        self.child("""
import os, sqlite3
from pathlib import Path
from docagent import upgrades
root = Path(os.environ['DOCAGENT_ROOT'])
db = sqlite3.connect(root / upgrades.DATABASES[0])
db.execute('PRAGMA journal_mode=WAL')
db.execute('CREATE TABLE documents(id)')
db.execute('INSERT INTO documents VALUES (1)')
db.commit()
with upgrades.protect(root):
    db.execute('DELETE FROM documents')
    db.commit()
    os._exit(11)
""", 11)
        with upgrades.protect(self.root) as changed:
            self.assertTrue(changed)
            self.assertEqual(self.execute(self.library, 'SELECT * FROM documents'), [(1,)])

    def test_no_repeat_upgrade_or_downgrade(self):
        with upgrades.protect(self.root, '1.2.3'):
            self.execute(self.library, 'CREATE TABLE documents(id)')
        with upgrades.protect(self.root, '1.2.3') as changed:
            self.assertFalse(changed)
        self.assertFalse(self.backups.exists())
        with self.assertRaisesRegex(RuntimeError, 'newer'):
            with upgrades.protect(self.root, '1.2.2'):
                self.fail('downgrade ran')
        self.library.rename(self.root/'missing')
        with self.assertRaisesRegex(RuntimeError, 'Missing workspace'):
            with upgrades.protect(self.root, '1.2.4'):
                self.fail('empty workspace created')
