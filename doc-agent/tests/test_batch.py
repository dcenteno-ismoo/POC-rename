from datetime import date
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from openpyxl import Workbook, load_workbook
from fastapi import HTTPException, UploadFile

from docagent import batch, inventory, files_api as api
from docagent.library import Store
from docagent.record import sha256_file


class DateTests(TestCase):
    def test_document_date_wins(self):
        record = batch.dates("Due date: 2026-09-30\nSO date: August 22, 2026\nPrinted: 2026-09-14")
        self.assertEqual(record['date'], '2026-08-22')
        self.assertEqual(record['due'], '2026-09-30')
        self.assertEqual(batch.dates('Issue date:\n2026-05-17')['date'], '2026-05-17')

    def test_no_guess(self):
        for text in ('', 'Date: 04/05/2026', 'Due date: 2026-06-14',
                     'PO date: 2026-01-10\nPO date: 2026-01-11', 'Delivery date:\n2026-06-14'):
            self.assertEqual(batch.dates(text)['date'], '', text)

    def test_grid(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'snapshot'
            book = Workbook()
            book.active.append(['Date', 'Code'])
            book.active.append([date(2026, 2, 17), 15])
            book.active['B2'].number_format = '0000'
            book.save(path)
            self.assertEqual(batch.workbook(path)['Sheet'][1], ['2026-02-17', '0015'])


class BatchTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root)
        for change in (patch.object(api, 'store', self.store), patch.object(api.config, 'OUT_DIR', self.root)):
            change.start()
            self.addCleanup(change.stop)
        self.snapshot = self.root / 'snapshot'
        self.snapshot.write_bytes(b'Original')
        self.digest = sha256_file(self.snapshot)
        with self.store.db() as db:
            inventory.initialize(db)
            db.execute('CREATE TABLE batch_settings (id INTEGER PRIMARY KEY, data TEXT)')
            db.execute('CREATE TABLE document_search (document_id TEXT, text TEXT)')
            db.execute('INSERT INTO document_search VALUES (?,?)', ('a', 'Purchase order\nPO date: 2026-02-17'))
            db.execute("INSERT INTO documents(id,version,filename,path) VALUES ('a','1','original.pdf',?)",
                       (str(self.snapshot),))
            for key in ('one', 'two'):
                db.execute('INSERT INTO inventory(id,relative,root,digest,state,document_id) VALUES (?,?,?,?,?,?)',
                           (key, key + '.pdf', str(self.root), self.digest, inventory.READY, 'a'))

    def item(self, key='one', name='out.pdf'):
        return api.Approval(id=key, state=inventory.READY, digest=self.digest, folder='2026/PO', filename=name)

    def test_rule_sample_text(self):
        with self.store.db() as db:
            db.execute("INSERT INTO tag_rules VALUES ('keyword','Caltex','CTX')")
        item = api.test_input(None, 'SO date: 2026-08-19\nClient: Caltex', 'Orders/test.pdf', '')
        self.assertEqual(item['type'], 'Sales order')
        self.assertEqual(item['date'], '2026-08-19')
        self.assertEqual(item['tags'], ['CTX'])
        self.assertEqual(item['currentFolder'], 'Orders')
        self.assertEqual(len(api.listing()['files']), 2)
        with self.assertRaises(HTTPException):
            api.test_input(None, 'Text', '../outside.txt', '')

    def test_rule_sample_workbook(self):
        stream = BytesIO()
        book = Workbook()
        book.active.append(['SO date', date(2026, 8, 19)])
        book.save(stream)
        stream.seek(0)
        upload = UploadFile(file=stream, filename='order.xlsx')
        with patch.object(api.config, 'WORK_DIR', self.root):
            item = api.test_input(upload, '', 'Sales/North/order.xlsx', '')
        self.assertEqual(item['currentFolder'], 'North')
        self.assertEqual(item['book']['Sheet'][0][1], '2026-08-19')
        self.assertEqual(item['type'], 'Sales order')
        self.assertFalse((self.root / 'ocr-cache-v3').exists())
        self.assertEqual(len(api.listing()['files']), 2)

    def test_file_actions(self):
        details = api.file_details('document', 'a')
        self.assertIn('Purchase order', details['text'])
        self.assertEqual(len(details['locations']), 2)
        source = self.root / 'one.pdf'
        source.write_bytes(b'Original')
        self.assertEqual(api.explorer_path('one', 'source'), source)
        api.approve(api.Batch(items=[self.item()]))
        item = api.file_details('file', 'one')
        self.assertEqual([p['target'] for p in item['locations']], ['source', 'output'])
        self.assertEqual(api.explorer_path('one', 'output').read_bytes(), b'Original')
        self.assertEqual(api.history()[0]['files'][0]['id'], 'one')

    def test_unavailable_and_untracked_paths(self):
        for key, target in [('one','source'), ('one','output'), ('one','other'), ('missing','source')]:
            with self.assertRaises(HTTPException):
                api.explorer_path(key, target)
        with self.store.db() as db:
            db.execute('UPDATE inventory SET output=? WHERE id=?', (str(self.snapshot), 'two'))
        with self.assertRaises(HTTPException):
            api.explorer_path('two', 'output')

    def test_draft_membership_and_limit(self):
        api.change_batch_size(api.BatchPreference(size=1))
        files = [api.DraftFile(id=k, digest=self.digest) for k in ('one', 'two')]
        with self.assertRaises(HTTPException):
            api.create_draft(api.Draft(files=files))
        self.assertEqual(api.listing()['batchSize'], 1)
        first = api.create_draft(api.Draft(name='Orders', files=files[:1]))
        identity = first['id']
        with self.assertRaises(HTTPException):
            api.create_draft(api.Draft(files=files[:1]))
        with self.assertRaises(HTTPException):
            api.approve(api.Batch(draft=identity, items=[self.item('two')]))
        self.assertEqual(api.listing()['drafts'][0]['ids'], ['one'])
        result = api.approve(api.Batch(draft=identity, items=[self.item()]))
        self.assertTrue(result[0]['output'])
        self.assertEqual(api.history()[0]['name'], 'Orders')
        self.assertEqual(api.listing()['drafts'], [])
        with self.assertRaises(HTTPException):
            api.create_draft(api.Draft(files=files[:1]))
        self.assertEqual(next(f for f in api.listing()['files'] if f['id']=='two')['state'],inventory.READY)

    def test_partial_batch_and_discard(self):
        files = [api.DraftFile(id=k, digest=self.digest) for k in ('one', 'two')]
        draft = api.create_draft(api.Draft(files=files))
        api.change_batch_size(api.BatchPreference(size=1))
        with self.assertRaises(HTTPException):
            api.approve(api.Batch(draft=draft['id'], items=[self.item(), self.item('two','b.pdf')]))
        api.approve(api.Batch(draft=draft['id'],items=[self.item()]))
        self.assertEqual(api.listing()['drafts'][0]['ids'], ['two'])
        api.discard_draft(draft['id'])
        self.assertEqual(api.listing()['drafts'], [])
        self.assertTrue(api.create_draft(api.Draft(files=files[1:])))

    def test_real_batch(self):
        api.save_settings({'patterns': []})
        data = api.batch_data()
        self.assertEqual(data['settings']['patterns'], [])
        self.assertEqual(data['files'][0]['date'], '2026-02-17')
        request = api.Batch(items=[self.item(), self.item('two', 'b.pdf')])
        for result in api.approve(request):
            self.assertEqual(Path(result['output']).read_bytes(), self.snapshot.read_bytes())
        saved = api.history()
        self.assertEqual(len(saved), 1)
        self.assertEqual(len(saved[0]['files']), 2)
        self.assertEqual(saved[0]['failed'], 0)
        with patch.object(api, 'publish') as copy:
            repeated = api.approve(request)
            copy.assert_not_called()
        self.assertTrue(all(r['status']=='Skipped' and not r['error'] for r in repeated))
        self.assertEqual(api.history()[0]['skipped'], 2)
        self.assertEqual(api.history()[0]['failed'], 0)
        self.assertTrue(all(f['state'] == inventory.RENAMED for f in api.batch_data()['files']))

    def test_mixed_results_and_repeated_draft(self):
        files = [api.DraftFile(id=k, digest=self.digest) for k in ('one', 'two')]
        draft = api.create_draft(api.Draft(name='Invoices', files=files))
        first = api.Batch(draft=draft['id'], items=[self.item()])
        api.approve(first)
        conflict = self.root / 'Docs/2026/PO/b.pdf'
        conflict.write_bytes(b'Keep this')
        result = api.approve(api.Batch(draft=draft['id'], items=[self.item(),self.item('two','b.pdf')]))
        self.assertEqual([r['status'] for r in result], ['Skipped', 'Failed'])
        self.assertEqual(conflict.read_bytes(), b'Keep this')
        recent = api.history()[0]
        self.assertEqual((recent['succeeded'],recent['failed'],recent['skipped']), (0,1,1))
        self.assertEqual(api.listing()['drafts'][0]['ids'], ['two'])
        book = load_workbook(BytesIO(api.report().body))
        self.assertEqual(list(book['Rename batches'].values)[1][3:], (2,0,1,1))
        self.assertEqual({r[3] for r in list(book['Rename results'].values)[1:]},
                         {'Succeeded', 'Failed', 'Skipped'})
        self.assertEqual(api.approve(first)[0]['status'], 'Skipped')

    def test_different_digest_is_not_skipped(self):
        api.approve(api.Batch(items=[self.item()]))
        item = self.item()
        item.digest = 'changed'
        result = api.approve(api.Batch(items=[item]))[0]
        self.assertEqual(result['status'], 'Failed')

    def test_old_history_migrates(self):
        with self.store.db() as db:
            db.execute('DROP TABLE rename_history')
            db.execute('CREATE TABLE rename_history(batch_id,created,original,output,error)')
            db.execute("INSERT INTO rename_history VALUES ('old','yesterday','a','b',NULL)")
            db.execute("INSERT INTO rename_history VALUES ('old','yesterday','c',NULL,'failed')")
            inventory.initialize(db)
        old = api.history()[0]
        self.assertEqual((old['succeeded'], old['failed'], old['skipped']), (1, 1, 0))

    def test_collision_and_change(self):
        with self.assertRaises(HTTPException):
            api.approve(api.Batch(items=[self.item(), self.item('two','OUT.pdf')]))
        target = self.root / 'Docs/2026/PO/out.pdf'
        target.parent.mkdir(parents=True)
        target.write_bytes(b'Existing')
        self.assertTrue(api.approve(api.Batch(items=[self.item()]))[0]['error'])
        self.assertEqual(target.read_bytes(), b'Existing')
        self.snapshot.write_bytes(b'Changed')
        self.assertTrue(api.approve(api.Batch(items=[self.item('two','new.pdf')]))[0]['error'])
        self.assertFalse(target.with_name('new.pdf').exists())

    def test_conditional_tag_is_shared_and_can_be_removed(self):
        api.save_settings({'conditionalTags': {'CTX': {}}, 'matches': [
            dict(tag='CTX', id=key, digest=self.digest) for key in ('one', 'two')]})
        with self.store.db() as db:
            inventory.tag_document(db, 'a', 'example')
            self.assertEqual([row['tags'] for row in inventory.files(db)], ['CTX', 'CTX'])
        api.save_settings({'conditionalTags': {}})
        with self.store.db() as db:
            self.assertTrue(all(not row['tags'] for row in inventory.files(db)))

    def test_invalid_paths(self):
        for folder, name in [('../escape','a.pdf'), ('C:/bad','b.pdf'), ('ok','../escape.pdf'),
                             ('ok','test.exe'), ('ok','CON.pdf'), ('ok','file:stream.pdf')]:
            with self.assertRaises(ValueError):
                batch.destination(self.root, folder, name, 'scan.pdf')
