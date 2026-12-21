import hashlib
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from docagent.library import Store
from docagent.sources import Sources,SourcePolicy
from docagent.scanning import Scans

try:
    import pymupdf
    from docagent.acquire import acquire
except ModuleNotFoundError:
    acquire=None


@unittest.skipIf(acquire is None,'Run native extraction tests in the app venv')
class ScanTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name);self.folder=self.base/'source';self.folder.mkdir()
        self.store=Store(self.base/'library')
        self.sources=Sources(self.store,SourcePolicy([str(self.folder)]))
        self.source=self.sources.save({'name':'Synthetic docs','source_type':'local','path':str(self.folder)})
        self.engine=Scans(self.sources);self.owner='test-worker';self.assertTrue(self.engine.lease(self.owner))

    def text(self,name='order.txt',number='PO-0001'):
        path=self.folder/name;path.write_text('PURCHASE ORDER\nPO No: '+number+'\nDate: November 18, 2026\nSupplier: Example Supply\nTotal: PHP 100.25')
        return path

    def run_scan(self,full=False):
        job=self.engine.queue(self.source['id'],full);self.engine.run(job['id'],self.owner)
        return self.engine.get(job['id'])

    def test_scan_speed_active_minutes_and_skips(self):
        self.text()
        self.text('second.txt','PO-0002')
        job=self.engine.queue(self.source['id'])
        identity=job['id']
        self.assertIsNone(job['average_gb_min'])
        with patch('docagent.scanning.time.monotonic',return_value=100) as clock:
            def pause_in_read(*args):
                clock.return_value=110
                self.engine.lease(self.owner)
                self.engine.pause(identity)
                clock.return_value=120
                return acquire(*args)
            with patch('docagent.acquire.acquire',side_effect=pause_in_read):
                self.engine.run(identity,self.owner)
            with self.store.db() as db:
                db.execute('UPDATE source_scan_files SET size=1000000000 WHERE scan_id=?',(identity,))
            clock.return_value=900
            paused=self.engine.get(identity)
            self.assertEqual(paused['status'],'Paused')
            self.assertEqual(paused['elapsed_seconds'],20)
            self.assertEqual(paused['average_gb_min'],3)
            self.assertFalse(paused['speed_estimated'])
            restored=Scans(self.sources)
            restored.resume(identity)
            clock.return_value=950
            original=restored.drain
            def finish():
                clock.return_value=990
                self.assertAlmostEqual(restored.get(identity)['average_gb_min'],1,places=5)
                original()
            with patch.object(restored,'drain',side_effect=finish):
                restored.run(identity,self.owner)
        self.assertEqual(restored.get(identity)['elapsed_seconds'],60)
        self.assertAlmostEqual(restored.get(identity)['average_gb_min'],1,places=5)
        skipped=self.run_scan()
        self.assertEqual(skipped['counts']['skipped'],2)
        self.assertEqual(skipped['average_gb_min'],0)

    def test_legacy_scan_speed_estimates(self):
        self.text()
        job=self.run_scan()
        with self.store.db() as db:
            db.execute('DELETE FROM source_scan_runtime')
            db.execute('UPDATE source_scan_jobs SET started=100,finished=220')
            db.execute('UPDATE source_scan_files SET size=3000000000')
        result=self.engine.get(job['id'])
        self.assertTrue(result['speed_estimated'])
        self.assertEqual(result['average_gb_min'],1.5)
        with self.store.db() as db:
            db.execute('UPDATE source_scan_jobs SET finished=started')
        self.assertIsNone(self.engine.get(job['id'])['average_gb_min'])

    def test_file_sizes_survive_skips_and_upgrade(self):
        from docagent import inventory
        self.text()
        self.text('duplicate.txt')
        (self.folder/'unreadable.exe').write_bytes(b'12345')
        (self.folder/'zero.exe').write_bytes(b'')
        expected = {f.name:f.stat().st_size for f in self.folder.iterdir()}
        for _ in range(2):
            job = self.run_scan()
            self.assertEqual({f['path']:f['size'] for f in job['files']}, expected)
            with self.store.db() as db:
                self.assertEqual({f['relative']:f['size'] for f in inventory.files(db)}, expected)
        with self.store.db() as db:
            db.execute("UPDATE source_scan_files SET size=NULL WHERE scan_id=? AND status='Skipped'", (job['id'],))
            db.execute("ALTER TABLE inventory DROP COLUMN size")
        with self.store.db() as db:
            inventory.initialize(db)
            sizes = {f['relative']:f['size'] for f in inventory.files(db)}
        self.assertEqual(sizes['order.txt'],expected['order.txt'])
        self.assertIsNone(sizes['unreadable.exe'])
        prior = self.engine.get(job['id'])
        self.assertEqual({f['path']:f['size'] for f in prior['files']}, sizes)

    def test_first_repeat_modified_full_and_original_integrity(self):
        path=self.text();before=path.read_bytes();mtime=path.stat().st_mtime_ns
        first=self.run_scan();self.assertEqual(first['status'],'Completed');self.assertEqual(first['counts']['successful'],1)
        self.assertEqual(path.read_bytes(),before);self.assertEqual(path.stat().st_mtime_ns,mtime)
        with patch.object(self.engine,'snapshot',side_effect=AssertionError('Unchanged file must not be reread')):
            repeat=self.run_scan()
        self.assertEqual(repeat['files'][0]['change_kind'],'unchanged');self.assertEqual(repeat['counts']['skipped'],1)
        path.write_text(path.read_text().replace('PO-0001','PO-0002'))
        changed=self.run_scan();self.assertEqual(changed['files'][0]['change_kind'],'modified')
        self.assertEqual(len(self.store.search()),2)
        full=self.run_scan(True);self.assertEqual(full['counts']['successful'],1);self.assertEqual(len(self.store.search()),2)

    def test_scan_items_and_incremental_cached_metadata_upgrade(self):
        import json
        from docagent.procurement import RULES_VERSION
        path=self.folder/'materials.txt'
        path.write_text('PURCHASE ORDER\nPO No: PO-0042\nItem | Qty | Unit | Description | Material | Unit Price | Amount\n1 | 2 | pc | Pump impeller | SS 304 | PHP 500 | PHP 1000\nGrand Total: PHP 1120\n12% VAT: PHP 120')
        before=path.read_bytes();first=self.run_scan();identity=first['files'][0]['document_id']
        row=self.store.get(identity);self.assertEqual(row['machine']['segments'][0]['line_items'][0]['material_specification']['raw'],'SS 304')
        self.assertEqual(row['machine']['segments'][0]['fields']['totals']['raw'],'PHP 1120')
        with self.store.db() as db:db.execute("UPDATE documents SET prompt_version='source-scan-1' WHERE id=?",(identity,))
        with patch.object(self.engine,'snapshot',side_effect=AssertionError('Metadata upgrade uses cached text')):
            second=self.run_scan()
        self.assertEqual(second['counts']['skipped'],1)
        self.assertEqual(self.store.get(identity)['prompt_version'],RULES_VERSION)
        self.assertEqual(path.read_bytes(),before)

    def test_unsupported_corrupted_pdf_and_independent_success(self):
        self.text();(self.folder/'ignored.exe').write_bytes(b'unsupported')
        (self.folder/'broken.pdf').write_bytes(b'%PDF-1.7\ncorrupted')
        result=self.run_scan();self.assertEqual(result['counts']['successful'],1)
        self.assertEqual(result['counts']['failed'],1);self.assertEqual(result['counts']['skipped'],1)
        self.assertEqual(result['counts']['discovered'],3)
        broken=next(f for f in result['files'] if f['path']=='broken.pdf');self.assertTrue(broken['error'])
        retry=self.run_scan();self.assertEqual(retry['counts']['failed'],1)
        self.assertFalse(any(r['status']=='Scan indexing' for r in self.store.search()))

    def test_mapped_root_is_scanned_by_its_resolved_location(self):
        # Simulate a mapped drive whose registered path resolves to a UNC share.
        alias = self.base / 'mapped'
        real_resolve = Path.resolve
        def resolve(path, *args, **kwargs):
            if path.is_relative_to(alias):
                path = self.folder / path.relative_to(alias)
            return real_resolve(path, *args, **kwargs)
        (self.folder / 'orders').mkdir()
        self.text('orders/order.txt')
        self.sources.policy = SourcePolicy([str(alias)])
        with patch.object(Path, 'resolve', resolve):
            self.source = self.sources.save(dict(name='Mapped', source_type='network',
                                                path=str(alias)), self.source['id'])
            with self.assertRaises(ValueError):
                self.sources.policy.validate(str(self.folder))
            result = self.run_scan()
            self.assertEqual(result['counts']['directory_errors'], 0, result['files'])
            self.assertEqual(result['counts']['successful'], 1)
            with self.assertRaises(ValueError):
                self.engine.safe_path(self.base, self.folder)

    def test_directory_access_denied_explains_the_problem(self):
        original = self.engine.safe_path
        def denied(path, root):
            if path == root:
                raise PermissionError()
            return original(path, root)
        with patch.object(self.engine, 'safe_path', denied):
            result = self.run_scan()
        self.assertIn('access denied', result['files'][0]['error'].lower())

    def test_inaccessible_file_does_not_stop_other_files(self):
        self.text('good.txt');bad=self.text('denied.txt','PO-0002')
        original=self.engine.snapshot
        def snapshot(path,*args):
            if path==bad:raise PermissionError('Read access denied')
            return original(path,*args)
        with patch.object(self.engine,'snapshot',side_effect=snapshot):result=self.run_scan()
        self.assertEqual(result['counts']['failed'],1);self.assertEqual(result['counts']['successful'],1)

    def test_duplicate_prevention_and_concurrent_queue_lease(self):
        first=self.text();(self.folder/'duplicate.txt').write_bytes(first.read_bytes())
        queued=self.engine.queue(self.source['id']);again=self.engine.queue(self.source['id'])
        self.assertEqual(queued['id'],again['id']);self.assertFalse(self.engine.lease('other-worker'))
        self.engine.run(queued['id'],self.owner)
        results=self.engine.get(queued['id']);self.assertEqual(results['counts']['successful'],2)
        self.assertEqual(len(self.store.search()),1)

    def test_pause_after_current_file_then_continue_after_restart(self):
        for i in range(3):
            self.text(f'order{i}.txt', f'PO-010{i}')
        job = self.engine.queue(self.source['id'], full=True)
        identity = job['id']
        def pause_in_read(*args):
            self.engine.pause(identity)
            return acquire(*args)
        with patch('docagent.acquire.acquire', side_effect=pause_in_read):
            self.engine.run(identity, self.owner)
        paused = self.engine.get(identity)
        self.assertEqual(paused['status'], 'Paused')
        self.assertIsNone(paused['finished'])
        self.assertEqual(paused['counts']['successful'], 1)
        completed = paused['files'][0]
        restored = Scans(Sources(Store(self.base/'library'), SourcePolicy([str(self.folder)])))
        self.assertEqual(restored.queue(self.source['id'])['id'], identity)
        restored.run(identity, self.owner)
        self.assertEqual(restored.get(identity)['status'], 'Paused')
        self.assertEqual(restored.resume(identity)['status'], 'Queued')
        with patch.object(restored, 'snapshot', wraps=restored.snapshot) as snapshot:
            restored.run(identity, self.owner)
        result = restored.get(identity)
        self.assertEqual(snapshot.call_count, 2)
        self.assertEqual(result['status'], 'Completed')
        self.assertEqual(result['counts']['successful'], 3)
        self.assertIn(completed, result['files'])
        self.assertEqual(restored.resume(identity)['status'], 'Completed')

    def test_queued_pause_and_cancel(self):
        identity = self.engine.queue(self.source['id'])['id']
        self.assertEqual(self.engine.pause(identity)['status'], 'Paused')
        self.sources.set_enabled(self.source['id'], False)
        with self.assertRaises(ValueError):
            self.engine.resume(identity)
        self.assertEqual(self.engine.cancel(identity)['status'], 'Cancelled')
        self.engine.run(identity, self.owner)
        self.assertEqual(self.engine.resume(identity)['status'], 'Cancelled')

    def test_resume_interrupted_and_cancel(self):
        path=self.text();job=self.engine.queue(self.source['id'])
        with self.store.db() as db:db.execute("UPDATE source_scan_jobs SET status='Running' WHERE id=?",(job['id'],))
        self.engine.result(job,path.name,'new','Pending')
        restored=Scans(Sources(Store(self.base/'library'),SourcePolicy([str(self.folder)])))
        restored.run(job['id'],self.owner)
        self.assertEqual(restored.get(job['id'])['counts']['successful'],1)
        self.assertEqual(len(self.store.search()),1)
        next_job=restored.queue(self.source['id']);restored.cancel(next_job['id'])
        self.assertEqual(restored.get(next_job['id'])['status'],'Cancelled')

    def test_nested_folder_and_path_escape(self):
        nested=self.folder/'sub';nested.mkdir();self.text('sub/order.txt')
        outside=self.base/'outside';outside.mkdir();(outside/'secret.txt').write_text('Do not read')
        link=self.folder/'escape'
        try:link.symlink_to(outside,target_is_directory=True)
        except OSError:pass
        result=self.run_scan();self.assertEqual(result['counts']['successful'],1)
        self.assertFalse(any('secret.txt' in f['path'] for f in result['files']))
        with self.assertRaises(ValueError):self.engine.safe_path(outside,self.folder)

    def test_native_pdf_xlsx_docx(self):
        doc=pymupdf.open();page=doc.new_page();page.insert_text((40,40),'INVOICE\nInvoice No: INV-0001\nDate: November 18, 2026');doc.save(self.folder/'invoice.pdf');doc.close()
        from openpyxl import Workbook
        wb=Workbook();wb.active.append(['PURCHASE ORDER']);wb.active.append(['PO No','PO-0002']);wb.save(self.folder/'order.xlsx');wb.close()
        from docx import Document
        doc=Document();doc.add_paragraph('QUOTATION');doc.add_paragraph('Quotation No: QT-0003');doc.save(self.folder/'quote.docx')
        result=self.run_scan();self.assertEqual(result['counts']['successful'],3)
        for file in result['files']:
            document=self.store.get(file['document_id']);self.assertTrue(document['sources']);self.assertEqual(document['review_status'],'Pending')

    def test_first_file_searchable_before_second_snapshot(self):
        from docagent import documents_api, files_api
        library = documents_api.DocumentLibrary(self.store)
        self.text('first.txt', 'PO-1001')
        self.text('second.txt', 'PO-1002')
        snapshot = self.engine.snapshot
        visible = []

        def record_search(*args):
            visible.append(files_api.search(q='Supply')['total'])
            return snapshot(*args)

        with patch.object(documents_api, 'library', library), patch.object(files_api, 'store', self.store), patch.object(
                self.engine, 'snapshot', side_effect=record_search):
            result = self.run_scan()
        self.assertEqual(visible, [0, 1])
        self.assertEqual(result['counts']['successful'], 2)

    def test_inventory_before_read_and_report_by_source_path(self):
        from io import BytesIO
        from openpyxl import load_workbook
        from docagent import files_api, inventory

        self.text('=order.txt')
        self.text('copy.txt')
        (self.folder/'broken.pdf').write_bytes(b'%PDF-1.7')
        with self.store.db() as db:
            db.executemany('INSERT INTO tag_rules VALUES (?,?,?)', [
                ('keyword', 'example', 'EX'), ('regex', r'PO-\d+', 'Order')])

        inventory_sizes = []
        def inspect_inventory(*args):
            with self.store.db() as db:
                rows = list(inventory.files(db))
            inventory_sizes.append(len(rows))
            self.assertTrue(all(row['digest'] for row in rows))
            return acquire(*args)

        with patch('docagent.acquire.acquire', side_effect=inspect_inventory):
            result = self.run_scan()
        self.assertEqual(inventory_sizes[0], 1)
        self.assertEqual(result['counts']['successful'], 2)
        self.run_scan()
        with patch.object(files_api, 'store', self.store):
            report = load_workbook(BytesIO(files_api.report().body))
        self.assertEqual(report['Summary']['B7'].value, 3)
        rows = list(report['Files'].values)[1:]
        self.assertEqual(len(set(row[7] for row in rows)), 3)
        self.assertEqual(len(set(row[8] for row in rows)), 2)
        self.assertEqual(report['Files']['A2'].data_type, 's')
        self.assertEqual(set(rows[0][-1].split(', ')), {'EX', 'Order'})
        self.assertEqual(rows[1][1], inventory.FAILED)
        self.assertTrue(rows[1][6])

    def test_mid_scan_cancellation_and_stale_worker_fencing(self):
        self.text('a.txt');self.text('b.txt','PO-0002')
        job=self.engine.queue(self.source['id']);original=self.engine.file
        def file_then_cancel(*args):
            original(*args);self.engine.cancel(job['id'])
        with patch.object(self.engine,'file',side_effect=file_then_cancel):self.engine.run(job['id'],self.owner)
        result=self.engine.get(job['id']);self.assertEqual(result['status'],'Cancelled')
        self.assertLessEqual(result['counts']['successful'],1)
        with self.store.db() as db:db.execute('UPDATE source_scan_lease SET owner=?',('new-worker',))
        from docagent.scanning import LeaseLost
        with self.assertRaises(LeaseLost):self.engine.result(job,'bad.txt','new','Indexed')
