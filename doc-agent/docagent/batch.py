"""Materialize the indexed fields used by batch rename rules."""
from datetime import date, datetime
from pathlib import Path, PureWindowsPath
import re

from openpyxl import load_workbook

from .extract import _dates_in_line, _score_label


def dates(text):
    """Keep evidence and ties. Never infer an issue date from file metadata."""
    found = []
    previous = ''
    for line in text.splitlines():
        end = 0
        for start, stop, day, raw, ambiguous in _dates_in_line(line):
            label = line[end:start].strip(' :|\t-')
            if not label and not end and re.fullmatch(r'[\w ]{1,45}:?', previous):
                if re.search(r'date|due|issued|delivery|valid|expiry', previous, re.I):
                    label = previous.rstrip(':')
            end = stop
            rank = _score_label(label)
            if re.search(r'\b(due|delivery|expiry|expires|valid|printed|ship|payment)\b', label, re.I):
                rank = -1
            elif re.search(r'\b(?:PO|SO|RFQ|invoice|order|quotation|document|issue)\s*date$', label, re.I):
                rank = 12
            found.append(dict(label=label[-65:], value=day.isoformat(), raw=raw,
                              ambiguous=ambiguous, rank=rank))

        previous = line.strip()

    def unique(items):
        if not items or any(x['ambiguous'] for x in items):
            return ''
        values = {x['value'] for x in items}
        return values.pop() if len(values) == 1 else ''

    best = max((x['rank'] for x in found), default=-1)
    issue = unique([x for x in found if x['rank'] == best and best >= 0])
    due = unique([x for x in found if re.search(r'\bdue\b', x['label'], re.I)])
    return dict(date=issue, due=due, dates=found)


def workbook(path):
    """Bound the interactive grid. Never evaluate a formula or run a macro."""
    result = {}
    remaining = 150000
    with Path(path).open('rb') as stream:
        book = load_workbook(stream, read_only=True, data_only=True, keep_links=False)
        try:
            for sheet in book.worksheets:
                if not sheet.max_column or not sheet.max_row:
                    sheet.calculate_dimension(force=True)
                remaining -= sheet.max_column * sheet.max_row
                if remaining < 0 or sheet.max_column > 256:
                    raise ValueError('Workbook exceeds the grid limit of 150,000 cells or 256 columns.')
                rows = []
                for row in sheet.iter_rows():
                    values = []
                    for cell in row:
                        v = cell.value
                        if isinstance(v, (date, datetime)):
                            v = v.isoformat()[:10]
                        elif isinstance(v, (int, float)) and float(v).is_integer() and re.fullmatch('0+', cell.number_format or ''):
                            v = str(int(v)).zfill(len(cell.number_format))
                        values.append('' if v is None else str(v).strip())
                    rows.append(values)
                if rows:
                    result[sheet.title] = rows
        finally:
            book.close()
    return result


def document_type(text):
    kinds = {'Purchase order': r'purchase order|p\.?o\.?', 'Sales order': r'sales order|s\.?o\.?',
             'RFQ': 'request for quotation|rfq', 'Quotation': 'quotation|quote', 'Invoice': 'invoice'}
    kind = next((k for k, rx in kinds.items() if re.search(
        r'(?im)^\s*(?:' + rx + r')\s*(?:\||$)', text)), None)
    if not kind:
        kind = next((k for k, rx in kinds.items() if re.search(
            r'(?im)^\s*(?:' + rx + r')\s*(?:number|no\.?|date\b|#|:)', text)), 'Other')
    return kind


def fields(row, classifier=None):
    text = row['body'] or ''
    name = Path(row['relative'])
    tags = row['tags'].split('|') if row['tags'] else []

    def read(label):
        match = re.search(r'(?im)^\s*(?:' + label + r')\s*[:|#]\s*([^\n|]+)', text)
        return match[1].strip() if match else ''

    indexed_name = row['indexed_name'] if 'indexed_name' in row.keys() else name.name
    kind = classifier.kind(text, indexed_name) if classifier else document_type(text)
    item = dict(id=row['id'], digest=row['digest'], file=name.name, type=kind,
                path=str(Path(row['root']) / name), text=text, state=row['state'],
                currentFolder=(Path(row['root']) / name).parent.name,
                created=(row['created'] or '')[:10], tags=tags, tag=next(iter(tags), ''),
                keyword=read('keyword') or (row['keyword'] or ''), client=read('client|customer|sold to|bill to'),
                supplier=read('supplier|vendor'), material=read('material|description'),
                site=read('site'), reference=read('reference'), **dates(text))
    if name.suffix.lower() in ('.xlsx', '.xlsm'):
        try:
            item['book'] = workbook(row['path'])
        except Exception as exc:
            item['bookError'] = str(exc)
    return item


def destination(root, relative, filename, original):
    parts = relative.split('/') if relative else []
    for part in [*parts, filename]:
        if (not part.strip() or part.endswith(('.', ' ')) or len(part) > 255
                or re.search(r'[\x00-\x1f<>:"/\\|?*]', part)
                or PureWindowsPath(part).is_reserved()):
            raise ValueError('Invalid destination component')
    if not Path(original).suffix or Path(filename).suffix.lower() != Path(original).suffix.lower():
        raise ValueError('Preserve the original file extension')
    folder = root.joinpath(*parts)
    if not folder.resolve().is_relative_to(root.resolve()):
        raise ValueError('Destination outside output folder')
    return folder
