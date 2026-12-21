"""Persistent field jobs for scanned occurrences. All inputs are saved snapshots."""
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

import regex
from fastapi import HTTPException
from pydantic import BaseModel, Field
from typing import Literal
from . import classification, batch_rules, config, locations

LANES = ('OCR / raw text','Data extraction','Initial classification','Related files','Dependent classification','Conditional extraction')
TYPE = 'Document Type'
RAW = 'Raw text'
READY = "i.state IN ('Read Success (Rename Pending)','Rename Success','Rename Failed')"


class Check(BaseModel):
    field: str = RAW
    op: Literal['contains','equals','exists','greater than','less than','regex','starts with','ends with']='contains'
    value: str = Field(default='',max_length=500)


class Definition(BaseModel):
    name: str = Field(min_length=1,max_length=64)
    kind: Literal['extract','classify','link']
    source: str = ''
    dtype: Literal['Text','Number','Date','Boolean']='Text'
    readFrom: str = RAW
    when: list[Check] = Field(default_factory=list,max_length=20)
    whenJoin: Literal['AND','OR']='AND'
    location: Literal['any','same','sibling']='any'
    folderName: str = Field(default='',max_length=200)
    method: Literal['After label','Regex','Between','Conditions','Excel','Document type','Year','Copy']='After label'
    pattern: str = Field(default='',max_length=500)
    end: str = Field(default='',max_length=200)
    checks: list[Check] = Field(default_factory=list,max_length=20)
    join: Literal['AND','OR']='AND'
    result: str = Field(default='',max_length=200)
    fallback: str = Field(default='',max_length=200)
    rows: list[tuple[str,str]] = Field(default_factory=list,max_length=10000)
    target: str = ''
    currentType: str = ''
    targetType: str = ''
    take: str = ''
    enabled: bool = True
    version: int = 0
    lane: int = 1

    def inputs(self, current_only=False):
        keys={c.field for c in self.when}
        if self.kind=='link':
            keys.update({TYPE,*[c.field for c in self.checks]})
            if not current_only:
                keys.update({self.take,*[c.value for c in self.checks]})
        elif self.method in ('Conditions','Year'):
            keys.update(c.field for c in self.checks)
        elif self.method!='Document type':
            keys.add(self.readFrom)
        return keys-set(locations.LABELS)


def definitions(db):
    return {r[0]:Definition.model_validate_json(r[1]) for r in db.execute('SELECT name,config FROM flow_rules')}


def initialize(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS flow_lanes(lane INTEGER PRIMARY KEY, auto INTEGER DEFAULT 1,
        paused INTEGER DEFAULT 0, workers INTEGER DEFAULT 1);
    CREATE TABLE IF NOT EXISTS flow_rules(name TEXT PRIMARY KEY, config TEXT, lane INTEGER, source TEXT, enabled INTEGER);
    CREATE TABLE IF NOT EXISTS flow_versions(name TEXT, version INTEGER, config TEXT, saved REAL, PRIMARY KEY(name,version));
    CREATE TABLE IF NOT EXISTS flow_jobs(file TEXT, name TEXT, lane INTEGER, state TEXT, version INTEGER DEFAULT 0,
        value TEXT DEFAULT '', evidence TEXT DEFAULT '', related TEXT DEFAULT '', manual INTEGER DEFAULT 0,
        PRIMARY KEY(file,name));
    CREATE INDEX IF NOT EXISTS flow_pending ON flow_jobs(lane,state,manual);
    CREATE INDEX IF NOT EXISTS flow_by_rule ON flow_jobs(name,state,manual);
    CREATE INDEX IF NOT EXISTS flow_lookup ON flow_jobs(name,value COLLATE NOCASE,file);
    CREATE INDEX IF NOT EXISTS flow_related ON flow_jobs(related);
    CREATE TABLE IF NOT EXISTS flow_seen(file TEXT PRIMARY KEY,digest TEXT);
    CREATE TABLE IF NOT EXISTS flow_history(file TEXT,digest TEXT,name TEXT,version INTEGER,state TEXT,
        value TEXT,evidence TEXT,related TEXT,archived TEXT);
    CREATE TRIGGER IF NOT EXISTS flow_archive_update BEFORE UPDATE OF state,value ON flow_jobs
      WHEN OLD.value!='' AND (NEW.value!=OLD.value OR NEW.state!=OLD.state) BEGIN
      INSERT INTO flow_history SELECT OLD.file,digest,OLD.name,OLD.version,OLD.state,OLD.value,OLD.evidence,
        OLD.related,CURRENT_TIMESTAMP FROM flow_seen WHERE file=OLD.file; END;
    CREATE TRIGGER IF NOT EXISTS flow_archive_delete BEFORE DELETE ON flow_jobs WHEN OLD.value!='' BEGIN
      INSERT INTO flow_history SELECT OLD.file,digest,OLD.name,OLD.version,OLD.state,OLD.value,OLD.evidence,
        OLD.related,CURRENT_TIMESTAMP FROM flow_seen WHERE file=OLD.file; END;
    CREATE TABLE IF NOT EXISTS flow_dirty(file TEXT PRIMARY KEY);
    CREATE TRIGGER IF NOT EXISTS flow_ready AFTER UPDATE OF state ON inventory
      WHEN NEW.state IN ('Read Success (Rename Pending)','Rename Success','Rename Failed')
        AND NOT EXISTS(SELECT 1 FROM flow_seen WHERE file=NEW.id AND digest=NEW.digest)
      BEGIN INSERT OR IGNORE INTO flow_dirty VALUES(NEW.id); END;
    CREATE TRIGGER IF NOT EXISTS flow_changed AFTER UPDATE OF digest ON inventory
      WHEN OLD.digest IS NOT NEW.digest BEGIN
      UPDATE flow_jobs SET state='Queued',value='',related='',evidence='' WHERE related=NEW.id;
      DELETE FROM flow_jobs WHERE file=NEW.id;
      DELETE FROM flow_seen WHERE file=NEW.id;
      END;
    """)
    locations.initialize(db)
    db.executemany('INSERT OR IGNORE INTO flow_lanes(lane) VALUES(?)',[(i,) for i in range(len(LANES))])
    if not db.execute('SELECT 1 FROM flow_rules').fetchone():
        save(db,Definition(name=TYPE,kind='classify',method='Document type'))
        db.execute(f'INSERT OR IGNORE INTO flow_seen SELECT i.id,i.digest FROM inventory i WHERE {READY}')


def invalid(message):
    raise HTTPException(400,message)


def typed(value,kind):
    value=str(value).strip()
    if not value:
        return ''
    if len(value)>200:
        raise ValueError('Result exceeds 200 characters')
    if kind=='Number':
        from decimal import Decimal
        value=value.replace(',','')
        if not regex.fullmatch(r'-?\d+(?:\.\d+)?',value):
            raise ValueError('Expected a number')
        value=str(Decimal(value))
    if kind=='Date':
        if '/' in value:
            fmt='%d/%m/%Y' if config.SLASH_DATE_ORDER=='DMY' else '%m/%d/%Y'
            value=datetime.strptime(value,fmt).date().isoformat()
        else:
            value=date.fromisoformat(value).isoformat()
    if kind=='Boolean':
        value=value.lower()
        if value not in ('true','false'):
            raise ValueError('Expected true or false')
    return value


def validate(rule, rules):
    if not regex.fullmatch(r'[\w][\w .-]{0,63}',rule.name) or rule.name!=rule.name.strip() or rule.name.casefold() in (
            'raw text','filename','__proto__','constructor','prototype'):
        invalid('Use a field name with letters, numbers, spaces, periods or hyphens.')
    if any(n!=rule.name and n.casefold()==rule.name.casefold() for n in rules):
        invalid('A field with this name already exists.')
    if rule.name==TYPE and (not rule.enabled or rule.source or rule.kind!='classify'):
        invalid('Document Type must stay enabled for all sources.')
    if rule.name==TYPE and rule.dtype!='Text':invalid('Document Type must use text values.')
    for check in rule.when:
        if check.op!='exists' and not check.value.strip():invalid('Enter a value for each condition.')
        if check.op=='regex':compile_pattern(check.value)
        if check.op in ('greater than','less than'):
            try:typed(check.value,'Number')
            except ValueError:invalid('Use numbers for amount comparisons.')
    if rule.kind=='link':
        if not rule.take or not rule.targetType or (rule.location=='any' and not rule.checks):
            invalid('Choose a document type, a return field and either a folder relationship or matching fields.')
        if any(x in locations.NEIGHBORS|{RAW} for x in [rule.take,*[k for c in rule.checks for k in (c.field,c.value)]]):
            invalid('Use a saved field or a file or folder name to match related files.')
    elif rule.readFrom in locations.NEIGHBORS:
        invalid('Use Related files to retrieve a value from another file.')
    elif rule.method=='Copy':
        if rule.readFrom==RAW:invalid('Choose a file name, folder or saved field to copy.')
    elif rule.method=='Document type':
        if rule.name!=TYPE:
            invalid('Built-in detection is reserved for Document Type.')
    elif rule.method=='Excel':
        if not rule.rows or any(not a or not b or max(len(a),len(b))>500 for a,b in rule.rows):
            invalid('Import a VALUE | RULE worksheet.')
        batch_rules.compile_rules({rule.name:rule.rows})
    elif rule.method in ('Conditions','Year'):
        if not rule.checks or (rule.method=='Conditions' and not rule.result):
            invalid('Complete your conditions and result.')
        for c in rule.checks:
            if rule.method=='Year' or c.op=='exists':
                continue
            if not c.value:
                invalid('Supply a comparison value.')
            if c.op=='regex':
                compile_pattern(c.value)
            if c.op in ('greater than','less than'):
                try: typed(c.value,'Number')
                except ValueError: invalid('Enter a numeric comparison.')
    else:
        if not rule.pattern or (rule.method=='Between' and not rule.end):
            invalid('Enter the extraction pattern or delimiters.')
        if rule.method=='Regex':
            compile_pattern(rule.pattern)
    graph={**rules,rule.name:rule}
    depths={}
    related=set()
    def lane(name,seen):
        if name in depths:return depths[name]
        depths[name]=resolve(name,seen)
        return depths[name]
    def resolve(name,seen):
        if name in seen or name not in graph:
            invalid('Circular or missing field dependency: '+name)
        item=graph[name]
        if item.enabled and any(x in graph and not graph[x].enabled for x in item.inputs()):
            invalid('Enable required fields or disable dependent rules first.')
        parents=[lane(x,seen|{name}) for x in item.inputs()]
        linked=bool(related.intersection(item.inputs()))
        if linked or item.kind=='link':related.add(name)
        if item.kind=='link':
            if linked: invalid('Related files must use fields available before matching.')
            return 3
        if item.kind=='extract':
            return 5 if item.when or any(n!=1 for n in parents) else 1
        if name==TYPE and linked: invalid('Document Type cannot depend on related files.')
        return 4 if linked or any(n in (4,5) for n in parents) else 2
    for name,item in graph.items():
        depth=lane(name,set())
        if name==rule.name: rule.lane=depth
    return depths


def compile_pattern(expr):
    try: return regex.compile(expr,regex.I|regex.M)
    except (regex.error,ValueError,OverflowError): invalid('Invalid regular expression.')


def enqueue(db,name,files=None,force=False):
    where='name=?'
    params=[name]
    if not force: where+=" AND state!='Verified'"
    if files is not None:
        if not files: return
        where+=' AND file IN (SELECT value FROM json_each(?))'
        params.append(json.dumps(list(files)))
    db.execute("UPDATE flow_jobs SET state='Queued',value='',evidence='',related='' WHERE "+where,params)


def cascade(db,rules,name,files):
    pending=[(name,files)]
    touched=set()
    while pending:
        key,targets=pending.pop()
        for r in rules.values():
            if key not in r.inputs() or not r.enabled: continue
            scope=None if r.kind=='link' else targets
            marker=(r.name,scope is None)
            if marker in touched: continue
            touched.add(marker)
            enqueue(db,r.name,scope)
            pending.append((r.name,scope))


def save(db,rule,scope='all',selected=None):
    rules=definitions(db)
    lanes=validate(rule,rules)
    old=rules.get(rule.name)
    if old and (old.version!=rule.version or old.kind!=rule.kind):
        invalid('Field already exists or changed. Reload and edit the latest version.')
    if old and old.source!=rule.source and db.execute("SELECT 1 FROM flow_jobs WHERE name=? AND state='Verified'",(rule.name,)).fetchone():
        invalid('Reset verified results before changing this field’s source.')
    if old and not rule.enabled and db.execute("SELECT 1 FROM flow_jobs WHERE name=? AND state='Verified'",(rule.name,)).fetchone():
        invalid('Reset verified results before disabling this field.')
    if old and old.model_dump()==rule.model_dump() and scope=='future':
        return
    for name,number in lanes.items():
        if name!=rule.name and rules[name].lane!=number:
            rules[name].lane=number
            db.execute('UPDATE flow_rules SET lane=?,config=? WHERE name=?',(number,rules[name].model_dump_json(),name))
            db.execute('UPDATE flow_jobs SET lane=? WHERE name=?',(number,name))
    rule.version+=1
    raw=rule.model_dump_json()
    db.execute('INSERT INTO flow_versions VALUES(?,?,?,?)',(rule.name,rule.version,raw,time.time()))
    db.execute('INSERT OR REPLACE INTO flow_rules VALUES(?,?,?,?,?)',(rule.name,raw,rule.lane,rule.source,rule.enabled))
    db.execute('UPDATE flow_jobs SET lane=? WHERE name=?',(rule.lane,rule.name))
    if not rule.enabled or (old and old.source!=rule.source):
        db.execute("""DELETE FROM flow_jobs WHERE name=? AND (?=0 OR file NOT IN
                   (SELECT id FROM inventory WHERE source=? OR ?=''))""",
                   (rule.name,rule.enabled,rule.source,rule.source))
        cascade(db,rules,rule.name,None)
    if not rule.enabled or scope=='future': return
    files=selected if scope=='selected' else None
    db.execute(f"""INSERT OR IGNORE INTO flow_jobs(file,name,lane,state)
        SELECT i.id,?,?,'Queued' FROM inventory i WHERE {READY}
        AND (?='' OR i.source=?) AND (? IS NULL OR i.id IN (SELECT value FROM json_each(?)))""",
        (rule.name,rule.lane,rule.source,rule.source,files is not None or None,json.dumps(files or [])))
    enqueue(db,rule.name,files)
    cascade(db,rules,rule.name,files)


def discover(db):
    db.execute(f"""INSERT OR IGNORE INTO flow_jobs(file,name,lane,state)
        SELECT i.id,r.name,r.lane,'Queued' FROM flow_dirty d JOIN inventory i ON i.id=d.file
        JOIN flow_rules r ON r.enabled=1 AND (r.source='' OR r.source=i.source) WHERE {READY}""")
    db.execute(f"""INSERT OR REPLACE INTO flow_seen SELECT i.id,i.digest FROM flow_dirty d
        JOIN inventory i ON i.id=d.file WHERE {READY}""")
    locations.index(db, db.execute('SELECT id,root,relative FROM inventory JOIN flow_dirty ON file=id'))
    locations.refresh(db,definitions(db),enqueue,cascade)
    db.execute('DELETE FROM flow_dirty')


def matches(c,x):
    a,b=x.casefold(),c.value.casefold()
    if c.op=='exists': return bool(a)
    if c.op=='contains': return b in a
    if c.op=='equals': return a==b
    if c.op=='starts with':return a.startswith(b)
    if c.op=='ends with':return a.endswith(b)
    if c.op=='regex': return bool(compile_pattern(c.value).search(x,timeout=.05))
    if not x:return False
    from decimal import Decimal
    left,right=Decimal(typed(x,'Number')),Decimal(typed(b,'Number'))
    return left>right if c.op=='greater than' else left<right


def candidates(db,r,file,values):
    parts=[]
    cols={'Filename':'b.filename','@folder':'b.folder','@parent':'b.parent'}
    values={**values,**locations.context(db,file)}
    args=[r.take,file,r.targetType,r.target,r.target,r.folderName,r.folderName]
    for c in r.checks:
        x=values.get(c.field,'')
        if not x:
            if r.join=='AND': return []
            continue
        if c.value in cols:
            parts.append(cols[c.value]+'=? COLLATE NOCASE')
            args.append(x)
        else:
            parts.append("""i.id IN (SELECT file FROM flow_jobs WHERE name=? AND value=? COLLATE NOCASE
                     AND state IN ('Matched','Verified'))""")
            args.extend([c.value,x])
    if not parts and (r.checks or r.location=='any'):return []
    predicate=(' '+r.join+' ').join(parts) or '1'
    value=cols.get(r.take,'t.value')
    return [dict(x) for x in db.execute(f"""SELECT i.id,i.relative,i.root,i.digest,{value} AS value
        FROM flow_locations a JOIN flow_locations b ON {locations.restriction(r.location)}
        JOIN inventory i ON i.id=b.file
        JOIN flow_jobs k ON i.id=k.file AND k.name='Document Type'
        LEFT JOIN flow_jobs t ON t.file=i.id AND t.name=?
        WHERE a.file=? AND i.id<>a.file AND (a.directory<>b.directory OR a.filename<>b.filename COLLATE NOCASE)
        AND k.value=? COLLATE NOCASE AND (?='' OR i.source=?) AND (?='' OR b.folder=? COLLATE NOCASE)
        AND ({predicate}) ORDER BY i.id LIMIT 51""",args)]


def condition_result(db,file,checks,join,values):
    outcomes=[]
    reasons=[]
    for c in checks:
        label=locations.LABELS.get(c.field,c.field)
        if c.field in locations.NEIGHBORS:
            peers=locations.neighbors(db,file,'same' if c.field=='@same' else 'sibling')
            actual=next((x['filename'] for x in peers if matches(c,x['filename'])),'')
            ok=bool(actual)
        else:
            actual=values.get(c.field,'')
            ok=matches(c,actual)
        outcomes.append(ok)
        excerpt=actual[:60] if c.field!=RAW else ''
        reasons.append(label+' '+c.op+' '+c.value+(' ✓' if ok else ' ✕')+(' ('+excerpt+')' if excerpt else ''))
    return (all if join=='AND' else any)(outcomes),(' '+join+' ').join(reasons)


def evaluate(db,r,file,values,text,filename):
    values={**values,RAW:text,'Filename':filename,**locations.context(db,file)}
    why=''
    def output(value='',evidence='',state='',related=''):
        value=typed(value,r.dtype)
        summary=' · '.join(x for x in (why,evidence) if x)
        return dict(value=value,state=state or ('Matched' if value else 'No match'),evidence=summary[:500],related=related)
    if r.when:
        applies,why=condition_result(db,file,r.when,r.whenJoin,values)
        if not applies:return output(state='Not applicable')
    if r.kind=='link':
        if r.currentType and r.currentType.casefold()!=values.get(TYPE,'').casefold():
            return output(state='Not applicable',evidence='Requires '+r.currentType)
        rows=candidates(db,r,file,values)
        if len(rows)>1:return output(state='Review',evidence='Multiple matching files · '+', '.join(x['relative'] for x in rows[:3]))
        if not rows:return output(state='Waiting',evidence='No matching '+r.targetType+' found yet')
        x=rows[0]
        return output(x['value'] or '',x['relative']+' · '+r.take,related=x['id'])
    if r.method=='Document type':
        return output(*classification.load(db).classify(text,filename))
    if r.kind=='extract' and r.readFrom not in values and r.readFrom in r.inputs():
        upstream=db.execute('SELECT state FROM flow_jobs WHERE file=? AND name=?',(file,r.readFrom)).fetchone()
        if upstream and upstream[0] in ('Waiting','Review'):
            return output(state='Waiting',evidence='Waiting for '+r.readFrom)
    text=values.get(r.readFrom,'')
    if r.method=='Copy':return output(text,locations.LABELS.get(r.readFrom,r.readFrom))
    if r.method=='Excel':
        if not hasattr(r,'_compiled'):
            r._compiled=batch_rules.compile_rules({r.name:r.rows})
        for idx,(value,pattern) in enumerate(r._compiled[r.name],2):
            m=pattern.search(text,timeout=.05)
            if m:
                result=(m[1] or '').strip() if value=='$1' else value
                if result:return output(result,'Excel row '+str(idx)+' · '+m[0][:150])
        return output()
    if r.method in ('Conditions','Year'):
        if r.method=='Year':
            x=values.get(r.checks[0].field,'')
            return output(date.fromisoformat(x).year if x else '',x)
        passed,detail=condition_result(db,file,r.checks,r.join,values)
        return output(r.result if passed else r.fallback,detail)
    pattern=r.pattern if r.method=='Regex' else regex.escape(r.pattern)+r'[ \t:]*'+(
        r'([^\n\r|]+?)(?=\s+/\s+|[\n\r|]|$)' if r.method=='After label' else r'([\s\S]*?)'+regex.escape(r.end))
    m=compile_pattern(pattern).search(text,timeout=.1)
    return output((m[1] if m.groups() else m[0]) or '',m[0]) if m else output(evidence='Pattern not found in '+locations.LABELS.get(r.readFrom,r.readFrom))


def inputs(db,file):
    return {x[0]:x[1] for x in db.execute("SELECT name,value FROM flow_jobs WHERE file=? AND state IN ('Matched','Verified')",(file,))}


def run_job(db,r,file):
    row=db.execute("""SELECT i.relative,s.text FROM inventory i
        JOIN document_search s ON s.document_id=i.document_id WHERE i.id=?""",(file,)).fetchone()
    if not row: raise ValueError('Missing indexed document')
    return evaluate(db,r,file,inputs(db,file),row['text'] or '',Path(row['relative']).name)

def wake_links(db,rules,file,name):
    # A newly classified PO can resolve an earlier invoice without rescanning it.
    for link in rules.values():
        if link.kind!='link' or name not in link.inputs() or not link.enabled: continue
        affected={file}
        if link.location!='any':
            affected.update(x['file'] for x in locations.neighbors(db,file,link.location))
        elif any(c.field in locations.PATH_FIELDS or c.value in locations.PATH_FIELDS for c in link.checks):
            affected.update(x[0] for x in db.execute('SELECT file FROM flow_jobs WHERE name=?',(link.name,)))
        for c in link.checks if link.location=='any' else []:
            affected.update(row[0] for row in db.execute("""SELECT a.file FROM flow_jobs a
                JOIN flow_jobs b ON b.file=? AND b.name=? AND b.value!=''
                WHERE a.name=? AND a.value=b.value COLLATE NOCASE""",(file,c.value,c.field)))
        affected.update(x[0] for x in db.execute('SELECT file FROM flow_jobs WHERE related=? AND name=?',(file,link.name)))
        enqueue(db,link.name,affected)
        cascade(db,rules,link.name,affected)


def ready(db,rule,manual):
    # An out-of-scope file can finish even when a related value is still missing.
    optional=rule.readFrom if rule.kind=='extract' and rule.readFrom not in {c.field for c in rule.when} else ''
    args=[rule.name,json.dumps(list(rule.inputs(current_only=True))),optional,manual]
    return db.execute("""SELECT j.file,i.digest FROM flow_jobs j JOIN inventory i ON i.id=j.file
        WHERE j.state='Queued' AND j.name=? AND NOT EXISTS (
        SELECT 1 FROM flow_jobs p WHERE p.file=j.file AND p.name IN (SELECT value FROM json_each(?))
        AND p.state NOT IN ('Matched','No match','Not applicable','Verified')
        AND NOT (p.name=? AND p.state IN ('Waiting','Review')))
        AND (?=0 OR j.manual=1) LIMIT 24""",args).fetchall()


mutex=threading.RLock()


def step(store,lane,pool):
    with store.db() as db:
        auto,paused,workers=db.execute('SELECT auto,paused,workers FROM flow_lanes WHERE lane=?',(lane,)).fetchone()
        if paused:return False
        if not db.execute("SELECT 1 FROM flow_jobs WHERE lane=? AND state='Queued' AND (? OR manual)",(lane,auto)).fetchone():return False
        rules=definitions(db)
        for r in rules.values():
            if r.lane!=lane or not r.enabled:continue
            rows=ready(db,r,not auto)
            if rows:break
        else:return False
        revision=db.execute('PRAGMA data_version').fetchone()[0]
        def compute(row):
            with store.db() as reader:
                try: return run_job(reader,r,row['file'])
                except Exception as exc:
                    return dict(state='Failed',value='',evidence=str(getattr(exc,'detail',exc))[:400],related='')
        results=[]
        for start in range(0,len(rows),workers):
            results.extend(pool.map(compute,rows[start:start+workers]))
        with mutex:
            db.execute('BEGIN IMMEDIATE')
            # If upstream jobs changed during evaluation, check inputs again.
            if db.execute('PRAGMA data_version').fetchone()[0]!=revision:
                current=definitions(db)
                if {k:x.version for k,x in current.items()}!={k:x.version for k,x in rules.items()}:return False
                pending={x['file'] for x in ready(db,r,not auto)}
                for n,row in enumerate(rows):
                    if row['file'] in pending:
                        try:results[n]=run_job(db,r,row['file'])
                        except Exception as exc:
                            results[n]=dict(state='Failed',value='',evidence=str(exc)[:400],related='')
                    else:results[n]=None
            for row,out in zip(rows,results):
                if not out:continue
                f=row['file']
                updated=db.execute("""UPDATE flow_jobs SET value=?,state=?,evidence=?,related=?,manual=0,version=?
                    WHERE file=? AND name=? AND state='Queued' AND EXISTS(SELECT 1 FROM inventory WHERE id=? AND digest=?)""",
                    (out['value'],out['state'],out['evidence'],out['related'],r.version,f,r.name,f,row['digest']))
                if updated.rowcount and lane!=3:wake_links(db,rules,f,r.name)
        return True


def work(store,stop,lane):
    with ThreadPoolExecutor(max_workers=6) as pool:
        while not stop.is_set():
            try:
                if lane==1:
                    with store.db() as db:
                        if db.execute('SELECT 1 FROM flow_dirty').fetchone():
                            db.execute('BEGIN IMMEDIATE')
                            discover(db)
                if step(store,lane,pool):continue
            except Exception:
                logging.exception('Processing lane %s failed',lane)
            stop.wait(1)


def start(store,stop):
    for lane in range(1,len(LANES)):
        threading.Thread(target=work,args=(store,stop,lane),daemon=True).start()


def values_for(db):
    result={}
    for f,n,v in db.execute("""SELECT file,name,value FROM flow_jobs
            WHERE state IN ('Matched','Verified') AND value!=''"""):
        result.setdefault(f,{})[n]=v
    return result
