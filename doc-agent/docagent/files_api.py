"""Workspace actions on managed snapshots and the source inventory."""
from collections import Counter
from datetime import datetime
from io import BytesIO
from pathlib import Path
import re
import os
import shutil
import subprocess
import tempfile
import json
import uuid

import regex
from fastapi import APIRouter, HTTPException, UploadFile, Request, Form
from fastapi.responses import HTMLResponse, Response
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from pydantic import BaseModel, Field
from . import config, inventory, batch, classification, batch_rules, flow
import hashlib


def has_flow(db):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE name='flow_jobs'").fetchone())


def stamp(fields):
    return hashlib.sha256(json.dumps(fields,sort_keys=True).encode()).hexdigest()
from .library_api import store
from .pipeline import process_file
from .record import sha256_file
from .ui import render_page

router = APIRouter()


def remember(db, kind, data):
    db.execute("""CREATE TABLE IF NOT EXISTS rule_versions (
        id INTEGER PRIMARY KEY, kind TEXT NOT NULL, created TEXT NOT NULL, data TEXT NOT NULL)""")
    previous = db.execute('SELECT data FROM rule_versions WHERE kind=? ORDER BY id DESC LIMIT 1', (kind,)).fetchone()
    encoded = json.dumps(data, sort_keys=True, ensure_ascii=False)
    if not previous or previous[0] != encoded:
        db.execute('INSERT INTO rule_versions(kind,created,data) VALUES (?,?,?)',
                   (kind, datetime.now().astimezone().isoformat(timespec='seconds'), encoded))


def capture_rules(db):
    for table, kind in [('batch_settings','Rename and maps'), ('classification_settings','Classification')]:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone():
            row = db.execute(f'SELECT data FROM {table} WHERE id=1').fetchone()
            if row:
                remember(db, kind, json.loads(row[0]))
    tags = [list(row) for row in db.execute('SELECT * FROM tag_rules ORDER BY rowid')]
    if tags:
        remember(db, 'Tags', tags)


@router.get('/api/files/versions')
def rule_versions():
    with store.db() as db:
        rows=[dict(row) for row in db.execute('SELECT id,kind,created FROM rule_versions ORDER BY id DESC')]
        if has_flow(db):
            for row in db.execute('SELECT rowid,name,version,saved FROM flow_versions'):
                rows.append(dict(id=-row[0],kind=row[1]+' · v'+str(row[2]),created=datetime.fromtimestamp(row[3]).astimezone().isoformat(timespec='seconds')))
        return sorted(rows,key=lambda x:x['created'],reverse=True)


@router.get('/api/files/versions/{revision}')
def export_version(revision: int):
    with store.db() as db:
        if revision<0:
            row=db.execute('SELECT config FROM flow_versions WHERE rowid=?',(-revision,)).fetchone()
        else:
            row = db.execute('SELECT data FROM rule_versions WHERE id=?', (revision,)).fetchone()
    if not row:
        raise HTTPException(404, 'Rule version not found.')
    return Response(row[0], media_type='application/json',
                    headers={'Content-Disposition': f'attachment; filename="rules-{revision}.json"'})


with store.db() as connection:
    inventory.initialize(connection)
    connection.execute('CREATE TABLE IF NOT EXISTS batch_settings (id INTEGER PRIMARY KEY, data TEXT)')


@router.get('/assets/batch.js')
def builder_script():
    from fastapi.responses import FileResponse
    return FileResponse(Path(__file__).parent / 'static' / 'batch.js', media_type='application/javascript')


@router.post('/api/files/settings')
def save_settings(settings: dict):
    matches = settings.pop('matches', [])
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute("DELETE FROM file_tags WHERE evidence='Batch rule' AND EXISTS (SELECT 1 FROM batch_tags b WHERE b.document_id=file_tags.document_id AND b.tag=file_tags.tag)")
        db.execute('DELETE FROM batch_tags')
        for match in matches:
            tag = match['tag']
            if not re.fullmatch(r'[\w .-]{1,60}', tag) or tag not in settings.get('conditionalTags', {}):
                raise HTTPException(400, 'Invalid conditional tag.')
            cursor = db.execute("""INSERT OR IGNORE INTO batch_tags
                SELECT document_id,? FROM inventory WHERE id=? AND digest=? AND document_id IS NOT NULL""",
                (tag, match['id'], match['digest']))
            if not cursor.rowcount and not db.execute("""SELECT 1 FROM inventory i JOIN batch_tags b
                ON b.document_id=i.document_id WHERE i.id=? AND i.digest=? AND b.tag=?""",
                (match['id'], match['digest'], tag)).fetchone():
                raise HTTPException(409, 'Scan changed. Refresh the batch.')
        db.execute("INSERT OR IGNORE INTO file_tags SELECT document_id,tag,'Batch rule' FROM batch_tags")
        db.execute('INSERT OR REPLACE INTO batch_settings VALUES (1,?)', (json.dumps(settings),))
        remember(db, 'Rename and maps', settings)
    return {'saved': True}


@router.get('/files', response_class=HTMLResponse)
def workspace():
    return render_page('files')


def batch_limit(db):
    return db.execute('SELECT batch_size FROM rename_preferences WHERE id=1').fetchone()[0]


class BatchPreference(BaseModel):
    size: int = Field(strict=True, ge=1, le=1000)


@router.put('/api/files/batch-size')
def change_batch_size(body: BatchPreference):
    with store.db() as db:
        db.execute('UPDATE rename_preferences SET batch_size=? WHERE id=1', (body.size,))
    return {'size': body.size}


class DraftFile(BaseModel):
    id: str
    digest: str


class Draft(BaseModel):
    name: str = Field(max_length=100, default='')
    files: list[DraftFile] = Field(min_length=1)


@router.post('/api/files/drafts')
def create_draft(body: Draft):
    return create_batch(body)


@router.get('/api/files/classification/template')
def classification_template(book: str=''):
    rules=None
    if book:
        with store.db() as db:
            row=db.execute('SELECT rules FROM classification_books WHERE id=?',(book,)).fetchone()
        if not row:
            raise HTTPException(404,'No saved workbook for this batch.')
        rules=json.loads(row[0])
    return Response(batch_rules.template(rules),media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition':'attachment; filename="Classification-rules.xlsx"'})


@router.post('/api/files/drafts/excel')
def excel_draft(file: UploadFile, selection: str = Form(...)):
    try:
        body=Draft.model_validate_json(selection)
    except ValueError:
        raise HTTPException(400,'Check the selected batch files.') from None
    return create_batch(body,batch_rules.parse(file.file))


def create_batch(body, rules=None):
    identity = uuid.uuid4().hex
    created = datetime.now().astimezone().isoformat(timespec='seconds')
    name = body.name.strip() or 'Batch ' + identity[:8].upper()
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        if len(body.files) > batch_limit(db):
            raise HTTPException(400, 'Selection exceeds the saved batch size.')
        for item in body.files:
            row = db.execute("""SELECT id FROM inventory WHERE id=? AND digest=? AND document_id IS NOT NULL
                                AND state IN (?,?) AND output IS NULL""",
                             (item.id, item.digest, inventory.READY, inventory.REJECTED)).fetchone()
            if not row:
                raise HTTPException(409, 'File changed or already renamed. Refresh the list.')
            db.execute('DELETE FROM rename_queue WHERE inventory_id=? AND digest<>?', (item.id, item.digest))
            if not db.execute('INSERT OR IGNORE INTO rename_queue VALUES (?,?,?,?,?)',
                              (item.id, item.digest, identity, name, created)).rowcount:
                raise HTTPException(409, 'A selected file already belongs to a batch. Refresh the list.')
        if rules:
            batch_rules.save(db,identity,name,created,rules)
    return {'id': identity, 'name': name}


@router.delete('/api/files/drafts/{identity}')
def discard_draft(identity: str):
    with store.db() as db:
        batch_rules.discard(db,identity)
        db.execute('DELETE FROM rename_queue WHERE draft_id=?', (identity,))
    return {'removed': True}


@router.get('/api/files')
def listing():
    with store.db() as db:
        db.execute('BEGIN')
        drafts = {}
        for row in db.execute("""SELECT q.* FROM rename_queue q JOIN inventory i
              ON i.id=q.inventory_id AND i.digest=q.digest WHERE i.state IN (?,?)
              AND i.output IS NULL ORDER BY q.created DESC""", (inventory.READY, inventory.REJECTED)):
            draft = drafts.setdefault(row['draft_id'], dict(id=row['draft_id'], name=row['name'],
                                                           created=row['created'], ids=[]))
            draft['ids'].append(row['inventory_id'])
        has_scans = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='source_scan_jobs'").fetchone()
        scanning = bool(has_scans and db.execute(
            "SELECT 1 FROM source_scan_jobs WHERE status IN ('Queued','Running','Pausing') LIMIT 1").fetchone())
        return {'states': inventory.STATES, 'files': list(inventory.files(db)), 'scanning': scanning,
                'batchSize': batch_limit(db), 'drafts': list(drafts.values()),
                'rules': db.execute('SELECT count(*) FROM tag_rules').fetchone()[0]}


@router.get('/api/file-details/{kind}/{identity}')
def file_details(kind: str, identity: str):
    """Expand search hits only inside an unlocked workspace."""
    with store.db() as db:
        if kind == 'document':
            doc_id = identity
            rows = db.execute('SELECT * FROM inventory WHERE document_id=? ORDER BY relative', (identity,)).fetchall()
        elif kind == 'file':
            rows = db.execute('SELECT * FROM inventory WHERE id=?', (identity,)).fetchall()
            if not rows:
                raise HTTPException(404, 'File is no longer indexed.')
            doc_id = rows[0]['document_id']
        else:
            raise HTTPException(404, 'Unknown file type.')
        doc = db.execute("""SELECT d.filename, s.text FROM documents d
                            LEFT JOIN document_search s ON s.document_id=d.id WHERE d.id=?""", (doc_id,)).fetchone()
        if not doc and not rows:
            raise HTTPException(404, 'Document not found.')
        locations = []
        for row in rows:
            for target, path in [('source', str(Path(row['root']) / row['relative'])), ('output', row['output'])]:
                if path:
                    locations.append(dict(id=row['id'], target=target, path=path, state=row['state']))
        return dict(document=doc_id if doc else None, text=doc['text'] or '' if doc else '',
                    filename=Path(rows[0]['relative']).name if kind == 'file' or not doc else doc['filename'],
                    locations=locations,fields=[dict(j,source=row['root']) for row in rows for j in db.execute('SELECT * FROM flow_jobs WHERE file=?',(row['id'],))] if has_flow(db) else [])


def explorer_path(identity, target):
    with store.db() as db:
        row = db.execute('SELECT root,relative,output FROM inventory WHERE id=?', (identity,)).fetchone()
    if not row:
        raise HTTPException(404, 'File is no longer indexed.')
    if target == 'source':
        root = Path(row['root'])
        path = root / row['relative']
    elif target == 'output' and row['output']:
        root = config.OUT_DIR / 'Docs'
        path = Path(row['output'])
    else:
        raise HTTPException(404, 'Location not available.')
    try:
        if not root.is_absolute() or not path.resolve(strict=True).is_relative_to(root.resolve(strict=True)):
            raise HTTPException(403, 'File is outside the recorded folder.')
        if path.is_file():
            return path
    except (OSError, RuntimeError):
        pass
    raise HTTPException(404, 'File unavailable. Check whether it was moved or the drive is disconnected.')


@router.post('/api/files/{identity}/reveal/{target}')
def reveal_file(identity: str, target: str, request: Request):
    if os.name != 'nt' or not request.client or request.client.host not in ('127.0.0.1', '::1'):
        raise HTTPException(400, 'Open Project RICH on the Windows host or copy the path.')
    path = explorer_path(identity, target)
    try:
        explorer = Path(os.environ['SystemRoot']) / 'explorer.exe'
        subprocess.Popen([str(explorer), '/select,', str(path)])
    except OSError:
        raise HTTPException(503, 'Could not open File Explorer. Copy the path instead.') from None
    return {'opened': True}


def publish(snapshot, filename, digest, directory=None):
    directory = directory or config.OUT_DIR / 'Docs'
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / filename
    if target.name != filename or ':' in filename:
        raise ValueError('Invalid output name')
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        shutil.copyfile(snapshot, temporary)
        if sha256_file(temporary) != digest:
            raise ValueError('Snapshot changed. Rescan the source.')
        if os.name == 'nt':
            temporary.rename(target)
        else:
            os.link(temporary, target)
    except FileExistsError:
        raise ValueError('Destination filename already exists') from None
    finally:
        temporary.unlink(missing_ok=True)
    return str(target)


@router.post('/api/files/{identity}/rename')
def rename(identity: str):
    with store.db() as db:
        row = db.execute("""SELECT i.*,d.path FROM inventory i LEFT JOIN documents d
                            ON d.id=i.document_id WHERE i.id=?""", (identity,)).fetchone()
    if not row or row['state'] not in (inventory.READY, inventory.REJECTED):
        raise HTTPException(409, 'Refresh Docs and select a pending or failed rename.')
    snapshot = Path(row['path'] or '')
    result = process_file(snapshot, Path(row['relative']).name, config.OUT_DIR / 'Docs',
                          config.REVIEW_DIR, dry_run=True)
    error = result.error or result.reason
    output = None
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        if not db.execute('SELECT 1 FROM inventory WHERE id=? AND digest=? AND state=?',
                          (identity, row['digest'], row['state'])).fetchone():
            raise HTTPException(409, 'File status changed. Refresh Docs.')
        if result.status == 'ready':
            try:
                output = publish(snapshot, result.new_name, row['digest'])
            except (ValueError, OSError) as exc:
                error = str(exc)
        state = inventory.RENAMED if output else inventory.REJECTED
        db.execute('UPDATE inventory SET state=?,output=?,error=? WHERE id=?',
                   (state, output, error, identity))
    return {'state': state, 'output': output, 'error': error}


@router.get('/api/files/classification')
def get_classification():
    with store.db() as db:
        return dict(config=classification.load(db).config, defaults=classification.DEFAULTS)


@router.put('/api/files/classification')
def save_classification(data: dict):
    if 'rules' not in data:
        raise HTTPException(400, 'Provide the classification rule list.')
    model = classification.Classifier(data)
    with store.db() as db:
        db.execute('CREATE TABLE IF NOT EXISTS classification_settings (id INTEGER PRIMARY KEY, data TEXT)')
        db.execute('INSERT OR REPLACE INTO classification_settings VALUES (1,?)', (json.dumps(model.config),))
        remember(db, 'Classification', model.config)
        if has_flow(db):
            rules=flow.definitions(db)
            if rules[flow.TYPE].method=='Document type':
                flow.enqueue(db,flow.TYPE)
                flow.cascade(db,rules,flow.TYPE,None)
    return model.config


@router.post('/api/files/classification/test')
def test_classification(data: dict):
    model = classification.Classifier(data)
    text, name = data.get('text',''), data.get('filename','')
    if not isinstance(text,str) or not isinstance(name,str) or not (text.strip() or name.strip()):
        raise HTTPException(400, 'Enter document text or a filename.')
    kind, reason = model.classify(text, name)
    return dict(name=kind, code=model.codes[kind], reason=reason)


@router.get('/api/files/batch')
def batch_data(draft: str = ''):
    with store.db() as db:
        classifier = classification.load(db)
        rows = db.execute("""SELECT i.*, d.path, d.filename AS indexed_name, s.text AS body,
            (SELECT group_concat(tag,'|') FROM file_tags WHERE document_id=i.document_id AND evidence!='Batch rule') tags,
            (SELECT evidence FROM file_tags WHERE document_id=i.document_id AND evidence!='Batch rule' LIMIT 1) keyword
            FROM inventory i JOIN documents d ON d.id=i.document_id
            LEFT JOIN document_search s ON s.document_id=i.document_id
            WHERE i.state IN (?,?,?) ORDER BY i.relative COLLATE NOCASE""",
            (inventory.READY, inventory.REJECTED, inventory.RENAMED)).fetchall()
        saved = db.execute('SELECT data FROM batch_settings WHERE id=1').fetchone()
        snapshots={r['inventory_id']:r for r in db.execute(
            'SELECT * FROM classified_files WHERE batch_id=?',(draft,))} if draft else {}
        extra_fields=sorted({key for book in db.execute('SELECT rules FROM classification_books')
                             for key in json.loads(book[0]) if key not in
                             (batch_rules.TYPE,batch_rules.CLIENT,batch_rules.CREATED)})
        for r in db.execute('SELECT DISTINCT kind FROM classified_files'):
            classifier.codes.setdefault(r['kind'],'')
        processing=has_flow(db)
        extracted=flow.values_for(db) if processing else {}
        field_types={r.name:r.dtype for r in flow.definitions(db).values() if r.enabled} if processing else {}
        blocked={x[0] for x in db.execute("SELECT DISTINCT file FROM flow_jobs WHERE state='Review'")} if processing else set()
        sources={x[0]:x[1] for x in db.execute('SELECT id,name FROM project_sources')} if processing else {}
    files=[]
    for row in rows:
        snapshot=snapshots.get(row['id'])
        item=batch.fields(row, None if snapshot else classifier)
        fields=extracted.get(row['id'],{})
        item.update(sourceId=row['source'],processed=fields,revision=stamp(fields),ambiguous=row['id'] in blocked)
        if flow.TYPE in fields:
            item['type']=fields[flow.TYPE]
            classifier.codes.setdefault(item['type'],'')
        if snapshot and snapshot['document_id']==row['document_id']:
            item.update(type=snapshot['kind'],batchClient=snapshot['client'],creationDate=snapshot['created'],
                        batchFields=json.loads(snapshot['fields']))
        files.append(item)
    return dict(settings=json.loads(saved[0]) if saved else {}, files=files,
                fields=list(field_types),dateFields=[k for k,v in field_types.items() if v=='Date'],sources=sources,types=classifier.codes, extraFields=extra_fields, done=inventory.RENAMED,
                root=str(config.OUT_DIR / 'Docs'))


@router.get('/api/files/history')
def history():
    batches = {}
    with store.db() as db:
        for row in db.execute("""SELECT h.*, (SELECT name FROM rename_names WHERE batch_id=h.batch_id) name,
                                 (SELECT id FROM classification_books WHERE id=h.draft_id) book,
                                 CASE WHEN h.inventory_id IS NULL THEN
                                    (SELECT i.id FROM inventory i WHERE i.output=h.output LIMIT 1)
                                   ELSE (SELECT i.id FROM inventory i WHERE i.id=h.inventory_id AND i.digest=h.digest)
                                 END identity
                                 FROM rename_history h ORDER BY h.rowid DESC"""):
            item = batches.setdefault(row['batch_id'], dict(id=row['batch_id'], name=row['name'], created=row['created'],book=row['book'],
                                                             succeeded=0, failed=0, skipped=0, files=[]))
            item['files'].append(dict(id=row['identity'], original=row['original'], status=row['status'],
                                      output=row['output'], error=row['error']))
            item[row['status'].lower()] += 1
    return list(batches.values())


class Approval(BaseModel):
    revision: str=''
    id: str
    digest: str
    folder: str
    filename: str
    state: str


class Batch(BaseModel):
    draft: str | None = None
    items: list[Approval] = Field(min_length=1)


@router.post('/api/files/batch')
def approve(request: Batch):
    with store.db() as db:
        if len(request.items) > batch_limit(db):
            raise HTTPException(400, 'Batch exceeds the saved limit. Deselect files or increase the batch size.')
        if request.draft:
            members = db.execute('SELECT * FROM rename_queue WHERE draft_id=?', (request.draft,)).fetchall()
            allowed = {(r['inventory_id'], r['digest']) for r in members}
            # A second approval from another open tab may arrive after success
            # removed these entries from the queue. Only accept proven prior members.
            prior = db.execute("""SELECT h.inventory_id, h.digest, n.name FROM rename_history h
                JOIN inventory i ON i.id=h.inventory_id AND i.digest=h.digest
                JOIN rename_names n ON n.batch_id=h.batch_id
                WHERE h.draft_id=? AND h.status='Succeeded' AND i.state=?""",
                (request.draft, inventory.RENAMED)).fetchall()
            allowed.update((r['inventory_id'], r['digest']) for r in prior)
            if any((item.id, item.digest) not in allowed for item in request.items):
                raise HTTPException(409, 'Batch membership changed. Refresh the batch.')
            draft_name = (members or prior)[0]['name']
    paths = {(item.folder.casefold(), item.filename.casefold()) for item in request.items}
    if len(paths) != len(request.items) or len({item.id for item in request.items}) != len(request.items):
        raise HTTPException(400, 'Duplicate files or destinations in batch.')
    results = []
    batch_id = uuid.uuid4().hex
    created = datetime.now().astimezone().isoformat(timespec='seconds')
    for item in request.items:
        with store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            if request.draft:
                db.execute('INSERT OR IGNORE INTO rename_names VALUES (?,?)', (batch_id, draft_name))
            row = db.execute("""SELECT i.*,d.path FROM inventory i LEFT JOIN documents d
                                ON d.id=i.document_id WHERE i.id=?""", (item.id,)).fetchone()
            reserved = db.execute('SELECT draft_id FROM rename_queue WHERE inventory_id=? AND digest=?',
                                  (item.id, item.digest)).fetchone()
            original = str(Path(row['root']) / row['relative']) if row else item.id
            output = error = None
            if row and row['digest'] == item.digest and row['state'] == inventory.RENAMED:
                status = 'Skipped'
                output = row['output']
            elif has_flow(db) and (db.execute("SELECT 1 FROM flow_jobs WHERE file=? AND state='Review'",(item.id,)).fetchone()
                    or (item.revision and item.revision!=stamp(flow.inputs(db,item.id)))):
                status='Failed'
                error='Processed fields changed or a relationship needs review. Refresh the batch.'
            elif (not row or row['digest'] != item.digest or row['state'] != item.state
                  or row['state'] not in (inventory.READY, inventory.REJECTED)
                  or (reserved[0] if reserved else None) != request.draft):
                status = 'Failed'
                error = 'File or batch changed. Refresh the batch.'
            else:
                try:
                    if not row['path']:
                        raise ValueError('Saved document unavailable. Rescan the source.')
                    folder = batch.destination(config.OUT_DIR / 'Docs', item.folder, item.filename, row['relative'])
                    output = publish(Path(row['path']), item.filename, item.digest, folder)
                except (OSError, ValueError, RuntimeError) as exc:
                    error = str(exc)
                status = 'Succeeded' if output else 'Failed'
                state = inventory.RENAMED if output else inventory.REJECTED
                db.execute('UPDATE inventory SET state=?,output=?,error=? WHERE id=?',
                           (state, output, error, item.id))
            db.execute("""INSERT INTO rename_history
                       (batch_id,created,original,output,error,status,inventory_id,digest,draft_id)
                       VALUES (?,?,?,?,?,?,?,?,?)""",
                       (batch_id,created,original,output,error,status,item.id,item.digest,request.draft))
            if status != 'Failed':
                db.execute('DELETE FROM rename_queue WHERE inventory_id=? AND digest=?', (item.id,item.digest))
            results.append(dict(id=item.id, original=original, status=status, output=output, error=error))
    return results


@router.post('/api/files/rule-test')
def test_input(file: UploadFile | None = None, text: str = Form(''),
               relative: str = Form('sample.txt'), created: str = Form('')):
    """Extract one transient sample. Client paths are labels, never filesystem targets."""
    from .acquire import acquire
    from .detect import detect

    parts = relative.replace('\\', '/').split('/')
    if any(not part.strip() or part in ('.', '..') or ':' in part for part in parts):
        raise HTTPException(400, 'Enter a file name or a relative folder and file name.')
    name = Path(parts[-1])
    if not name.suffix:
        raise HTTPException(400, 'Include the file extension.')
    if file is None and not text.strip():
        raise HTTPException(400, 'Paste document text to test.')
    with tempfile.TemporaryDirectory() as tmp:
        sample = Path(tmp) / 'input'
        if file is not None:
            try:
                with sample.open('wb') as out:
                    shutil.copyfileobj(file.file, out)
                record = acquire(sample, detect(sample, name.name), cache_result=False)
                text = '\n'.join(record.lines)
            except Exception as exc:
                raise HTTPException(400, f'Could not read {name.name}. {exc}') from None
        tags = []
        keyword = ''
        with store.db() as db:
            for kind, pattern, tag in db.execute('SELECT * FROM tag_rules'):
                try:
                    hit = inventory.compile_rule(kind, pattern).search(text, timeout=0.1)
                except TimeoutError:
                    raise HTTPException(400, f'Tag rule timed out for {tag}') from None
                if hit:
                    tags.append(tag)
                    keyword = keyword or hit.group()[:160]
        with store.db() as db:
            classifier = classification.load(db)
        fields = batch.fields(dict(body=text, relative=relative.replace('\\','/'), root='', path=str(sample),
                                   tags='|'.join(tags), keyword=keyword, state='Test', created=created,
                                   id='test-'+uuid.uuid4().hex, digest=sha256_file(sample) if file else None), classifier)
        if file is None:
            fields.pop('bookError', None)
        return fields


@router.post('/api/files/lookup')
def lookup_book(file: UploadFile):
    try:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'map.xlsx'
            with path.open('wb') as stream:
                shutil.copyfileobj(file.file, stream)
            return batch.workbook(path)
    except Exception:
        raise HTTPException(400, 'Check workbook format and size (150,000 cells, 256 columns).') from None


def download(book, name):
    for sheet in book:
        sheet.freeze_panes = 'B2'
        if not sheet.auto_filter.ref:
            sheet.auto_filter.ref = sheet.dimensions
        sheet.row_dimensions[1].height = 23
        for cell in sheet[1]:
            cell.font = Font(bold=True, color='FFFFFF')
            cell.fill = PatternFill('solid', fgColor='203E5A')
        for index, column in enumerate(sheet.columns, 1):
            width = max(len(str(cell.value or '')) for cell in column)
            sheet.column_dimensions[get_column_letter(index)].width = min(82, max(16, width + 4))
    buf = BytesIO()
    book.save(buf)
    return Response(buf.getvalue(), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': f'attachment; filename="{name}.xlsx"'})


def append_text(sheet, values):
    sheet.append(values)
    for column in range(1, len(values)+1):
        cell = sheet.cell(sheet.max_row, column)
        if isinstance(cell.value, str):
            cell.data_type = 's'


@router.get('/api/files/report')
def report():
    book = Workbook()
    summary = book.active
    summary.title = 'Summary'
    sheet = book.create_sheet('Files')
    sheet.append(['File Name', 'Status', 'Previous Folder', 'Previous File Name', 'Current Folder',
                  'Current File Name', 'Error Summary', 'UUID', 'Checksum Prefix', 'Created (UTC)', 'Created By', 'Tags'])
    counts = Counter()
    with store.db() as db:
        for row in inventory.files(db):
            counts[row['state']] += 1
            append_text(sheet, [row[key] for key in ('previous_name','state','previous_folder','previous_name',
                        'current_folder','current_name','error','id','code','created','author','tags')])
        if has_flow(db):
            fields=book.create_sheet('Processed fields')
            fields.append(['File UUID','File','Field','Value','Status','Version','Evidence','Related UUID'])
            for row in db.execute("""SELECT j.file,i.relative,j.name,j.value,j.state,j.version,j.evidence,j.related
                                    FROM flow_jobs j JOIN inventory i ON i.id=j.file"""):
                append_text(fields,list(row))
    summary.append(['Status', 'File count'])
    for state in inventory.STATES:
        summary.append([state, counts[state]])
    summary.append(['Total', sum(counts.values())])
    summary.append(['Generated', datetime.now().astimezone().isoformat(timespec='seconds')])
    summary.auto_filter.ref = 'A1:B6'
    batches = book.create_sheet('Rename batches')
    batches.append(['Batch ID', 'Name', 'Date', 'Total', 'Succeeded', 'Failed', 'Skipped'])
    details = book.create_sheet('Rename results')
    details.append(['Batch ID', 'Name', 'Original file', 'Status', 'Destination', 'Reason'])
    for item in history():
        label = [item['id'], item['name']]
        append_text(batches, label + [item['created'], len(item['files']), item['succeeded'], item['failed'], item['skipped']])
        for file in item['files']:
            reason = 'Already renamed' if file['status'] == 'Skipped' else file['error']
            append_text(details, label + [file['original'], file['status'], file['output'], reason])
    return download(book, 'project-rich-status')


HEADERS = ['Match Type', 'Pattern', 'Tag']


@router.get('/api/files/rules')
def template():
    book = Workbook()
    sheet = book.active
    sheet.title = 'Tag rules'
    sheet.append(HEADERS)
    with store.db() as db:
        rows = db.execute('SELECT * FROM tag_rules').fetchall()
    for row in rows or [('keyword','Caltex','CTX'), ('regex',r'\bPO-\d+\b','PO')]:
        append_text(sheet, list(row))
    return download(book, 'tag-rules')


@router.post('/api/files/rules')
def apply_rules(file: UploadFile):
    try:
        book = load_workbook(BytesIO(file.file.read()), read_only=True)
    except Exception:
        raise HTTPException(400, 'Upload a valid Excel workbook (.xlsx).') from None
    rules = []
    try:
        rows = book.active.iter_rows(values_only=True)
        if list(next(rows, ()))[:3] != HEADERS:
            raise ValueError('Use the columns Match Type, Pattern and Tag.')
        for number, row in enumerate(rows, 2):
            if not any(row):
                continue
            kind, pattern, tag = [str(value or '').strip() for value in row[:3]]
            kind = kind.lower()
            if kind not in ('keyword', 'regex') or not pattern or not tag:
                raise ValueError(f'Check the match type, pattern and tag in row {number}.')
            try:
                inventory.compile_rule(kind, pattern)
            except regex.error as exc:
                raise ValueError(f'Invalid regex in row {number}. {exc}') from None
            rules.append((kind, pattern, tag))
        with store.db() as db:
            db.execute('DELETE FROM tag_rules')
            db.executemany('INSERT INTO tag_rules VALUES (?,?,?)', rules)
            remember(db, 'Tags', rules)
            db.execute('DELETE FROM file_tags')
            for row in db.execute('SELECT document_id AS id, text AS search_text FROM document_search'):
                inventory.tag_document(db, row['id'], row['search_text'])
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    finally:
        book.close()
    return {'rules': len(rules)}


@router.get('/search', response_class=HTMLResponse)
def search_page(request: Request):
    html = render_page('search')
    if request.state.unlocked:
        html = html.replace('id="lock" hidden', 'id="lock"').replace('id="unlock"', 'id="unlock" hidden')
    return html


@router.get('/api/search')
def search(q: str = '', tag: str = '', lifecycle: str = '', offset: int = 0, source: str = '', kind: str = '',
           book: str = '', client: str = '', created: str = '',field: str='',value: str='',comparison: str='equals'):
    from .documents_api import library
    if len(q) > 500 or offset < 0:
        raise HTTPException(400, 'Check search length and page number.')
    if not (q.strip() or tag.strip() or lifecycle or source or kind or book or client or created or field):
        with store.db() as db:
            names=[r.name for r in flow.definitions(db).values() if r.enabled] if has_flow(db) else []
            types = list(classification.load(db).codes)
            if names:
                types.extend(v for v, in db.execute("SELECT DISTINCT value FROM flow_jobs WHERE name='Document Type' AND value!=''") if v not in types)
            books = [dict(r) for r in db.execute('SELECT id,name,created FROM classification_books ORDER BY created DESC')]
            book_types = [r[0] for r in db.execute('SELECT DISTINCT kind FROM classified_files ORDER BY kind')]
            sources = []
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='project_sources'").fetchone():
                sources = [dict(row) for row in db.execute('SELECT id,name FROM project_sources ORDER BY name')]
            tags = [r[0] for r in db.execute('SELECT DISTINCT tag FROM file_tags ORDER BY tag')]
        from .source_setup import needs_setup
        return dict(items=[], total=0, states=inventory.STATES, sources=sources, tags=tags,
                    fields=names,
                    setup_required=needs_setup(store),
                    types=types,books=books,bookTypes=book_types)
    tokens = re.findall(r'\w+', q)[:20]
    params = []
    conditions = []
    if field:
        op={'equals':'v.value=? COLLATE NOCASE','contains':'instr(lower(v.value),lower(?))>0',
            'greater':'CAST(v.value AS REAL)>CAST(? AS REAL)','less':'CAST(v.value AS REAL)<CAST(? AS REAL)'}.get(comparison)
        if not op:raise HTTPException(400,'Unknown field comparison.')
        match="v.name=? AND v.state IN ('Matched','Verified')"
        params.append(field)
        if comparison in ('greater','less') and value:
            with store.db() as check_db:
                rule=flow.definitions(check_db).get(field)
                if not rule or rule.dtype!='Number':flow.invalid('Select a numeric field for this comparison.')
            try:value=flow.typed(value,'Number')
            except ValueError:flow.invalid('Enter a number.')
        if value:
            match+=' AND '+op
            params.append(value)
        if source:
            match+=' AND f.source=?'
            params.append(source)
        conditions.append('d.id IN (SELECT f.document_id FROM flow_jobs v JOIN inventory f ON v.file=f.id WHERE '+match+')')
    if tag.strip():
        conditions.append('EXISTS (SELECT 1 FROM file_tags t WHERE t.document_id=d.id AND t.tag=? COLLATE NOCASE)')
        params.append(tag.strip())
    if lifecycle or source:
        conditions.append('EXISTS (SELECT 1 FROM inventory i WHERE i.document_id=d.id'
                          + (' AND i.state=?' if lifecycle else '')
                          + (' AND i.source=?' if source else '') + ')')
        params.extend(v for v in (lifecycle, source) if v)
    scoped = bool(book or client.strip() or created)
    if scoped:
        tests=[]
        match_params=[]
        for key,value in [('batch_id',book),('client',client.strip()),('created',created),('kind',kind)]:
            if value:
                tests.append('cf.'+key+'=?')
                match_params.append(value)
        params.extend(match_params)
        conditions.append('d.id IN (SELECT cf.document_id FROM classified_files cf WHERE '+' AND '.join(tests)+')')
    elif kind:
        with store.db() as type_db:
            if has_flow(type_db):
                conditions.append("""(EXISTS (SELECT 1 FROM inventory f JOIN flow_jobs j ON j.file=f.id
                    WHERE f.document_id=d.id AND (?='' OR f.source=?) AND j.name='Document Type' AND j.value=?)
                    OR (NOT EXISTS (SELECT 1 FROM inventory f JOIN flow_jobs j ON j.file=f.id WHERE f.document_id=d.id
                    AND (?='' OR f.source=?) AND j.name='Document Type' AND j.value!='') AND document_type(s.text,d.filename)=?))""")
                params.extend((source,source,kind,source,source,kind))
            else:
                conditions.append('document_type(s.text,d.filename)=?')
                params.append(kind)
    if tokens and library.fts:
        table = 'document_search_fts'
        excerpt = "snippet(document_search_fts, 2, '', '', ' ... ', 36)"
        conditions.append('document_search_fts MATCH ?')
        params.append(' AND '.join('"' + token + '"' for token in tokens))
        order = 'rank'
    else:
        table = 'document_search'
        excerpt = 'substr(s.text,1,450)'
        order = 'd.updated DESC'
        if q:
            conditions.append("instr(lower(s.filename||' '||s.text||' '||s.metadata),lower(?))>0")
            params.append(q)
    query = f'FROM {table} s JOIN documents d ON d.id=s.document_id'
    if conditions:
        query += ' WHERE ' + ' AND '.join(conditions)
    with store.db() as db:
        db.execute('BEGIN')
        classifier = classification.load(db)
        # SQLite masks exceptions raised by a user-defined function. Preserve
        # pattern timeouts and stop evaluating subsequent records on failure.
        failure = []
        def classify(text, filename):
            if not failure:
                try:
                    return classifier.kind(text, filename)
                except HTTPException as exc:
                    failure.append(exc)
            return None
        db.create_function('document_type', 2, classify)
        total = db.execute('SELECT count(*) ' + query, params).fetchone()[0]
        if failure:
            raise failure[0]
        rows = db.execute(f'SELECT d.id,d.filename,s.text,{excerpt} AS excerpt {query} ORDER BY {order},d.id LIMIT 30 OFFSET ?',
                          (*params, offset))
        items = []
        processing=has_flow(db)
        for row in rows:
            processed=[dict(x) for x in db.execute("""SELECT DISTINCT j.name,j.value FROM flow_jobs j JOIN inventory i
                ON i.id=j.file WHERE i.document_id=? AND (?='' OR i.source=?) AND j.state IN ('Matched','Verified')""",
                (row['id'],source,source))] if processing else []
            tags = db.execute('SELECT tag FROM file_tags WHERE document_id=?', (row['id'],))
            matches=[]
            if scoped:
                matches=[dict(r) for r in db.execute(
                    'SELECT DISTINCT b.name,cf.kind,cf.client,cf.created FROM classified_files cf '
                    'JOIN classification_books b ON b.id=cf.batch_id WHERE cf.document_id=? AND '+' AND '.join(tests),
                    (row['id'],*match_params))]
            items.append(dict(id=row['id'],filename=row['filename'], excerpt=row['excerpt'],
                              type=matches[0]['kind'] if matches else kind or next((p['value'] for p in processed if p['name']==flow.TYPE),None) or classifier.kind(row['text'],row['filename']),
                              processed=processed,classifications=matches,tags=[r[0] for r in tags]))
        if failure:
            raise failure[0]
    return dict(items=items, total=total, states=inventory.STATES)
