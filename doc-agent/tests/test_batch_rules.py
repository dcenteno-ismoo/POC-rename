import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory, SpooledTemporaryFile
from unittest.mock import patch

from fastapi import HTTPException
from docagent import batch_rules, files_api as api, documents_api, inventory
from docagent.library import Store
from docagent.scanning import Scans
from docagent.sources import SourcePolicy, Sources


class BatchExcelTests(unittest.TestCase):
    def test_snapshot_and_filters(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = Store(root/'data')
            library = documents_api.DocumentLibrary(store)
            folder = root/'docs'
            folder.mkdir()
            for i in range(2):
                (folder/f'order{i}.txt').write_text('Delivery receipt\nCALTEX\nCreation Date: 2026-12-15\nPump')
            sources = Sources(store, SourcePolicy([str(folder)]))
            src = sources.save(dict(name='Orders',source_type='local',path=str(folder)))
            scans = Scans(sources)
            scans.lease('test')
            scans.run(scans.queue(src['id'])['id'],'test')
            with store.db() as db:
                db.execute('CREATE TABLE batch_settings (id INTEGER PRIMARY KEY,data TEXT)')
                files = [api.DraftFile(**f) for f in inventory.files(db)]
            with patch.object(api,'store',store),patch.object(documents_api,'library',library):
                with SpooledTemporaryFile() as upload:
                    upload.write(batch_rules.template())
                    upload.seek(0)
                    rules = batch_rules.parse(upload)
                rules['Material']=[['PUMP','pump']]
                first=api.create_batch(api.Draft(name='First',files=files[:1]), rules)['id']
                rules['Client Code'][0][0]='SECOND'
                other=api.Draft(name='Second',files=files[1:])
                with self.assertRaises(HTTPException):
                    api.create_batch(other,{'Creation Date':[['$1','regex:(Pump)']]})
                self.assertEqual(len(api.listing()['drafts']),1)
                second=api.create_batch(other,rules)['id']
                self.assertEqual(api.search(book=second,client='CTX')['total'],0)
                self.assertEqual(api.search(book=second,client='second')['total'],1)
                result=api.search(book=first,client='ctx',created='2026-12-15',kind='Delivery receipt',q='pump')
                self.assertEqual(result['total'],1)
                self.assertEqual(result['items'][0]['classifications'][0]['name'],'First')
                item=next(f for f in api.batch_data(first)['files'] if f['id']==files[0].id)
                self.assertEqual(item['batchFields']['Material'],'PUMP')
                self.assertEqual(item['batchClient'],'CTX')
                self.assertEqual(item['creationDate'],'2026-12-15')
                api.discard_draft(second)
                self.assertEqual(api.search(book=second)['total'],0)
                self.assertEqual(api.search(book=first)['total'],1)
