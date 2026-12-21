from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi import HTTPException

from docagent import files_api, documents_api, inventory, classification
from docagent.library import Store
from docagent.sources import SourcePolicy, Sources
from docagent.scanning import Scans


def receipt():
    return dict(name='Delivery receipt', code='DR', join='AND', conditions=[
        dict(source='filename', op='regex', value=r'^dr-\d+'),
        dict(source='text', op='contains', value='received'),
        dict(source='text', op='excludes', value='cancelled')])


class ClassificationTests(TestCase):
    def test_priority_and_fallback(self):
        first = receipt()
        second = dict(receipt(), name='Shipment', code='SHIP', join='OR')
        model = classification.Classifier(dict(rules=[first,second]))
        self.assertEqual(model.kind('Received','DR-123.pdf'), first['name'])
        self.assertEqual(model.kind('Received, cancelled','DR-123.pdf'), second['name'])
        first['enabled'] = False
        data = dict(rules=[first])
        self.assertEqual(classification.Classifier(data).kind('Invoice\nReceived','DR-123.pdf'),'Invoice')
        self.assertEqual(classification.Classifier(dict(data,fallback=False)).kind('Invoice','x.pdf'),'Other')

    def test_reject_ambiguous_and_invalid_rules(self):
        invalid = receipt()
        invalid['conditions'][0]['value'] = '('
        for rules in ([invalid], [receipt(),receipt()], [dict(receipt(),code='PO')],
                      [dict(receipt(),name='Any document')], [dict(receipt(),conditions=[])]):
            with self.assertRaises(HTTPException):
                classification.Classifier(dict(rules=rules))

    def test_change_existing_document_without_rescanning(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = Store(root/'data')
            library = documents_api.DocumentLibrary(store)
            folder = root/'docs'
            folder.mkdir()
            (folder/'DR-123.txt').write_text('INVOICE\nReceived goods\nDate: 2026-02-01')
            sources = Sources(store,SourcePolicy([str(folder)]))
            src = sources.save(dict(name='Docs',source_type='local',path=str(folder)))
            scans = Scans(sources)
            scans.lease('test')
            scans.run(scans.queue(src['id'])['id'],'test')
            with store.db() as db:
                db.execute('CREATE TABLE batch_settings (id INTEGER PRIMARY KEY,data TEXT)')
                identity = next(inventory.files(db))['document_id']
            with patch.object(files_api,'store',store), patch.object(documents_api,'library',library):
                rules = dict(rules=[receipt()])
                preview = files_api.test_classification(dict(rules,filename='DR-123.txt',text='Received'))
                self.assertEqual(preview['code'],'DR')
                self.assertEqual(files_api.search(kind='Invoice')['total'],1)
                files_api.save_classification(rules)
                self.assertIn('Delivery receipt',files_api.search()['types'])
                self.assertEqual(files_api.search(q='goods',kind='Delivery receipt')['total'],1)
                self.assertEqual(files_api.search(kind='Invoice')['total'],0)
                self.assertEqual(documents_api.detail(identity)['typeCode'],'DR')
                self.assertEqual(files_api.batch_data()['files'][0]['type'],'Delivery receipt')
                files_api.save_classification(dict(rules=[]))
                self.assertEqual(files_api.search(kind='Invoice')['total'],1)
