"""Optional Excel classifications frozen when a rename draft is created."""
import json
from datetime import date, datetime
from io import BytesIO
from zipfile import ZipFile
import regex
from fastapi import HTTPException
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from . import classification

TYPE, CLIENT, CREATED = 'Document Type', 'Client Code', 'Creation Date'


def initialize(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS classification_books(
      id TEXT PRIMARY KEY, name TEXT, created TEXT, rules TEXT);
    CREATE TABLE IF NOT EXISTS classified_files(
      batch_id TEXT, inventory_id TEXT, document_id TEXT, kind TEXT, client TEXT COLLATE NOCASE,
      created TEXT, fields TEXT, PRIMARY KEY(batch_id,inventory_id));
    CREATE INDEX IF NOT EXISTS classified_doc ON classified_files(document_id);
    CREATE INDEX IF NOT EXISTS classified_kind ON classified_files(kind,document_id);
    CREATE INDEX IF NOT EXISTS classified_client ON classified_files(client,document_id);
    CREATE INDEX IF NOT EXISTS classified_date ON classified_files(created,document_id);
    """)


def template(rules=None):
    book = Workbook()
    book.remove(book.active)
    if rules is None:
        rules={TYPE:[('Delivery receipt','DELIVERY RECEIPT')], CLIENT:[('CTX','Caltex')],
               CREATED:[('$1',r'regex:Creation Date\s*:\s*(\d{4}-\d{2}-\d{2})')]}
    for title, rows in rules.items():
        sheet = book.create_sheet(title)
        sheet.append(['VALUE','RULE'])
        for row in rows:
            sheet.append(row)
        sheet.freeze_panes = 'A2'
        for cell in sheet[1]:
            cell.fill = PatternFill('solid', fgColor='0C193F')
            cell.font = Font(bold=True,color='FFFFFF')
        sheet.column_dimensions['A'].width = 28
        sheet.column_dimensions['B'].width = 75
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def parse(stream):
    try:
        # Python 3.10 upload spools lack the seekable() method used by zipfile.
        raw=stream.read(20_000_001)
        if len(raw)>20_000_000:
            raise HTTPException(400,'Use a workbook under 20 MB.')
        stream=BytesIO(raw)
        with ZipFile(stream) as archive:
            if sum(f.file_size for f in archive.infolist()) > 20_000_000:
                raise HTTPException(400,'Use a workbook under 20 MB uncompressed.')
        stream.seek(0)
        book = load_workbook(stream, read_only=True)
        rules = {}
        try:
            for sheet in book.worksheets:
                title = sheet.title.strip()
                title = next((k for k in (TYPE,CLIENT,CREATED) if k.casefold()==title.casefold()),title)
                if not title or title in rules or '{' in title or '}' in title or title.casefold() in ('__proto__','constructor','prototype'):
                    raise HTTPException(400,'Use distinct worksheet names.')
                rows = sheet.iter_rows(max_col=2, values_only=True)
                if [str(c).strip().upper() for c in next(rows,())] != ['VALUE','RULE']:
                    raise HTTPException(400,f'{title} needs VALUE and RULE in row 1.')
                rules[title] = []
                for n,(value,rule) in enumerate(rows,2):
                    if n>10001:
                        raise HTTPException(400,'Use at most 10,000 rows per worksheet.')
                    if value is None and rule is None:
                        continue
                    if isinstance(value,datetime):
                        value=value.date()
                    cells = [str(c).strip() if c is not None else '' for c in (value,rule)]
                    if any(not c or c.startswith('=') or len(c)>500 for c in cells):
                        raise HTTPException(400,f'{title} row {n} needs two plain values, up to 500 characters.')
                    rules[title].append(cells)
        finally:
            book.close()
        if not any(rules.values()):
            raise HTTPException(400,'Add at least one rule.')
        return rules
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(400,'Cannot read this workbook. Upload a valid .xlsx file.') from None


def compile_rules(rules):
    compiled = {}
    for title,rows in rules.items():
        compiled[title] = []
        for value,rule in rows:
            is_regex = rule.lower().startswith('regex:')
            expr = rule[6:].strip() if is_regex else regex.escape(rule)
            try:
                pattern = regex.compile(expr,regex.I|regex.M)
            except (regex.error,ValueError,OverflowError):
                raise HTTPException(400,f'{title}: invalid pattern {rule}') from None
            if not expr or (value=='$1' and not pattern.groups):
                raise HTTPException(400,f'{title}: $1 requires a regex with a capture group.')
            if title==CREATED and value!='$1':
                value=iso(value)
            compiled[title].append((value,pattern))
    return compiled


def iso(value):
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise HTTPException(400,f'Invalid creation date {value[:40]}. Use YYYY-MM-DD.') from None


def evaluate(compiled,text):
    fields = {}
    for title,rows in compiled.items():
        for value,pattern in rows:
            try:
                match=pattern.search(text,timeout=0.05)
            except TimeoutError:
                raise HTTPException(400,f'{title} pattern timed out. Simplify it.') from None
            if match:
                result=(match[1] or '').strip() if value=='$1' else value
                if not result:
                    continue
                if len(result)>200:
                    raise HTTPException(400,f'{title} result exceeds 200 characters.')
                if title==TYPE and (not regex.fullmatch(r'[\w][\w .()&-]{0,79}',result) or
                        result.casefold() in ('any document','__proto__','constructor','prototype')):
                    raise HTTPException(400,'Use a document type name without special characters or path separators.')
                fields[title]=iso(result) if title==CREATED else result
                break
    return fields


def save(db,identity,name,created,rules):
    compiled=compile_rules(rules)
    model=classification.load(db)
    db.execute('INSERT INTO classification_books VALUES(?,?,?,?)',(identity,name,created,json.dumps(rules)))
    for row in db.execute("""SELECT i.id,i.document_id,d.filename,s.text FROM rename_queue q
            JOIN inventory i ON i.id=q.inventory_id JOIN documents d ON d.id=i.document_id
            LEFT JOIN document_search s ON s.document_id=d.id WHERE q.draft_id=?""",(identity,)):
        text=row['text'] or ''
        fields=evaluate(compiled,text)
        kind=fields.get(TYPE) or model.kind(text,row['filename'])
        db.execute('INSERT INTO classified_files VALUES(?,?,?,?,?,?,?)',
                   (identity,row['id'],row['document_id'],kind,fields.get(CLIENT,''),fields.get(CREATED,''),json.dumps(fields)))


def discard(db,identity):
    db.execute("""DELETE FROM classified_files WHERE batch_id=? AND inventory_id IN
                  (SELECT inventory_id FROM rename_queue WHERE draft_id=?)""",(identity,identity))
    db.execute("""DELETE FROM classification_books WHERE id=? AND NOT EXISTS
                  (SELECT 1 FROM classified_files WHERE batch_id=?)""",(identity,identity))
