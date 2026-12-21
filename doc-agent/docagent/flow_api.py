"""Unlocked workspace endpoints for the processing dashboard and field editor."""
import json
from typing import Literal
from fastapi import APIRouter, UploadFile, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel,Field
from .library_api import store
from . import flow, batch_rules
from .ui import render_page
from .scanning import scan_rate

router=APIRouter()


@router.get('/processing',response_class=HTMLResponse)
@router.get('/extraction',response_class=HTMLResponse)
@router.get('/classification',response_class=HTMLResponse)
def workspace(request: Request):
    return render_page(request.url.path[1:])


@router.get('/api/flow')
def dashboard():
    with store.db() as db:
        lanes=[]
        for row in db.execute('SELECT * FROM flow_lanes ORDER BY lane'):
            n=row['lane']
            if n:
                counts=dict(db.execute("SELECT state,count(*) FROM flow_jobs WHERE lane=? GROUP BY state",(n,)))
            else:
                counts=dict(db.execute("""SELECT CASE state WHEN 'Indexed' THEN 'Queued'
                    WHEN 'Read Failed' THEN 'Failed' ELSE 'Matched' END status,count(*) FROM inventory GROUP BY status"""))
            lanes.append(dict(row,title=flow.LANES[n],counts=counts))
        rules=[dict(r.model_dump(),needs=sorted(r.inputs())) for r in flow.definitions(db).values()]
        scans=[dict(r) for r in db.execute("""SELECT id,root,status,discovery_complete FROM source_scan_jobs
                WHERE status IN ('Queued','Running','Pausing','Paused') ORDER BY created""")]
        recent=db.execute("""SELECT id,root,status,started,finished FROM source_scan_jobs
                WHERE started IS NOT NULL ORDER BY (status IN ('Running','Pausing')) DESC,
                coalesce(finished,started) DESC LIMIT 1""").fetchone()
        speed=dict(recent,**scan_rate(db,recent)) if recent else None
        return dict(rules=rules,lanes=lanes,scans=scans,speed=speed,
            sources=[dict(x) for x in db.execute('SELECT id,name,path FROM project_sources ORDER BY name')],
            files=db.execute('SELECT count(*) FROM inventory').fetchone()[0],
            eligible=db.execute("""SELECT count(*) FROM inventory WHERE state IN ('Read Success (Rename Pending)','Rename Failed')""").fetchone()[0])


class Control(BaseModel):
    lane:int=Field(ge=0,le=5)
    action:Literal['settings','run','retry','reprocess']
    auto:bool=True
    paused:bool=False
    workers:int=Field(default=1,ge=1,le=6)
    name:str=''
    file:str=''


@router.post('/api/flow/control')
def control(body:Control):
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        if body.action=='settings':
            db.execute('UPDATE flow_lanes SET auto=?,paused=?,workers=? WHERE lane=?',
                       (body.auto,body.paused,body.workers,body.lane))
        elif body.action=='run':
            db.execute('UPDATE flow_lanes SET paused=0 WHERE lane=?',(body.lane,))
            if body.lane:
                db.execute("UPDATE flow_jobs SET manual=1 WHERE lane=? AND state='Queued'",(body.lane,))
            else:
                db.execute('UPDATE flow_ocr SET released=1')
        else:
            rules=flow.definitions(db)
            for r in rules.values():
                if r.lane!=body.lane or (body.name and body.name!=r.name):continue
                files=[x[0] for x in db.execute("""SELECT file FROM flow_jobs WHERE name=? AND
                     (?='' OR file=?) AND state!='Verified' AND (?='reprocess' OR state IN ('Failed','Waiting','Review'))""",
                     (r.name,body.file,body.file,body.action))]
                if files:
                    flow.enqueue(db,r.name,files)
                    flow.cascade(db,rules,r.name,files)
                    db.execute("UPDATE flow_jobs SET manual=1 WHERE name=? AND file IN (SELECT value FROM json_each(?))",
                               (r.name,json.dumps(files)))
    return {'ok':True}


class Edit(BaseModel):
    rule:flow.Definition
    additional:list[flow.Definition]=Field(default_factory=list,max_length=20)
    scope:Literal['all','future','selected']='all'
    files:list[str]=Field(default_factory=list,max_length=500)
    text:str=Field(default='',max_length=100000)


@router.post('/api/flow/test')
def test(body:Edit):
    with store.db() as db:
        r=body.rule
        flow.validate(r,flow.definitions(db))
        if body.text:
            checks=r.when+(r.checks if r.method=='Conditions' else [])
            if (r.kind=='link' or r.inputs() or r.method=='Year'
                    or (r.method!='Conditions' and r.readFrom!=flow.RAW)
                    or any(c.field!=flow.RAW for c in checks)):
                flow.invalid('Test this rule with saved files so folder and field values are available.')
            try:return [dict(filename='Sample text',**flow.evaluate(db,r,'',{},body.text,''))]
            except (ValueError,TimeoutError) as exc:flow.invalid(str(exc))
        rows=db.execute(f"""SELECT i.id,i.relative FROM inventory i WHERE {flow.READY} AND (?='' OR i.source=?)
             AND (?=0 OR i.id IN (SELECT value FROM json_each(?))) ORDER BY i.relative LIMIT 25""",
             (r.source,r.source,len(body.files),json.dumps(body.files)))
        results=[]
        for row in rows:
            try:results.append(dict(filename=row['relative'],**flow.run_job(db,r,row['id'])))
            except Exception as exc:results.append(dict(filename=row['relative'],state='Failed',evidence=str(exc)))
        return results


@router.post('/api/flow/save')
def save(body:Edit):
    if body.scope=='selected' and not body.files:flow.invalid('Select files in File coverage first.')
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        for rule in [body.rule,*body.additional]:
            flow.save(db,rule,body.scope,body.files)
    return {'version':body.rule.version}


@router.post('/api/flow/excel')
def excel(file:UploadFile):
    rules=batch_rules.parse(file.file)
    batch_rules.compile_rules(rules)
    return {k:v for k,v in rules.items() if v}


@router.get('/api/flow/jobs')
def jobs(group:str='',state:str='',q:str='',offset:int=0,coverage:bool=False):
    with store.db() as db:
        clauses=['1']
        params=[]
        if group:
            clauses.append('j.lane IN ('+{'extract':'1,5','link':'3','classify':'2,4'}.get(group,'1,2,3,4,5')+')')
        if state:
            clauses.append('j.state=?')
            params.append(state)
        if q:
            clauses.append('instr(lower(i.relative),lower(?))>0')
            params.append(q)
        sql=' FROM inventory i JOIN flow_jobs j ON j.file=i.id WHERE '+' AND '.join(clauses)
        select='j.*,i.relative,i.root,i.digest'
        if coverage:
            select="""i.id file,i.relative,i.root,count(*) total,
             sum(j.state IN ('Matched','Verified')) applied,sum(j.state='Queued') pending,
             sum(j.state IN ('Waiting','Review','Failed')) review,sum(j.state='No match') unmatched,
             sum(j.state='Not applicable') excluded"""
            sql+=' GROUP BY i.id'
        if coverage:
            lanes={'extract':'1,5','link':'3','classify':'2,4'}.get(group,'1,2,3,4,5')
            select=select.replace('count(*)','count(j.name)')
            sql=f" FROM inventory i LEFT JOIN flow_jobs j ON j.file=i.id AND j.lane IN ({lanes}) WHERE "+flow.READY+" AND instr(lower(i.relative),lower(?))>0 GROUP BY i.id"
            params=[q]
        return [dict(row) for row in db.execute('SELECT '+select+sql+' ORDER BY i.relative,i.id LIMIT 51 OFFSET ?',(*params,max(offset,0)))]


@router.get('/api/flow/candidates')
def choices(file:str,name:str):
    with store.db() as db:
        rule=flow.definitions(db).get(name)
        if not rule or rule.kind!='link':flow.invalid('Unknown relationship.')
        return flow.candidates(db,rule,file,flow.inputs(db,file))


class Review(BaseModel):
    file:str
    digest:str
    name:str
    version:int
    value:str=''
    related:str=''
    reset:bool=False


@router.post('/api/flow/review')
def review(body:Review):
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        rules=flow.definitions(db)
        r=rules.get(body.name)
        job=db.execute("""SELECT j.* FROM flow_jobs j JOIN inventory i ON i.id=j.file
                         WHERE j.file=? AND i.digest=? AND j.name=?""",(body.file,body.digest,body.name)).fetchone()
        if not job or not r or job['version']!=body.version or job['state']=='Queued':
            flow.invalid('Result changed. Refresh before reviewing.')
        if body.reset:
            flow.enqueue(db,r.name,[body.file],force=True)
        else:
            value=body.value
            evidence='Manually verified'
            if r.kind=='link':
                matches=flow.candidates(db,r,body.file,flow.inputs(db,body.file))
                source=next((m for m in matches if m['id']==body.related),None)
                if not source or not source['value']:flow.invalid('Choose a matching source with a value.')
                value=source['value']
                evidence+=' · '+source['relative']+' · '+r.take
            try:value=flow.typed(value,r.dtype)
            except ValueError as exc:flow.invalid(str(exc))
            if not value:flow.invalid('Enter a value.')
            db.execute("""UPDATE flow_jobs SET state='Verified',value=?,evidence=?,related=?,manual=0
                        WHERE file=? AND name=?""",(value,evidence,body.related if r.kind=='link' else '',body.file,r.name))
        flow.cascade(db,rules,r.name,[body.file])
    return {'ok':True}


@router.get('/api/flow/labels')
def labels():
    with store.db() as db:
        rows=[dict(row) for row in db.execute("""SELECT j.file,i.digest,j.name,j.value,j.version,j.related
             FROM flow_jobs j JOIN inventory i ON i.id=j.file WHERE j.state='Verified'""")]
    return Response(''.join(json.dumps(x)+'\n' for x in rows), media_type='application/x-ndjson',
                    headers={'Content-Disposition':'attachment; filename="verified-fields.jsonl"'})
