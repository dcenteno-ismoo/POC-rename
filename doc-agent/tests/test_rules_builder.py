import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import openpyxl
from fastapi import HTTPException, Request, UploadFile

from docagent import config, pipeline, web
from docagent.library import Store
from docagent.record import Record
from docagent.references import rules_path
from docagent.rules_api import PreviewRules, SaveRules, get_rules, preview_rules, save_rules


class RulesBuilderTests(unittest.TestCase):
    def test_invoice_filename_resolves_exact_indexed_po(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'reference-rules.json'
            shutil.copyfile(rules_path(), path)
            store = Store(root / 'library')
            output = {'segments': [{'category': 'Purchase Order (PO)', 'fields': {
                'document_number': {'raw': '000482'},
                'project_number': {'raw': 'PROJ-014'},
            }}]}
            with store.db() as db:
                db.execute('INSERT INTO documents (id,version,filename,path,machine) VALUES (?,?,?,?,?)',
                           ('po', 'version', 'order.pdf', 'order.pdf', json.dumps(output)))
            with (
                patch.dict('os.environ', {'DOCAGENT_REFERENCE_RULES': str(path), 'DOCAGENT_DEMO_MODE': '1'}),
                patch.multiple(config, WORK_DIR=root / 'work', LOOKUP_FILE=root / 'missing.xlsx'),
                patch.object(pipeline, 'get_record', return_value=Record(root / 'record.jsonl')),
                patch('docagent.library_api.store', store),
            ):
                request = Request({'type': 'http', 'headers': []})
                payload = get_rules(request)
                invoice_rule = next(rule for rule in payload['rules'] if rule['category'] == 'Invoice')
                invoice_rule['filename_template'] = '{po.project_number}_{type}_{date:YYYYMMDD}_{reference}.{ext}'
                save_rules(SaveRules(**payload), request)
                text = 'INVOICE\nInvoice No.: INV-0087\nInvoice Date: 2026-12-11\nPO No. 000482'
                preview = preview_rules(PreviewRules(**payload, text=text, extension='txt'), request)
                expected = 'PROJ-014_Invoice_20261211_INV-0087.txt'
                self.assertEqual(preview.get('filename'), expected, preview)
                self.assertEqual(preview['filename_values']['po.project_number']['source'], 'order.pdf')
                source = root / 'invoice.txt'
                source.write_text(text, encoding='utf-8')
                result = pipeline.process_file(source, source.name, root / 'out', root / 'review')
                self.assertEqual(result.new_name, expected, result)
                self.assertTrue((root / 'out' / expected).is_file())
                source.write_text(text.replace('000482', '482'), encoding='utf-8')
                missing = pipeline.process_file(source, source.name, root / 'out', root / 'review', dry_run=True)
                self.assertIn('No indexed purchase order matches 482', missing.reason)
                source.write_text(text, encoding='utf-8')
                with store.db() as db:
                    db.execute('INSERT INTO documents (id,version,filename,path,machine) VALUES (?,?,?,?,?)',
                               ('po2', 'version2', 'other-order.pdf', 'other-order.pdf', json.dumps(output)))
                ambiguous = pipeline.process_file(source, source.name, root / 'out', root / 'review', dry_run=True)
                self.assertIn('More than one indexed purchase order matches 000482', ambiguous.reason)

    def test_preview_save_and_renamer_routing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'reference-rules.json'
            shutil.copyfile(rules_path(), path)
            workbook = openpyxl.Workbook()
            workbook.active.append(['Company', 'Code'])
            workbook.active.append(['Goulds Pumps', 'RFQABC543'])
            workbook.save(root / 'lookup.xlsx')
            workbook.close()
            with (
                patch.dict('os.environ', {'DOCAGENT_REFERENCE_RULES': str(path), 'DOCAGENT_DEMO_MODE': '1'}),
                patch.multiple(config, WORK_DIR=root / 'work', OUT_DIR=root / 'out',
                               REVIEW_DIR=root / 'review', LOOKUP_FILE=root / 'lookup.xlsx'),
                patch.object(pipeline, 'get_record', return_value=Record(root / 'record.jsonl')),
                patch.object(web, '_uploads', {}),
                patch.object(web, '_preview', {}),
            ):
                request = Request({'type': 'http', 'headers': []})
                payload = get_rules(request)
                payload['rules'].append({
                    'id': 'delivery.reference', 'category': 'Delivery Receipt',
                    'headings': ['Delivery Receipt'], 'labels': ['Customer PO'],
                })
                preview = preview_rules(PreviewRules(
                    **payload, text='DELIVERY RECEIPT\nCustomer PO: 000482'), request)
                self.assertEqual(preview['references'][0]['raw'], '000482')
                self.assertEqual(get_rules(request)['revision'], payload['revision'])

                saved = save_rules(SaveRules(**payload), request)
                self.assertNotEqual(saved['revision'], payload['revision'])
                with self.assertRaises(HTTPException) as conflict:
                    save_rules(SaveRules(**payload), request)
                self.assertEqual(conflict.exception.status_code, 409)

                batch = web.new_batch()['batch']
                review = config.REVIEW_DIR / batch
                files = [
                    ('goods.txt', b'DELIVERY RECEIPT\nGoulds Pumps\nDated: 01/05/2026', None),
                    ('unknown.txt', b'Unclassified text', 'Unknown'),
                    ('broken.pdf', b'%PDF-1.7\ntruncated', 'Corrupted'),
                    ('broken.xlsx', b'Broken package', 'Corrupted'),
                ]
                for name, data, folder in files:
                    result = web.upload_one(batch, UploadFile(io.BytesIO(data), filename=name))
                    self.assertEqual(result['review_folder'], folder)
                    self.assertEqual(result['status'], 'exception' if folder else 'ready', result)
                self.assertFalse(review.exists())

                results = web.proceed(batch)
                self.assertEqual(results[0]['new_name'], 'RFQABC543_01052026.txt', results[0])
                for name, data, folder in files[1:]:
                    self.assertEqual((review / folder / name).read_bytes(), data)
                    self.assertTrue((review / folder / (name + '.json')).is_file())
