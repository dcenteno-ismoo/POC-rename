import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from fastapi import HTTPException
from docagent import flow, flow_api, files_api, documents_api
from docagent.library import Store
from docagent.documents import DocumentLibrary
from docagent.sources import Sources,SourcePolicy
from docagent.scanning import Scans


class FlowTests(TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root=Path(temp.name)
        self.store=Store(root/'library')
        library=DocumentLibrary(self.store)
        for module,attr,value in [(flow_api,'store',self.store),(files_api,'store',self.store),(documents_api,'library',library)]:
            p=patch.object(module,attr,value)
            p.start()
            self.addCleanup(p.stop)
        self.pool=ThreadPoolExecutor(max_workers=4)
        self.addCleanup(self.pool.shutdown)
        self.scans=Scans(Sources(self.store,SourcePolicy([str(root)])))
        self.scans.lease('test')
        self.sources=[]
        for name in ('invoices','orders'):
            path=root/name
            path.mkdir()
            self.sources.append(self.scans.sources.save(dict(name=name,path=str(path),source_type='local',recursive=False)))
        with self.store.db() as db:
            db.execute('CREATE TABLE batch_settings(id INTEGER PRIMARY KEY,data TEXT)')
            flow.initialize(db)

    def scan(self,n,files):
        src=self.sources[n]
        for name,text in files.items():
            p=Path(src['path'])/name
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_text(text)
        job=self.scans.queue(src['id'])['id']
        self.scans.run(job,'test')
        return self.scans.get(job)

    def drain(self):
        with self.store.db() as db:flow.discover(db)
        for _ in range(30):
            if not any([flow.step(self.store,i,self.pool) for i in range(1,len(flow.LANES))]):return
        self.fail('Queue did not settle')

    def add(self,name,kind='extract',**kw):
        r=flow.Definition(name=name,kind=kind,**kw)
        flow_api.save(flow_api.Edit(rule=r))

    def job(self,name):
        return next(j for j in flow_api.jobs() if j['name']==name)

    def nested(self):
        with self.store.db() as db:
            db.execute('UPDATE source_options SET recursive=1')

    def result(self,field,filename):
        return next(j for j in flow_api.jobs() if j['name']==field and Path(j['relative']).name==filename)

    def test_conditional_extraction_and_reclassification(self):
        self.nested()
        self.scan(0,{'Project A/Quotes/q.txt':'QUOTATION\nDate: 2026-12-19\nTotal: 1,100',
                     'Project A/Invoices/i.txt':'INVOICE\nDate: 2026-12-19\nTotal: 500'})
        self.add('Date',pattern='Date:',dtype='Date')
        self.add('Total',pattern='Total:',dtype='Number',when=[
            dict(field='Document Type',op='equals',value='Quotation'),
            dict(field='@parent',op='equals',value='Project A')])
        self.add('High value','classify',method='Conditions',result='Yes',
                 checks=[dict(field='Total',op='greater than',value='1000')])
        self.drain()
        self.assertEqual(self.result('Total','q.txt')['value'],'1100')
        self.assertEqual(self.result('High value','q.txt')['value'],'Yes')
        self.assertEqual(self.result('Total','i.txt')['state'],'Not applicable')
        self.assertEqual(self.result('Date','i.txt')['value'],'2026-12-19')
        self.assertEqual(self.result('Total','q.txt')['lane'],5)
        item=self.result('Document Type','i.txt')
        item['value']='Quotation'
        flow_api.review(flow_api.Review(**item))
        self.drain()
        self.assertEqual(self.result('Total','i.txt')['value'],'500')
        self.assertRaises(HTTPException,self.add,'Document Type','classify',version=1,method='Conditions',
                          result='Quotation',checks=[dict(field='Total',op='exists')])

    def test_neighbor_checks_and_project_boundaries(self):
        self.nested()
        self.scan(0,{'A/Invoices/i.txt':'INVOICE\nA','B/Orders/PO-B.txt':'PURCHASE ORDER\nB'})
        self.add('Project',method='Copy',readFrom='@parent')
        self.add('Category','classify',method='Conditions',checks=[
            dict(field='@folder',op='equals',value='Invoices'),
            dict(field='@sibling',op='starts with',value='PO-')],result='With order')
        self.add('Folder',method='Copy',readFrom='@folder',
                 when=[dict(field='@same',op='ends with',value='cover.txt')])
        self.add('Order','link',location='sibling',folderName='Orders',targetType='Purchase order',
                 currentType='Invoice',take='Filename')
        self.add('Neighbor','link',location='same',targetType='Purchase order',take='@folder',currentType='Invoice')
        self.drain()
        self.assertEqual(self.result('Project','i.txt')['value'],'A')
        self.assertEqual(self.result('Order','i.txt')['state'],'Waiting')
        self.assertEqual(self.result('Category','i.txt')['state'],'No match')
        self.assertEqual(self.result('Folder','i.txt')['state'],'Not applicable')
        self.scan(0,{'A/Invoices/cover.txt':'PURCHASE ORDER\ncover','A/Orders/PO-A.txt':'PURCHASE ORDER\nA',
                     'A/Other/order.txt':'PURCHASE ORDER\ndifferent','A/Orders/Sub/PO-C.txt':'PURCHASE ORDER\ndeep'})
        self.drain()
        self.assertEqual(self.result('Category','i.txt')['value'],'With order')
        self.assertEqual(self.result('Order','i.txt')['value'],'PO-A.txt')
        self.assertEqual(self.result('Neighbor','i.txt')['value'],'Invoices')
        self.assertEqual(self.result('Folder','i.txt')['value'],'Invoices')
        self.scan(0,{'A/Orders/PO-D.txt':'PURCHASE ORDER\nD'})
        self.drain()
        self.assertEqual(self.result('Order','i.txt')['state'],'Review')

    def test_combined_rules_and_retrieving_from_a_late_order(self):
        self.nested()
        self.scan(0,{'A/Invoices/i.txt':'INVOICE','A/Quotes/q.txt':'QUOTATION'})
        self.add('Parent',method='Copy',readFrom='@parent')
        self.add('Parent copy',method='Copy',readFrom='Parent')
        self.add('Order file','link',location='sibling',targetType='Purchase order',take='Filename')
        self.add('Reference',method='Between',readFrom='Order file',pattern='PO-',end='.txt',
                 whenJoin='OR',when=[dict(field='Document Type',op='equals',value='Invoice'),
                                     dict(field='@folder',op='equals',value='Billing')])
        self.add('Team','classify',method='Conditions',result='Accounts',join='OR',checks=[
            dict(field='@folder',op='equals',value='Billing'),dict(field='Reference',op='equals',value='456')])
        self.drain()
        self.assertEqual(self.result('Parent copy','i.txt')['lane'],1)
        self.assertEqual(self.result('Reference','q.txt')['state'],'Not applicable')
        self.assertEqual(self.result('Reference','i.txt')['state'],'Waiting')
        self.scan(0,{'A/Orders/PO-456.txt':'PURCHASE ORDER'})
        self.drain()
        self.assertEqual(self.result('Reference','i.txt')['value'],'456')
        self.assertEqual(self.result('Team','i.txt')['value'],'Accounts')
        self.assertEqual(self.result('Reference','q.txt')['state'],'Not applicable')

    def test_manual_ocr_and_extraction(self):
        self.add('Total',pattern='Total:',dtype='Number')
        for lane in (0,1):
            flow_api.control(flow_api.Control(lane=lane,action='settings',auto=False,workers=2))
        result=self.scan(0,{'a.txt':'Invoice\nTotal: 42','sub/ignore.txt':'unread','b.txt':'Invoice\nTotal: 500'})
        self.assertEqual(result['status'],'Paused')
        self.assertEqual(len(result['files']),2)
        flow_api.control(flow_api.Control(lane=0,action='run'))
        self.scans.resume(result['id'])
        self.scans.run(result['id'],'test')
        self.drain()
        self.assertEqual(self.job('Total')['state'],'Queued')
        flow_api.control(flow_api.Control(lane=1,action='run'))
        self.drain()
        self.assertEqual(files_api.search(field='Total',comparison='greater',value='100')['total'],1)
        self.assertEqual(len(flow_api.jobs(group='extract',coverage=True)),2)

    def test_late_link_and_dependent_fields(self):
        self.scan(0,{'a.txt':'INVOICE\nPO: 123'})
        self.add('PO Number',pattern='PO:')
        self.add('Client',source=self.sources[1]['id'],method='Regex',pattern=r'Client: (\w+)')
        self.add('PO.Client','link',source=self.sources[0]['id'],target=self.sources[1]['id'],
            targetType='Purchase order',checks=[dict(field='PO Number',value='PO Number')],take='Client')
        self.add('Group','classify',method='Conditions',checks=[dict(field='PO.Client',op='equals',value='CTX')],result='Fuel')
        self.drain()
        self.assertEqual(self.job('PO.Client')['state'],'Waiting')
        self.scan(1,{'b.txt':'PURCHASE ORDER\nPO: 123\nClient: CTX'})
        self.drain()
        self.assertEqual(self.job('PO.Client')['value'],'CTX',flow_api.jobs())
        self.assertEqual(files_api.search(field='Group',value='Fuel')['total'],1)
        preview=next(x for x in files_api.batch_data()['files'] if x['file']=='a.txt')
        self.assertEqual(preview['processed']['Group'],'Fuel')
        self.scan(1,{'c.txt':'PURCHASE ORDER\nPO: 123\nClient: SHL'})
        self.drain()
        job=self.job('PO.Client')
        self.assertEqual(job['state'],'Review')
        self.assertEqual(files_api.search(field='Group',value='Fuel')['total'],0)
        matches=flow_api.choices(job['file'],job['name'])
        self.assertEqual(len(matches),2)
        job['related']=next(x['id'] for x in matches if x['value']=='SHL')
        flow_api.review(flow_api.Review(**job))
        self.drain()
        self.assertEqual(self.job('PO.Client')['value'],'SHL')
        self.assertIn(b'SHL',flow_api.labels().body)
        self.assertEqual(files_api.approve(files_api.Batch(items=[files_api.Approval(**preview,filename='a.txt',folder='')]))[0]['status'],'Failed')

    def test_versions_validation_and_verification(self):
        self.scan(0,{'invoice.txt':'Invoice\nBill: 2026-12-01'})
        self.add('Bill date',method='Excel',rows=[('$1',r'regex:Bill: ([0-9-]+)')],dtype='Date')
        self.add('Year','classify',method='Year',checks=[dict(field='Bill date')])
        self.drain()
        self.assertEqual(self.job('Year')['value'],'2026')
        self.assertRaises(HTTPException,self.add,'Year','classify',version=1,method='Year',checks=[dict(field='Year')])
        j=self.job('Bill date')
        j['value']='2025-12-01'
        flow_api.review(flow_api.Review(**j))
        self.drain()
        self.assertEqual(self.job('Year')['value'],'2025')
        self.add('Bill date',version=1,pattern='Bill:',dtype='Date')
        self.drain()
        self.assertEqual(self.job('Bill date')['state'],'Verified')
        self.assertEqual(self.job('Year')['value'],'2025')
