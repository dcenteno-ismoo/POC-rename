"""Render declarative filename templates and resolve exact invoice-to-PO links."""
import json
import re
from datetime import date

from .procurement import labeled_fields
from .references import find_references

LOCAL_FIELDS = {'company', 'code', 'type', 'date', 'reference', 'ext',
                'supplier', 'buyer', 'project_number', 'project_name', 'po_number'}
PO_FIELDS = {'reference': 'document_number', 'date': 'document_date',
             'project_number': 'project_number', 'project_name': 'project_name',
             'supplier': 'supplier', 'buyer': 'buyer'}
DATE_FORMATS = {'YYYYMMDD': '%Y%m%d', 'MMDDYYYY': '%m%d%Y', 'YYYY-MM-DD': '%Y-%m-%d'}
TOKEN = re.compile(r'\{([^{}]+)\}')
PO_NUMBER = re.compile(
    r'^[ \t]*(?:P\.?O\.?|Purchase Order)[ \t]*'
    r'(?:(?:No\.?|Number|Ref(?:erence)?\.?)(?:[ \t]*[:=#|][ \t]*|[ \t]+)|[:=#|][ \t]*)'
    r'([A-Z0-9][A-Z0-9./_-]*)[ \t]*$', re.I)


def template_for(category, configured):
    return next((rule.get('filename_template') for rule in configured
                 if category == rule['category'] or category in rule['aliases']), None)


def validate_template(template, category):
    literal = TOKEN.sub('', template)
    tokens = TOKEN.findall(template)
    if not tokens or re.search(r'[^A-Za-z0-9 ._()-]', literal):
        raise ValueError('Use filename text and variables inside braces, without folder separators.')
    if 'ext' in tokens and (tokens.count('ext') != 1 or not template.endswith('.{ext}')):
        raise ValueError('Use .{ext} at the end, or omit it to append the real extension automatically.')
    if tokens == ['ext']:
        raise ValueError('Add a variable for the filename before the extension.')
    for token in tokens:
        key, sep, fmt = token.partition(':')
        if key not in LOCAL_FIELDS and not (key.startswith('po.') and key[3:] in PO_FIELDS):
            raise ValueError(f'Unknown filename variable {{{token}}}.')
        if (key.startswith('po.') or key == 'po_number') and category != 'Invoice':
            raise ValueError('PO link variables are available for Invoice rules.')
        if sep and (key not in {'date', 'po.date'} or fmt not in DATE_FORMATS):
            raise ValueError(f'Unsupported format for {{{token}}}.')
    return tokens


def field_value(field):
    if field and not field.get('flags'):
        return field.get('normalized') or field.get('raw')
    return None


def matching_po(number):
    from .library_api import store

    matches = []
    with store.db() as db:
        for row in db.execute("SELECT id, filename, reviewed, machine FROM documents WHERE reviewed IS NOT NULL OR machine IS NOT NULL"):
            output = json.loads(row['reviewed'] or row['machine'])
            for segment in output.get('segments', []):
                if segment.get('category') not in {'Purchase Order', 'Purchase Order (PO)'}:
                    continue
                fields = segment.get('fields', {})
                reference = field_value(fields.get('document_number'))
                if isinstance(reference, str) and reference.strip().casefold() == number.casefold():
                    matches.append((row['filename'], fields))
                    if len(matches) > 1:
                        raise ValueError(f'More than one indexed purchase order matches {number}.')
    if not matches:
        raise ValueError(f'No indexed purchase order matches {number}.')
    return matches[0]


def render_filename(template, category, sources, ext, document_date, company, configured, related_po=matching_po):
    tokens = validate_template(template, category)
    fields = {}
    keys = [token.partition(':')[0] for token in tokens]
    if set(keys) & {'supplier', 'buyer', 'project_name', 'project_number', 'po_number'} or any(key.startswith('po.') for key in keys):
        labeled_fields(sources, fields, [])
    references = find_references(sources, category, configured) if 'reference' in keys else []
    values = {'type': category, 'ext': ext, 'date': document_date,
              'company': company.name if company else None, 'code': company.code if company else None,
              'reference': field_value(references[0]) if len(references) == 1 else None}
    for key in ('supplier', 'buyer', 'project_name', 'project_number'):
        values[key] = field_value(fields.get(key))
    if 'po_number' in keys or any(key.startswith('po.') for key in keys):
        numbers = {match[1].casefold(): match[1] for source in sources
                   for line in source['text'].splitlines() if (match := PO_NUMBER.fullmatch(line))}
        if len(numbers) != 1:
            raise ValueError('The invoice needs one unambiguous printed PO number.')
        values['po_number'] = next(iter(numbers.values()))
    linked = None
    if any(key.startswith('po.') for key in keys):
        linked, po_fields = related_po(values['po_number'])
        for key, field in PO_FIELDS.items():
            values['po.' + key] = field_value(po_fields.get(field))

    evidence = {}

    def replace(match):
        token = match[1]
        key, _, fmt = token.partition(':')
        value = values.get(key)
        if not value:
            raise ValueError(f'Missing or ambiguous value for {{{token}}}.')
        if key in {'date', 'po.date'}:
            try:
                parsed = value if isinstance(value, date) else date.fromisoformat(value)
            except (TypeError, ValueError) as exc:
                raise ValueError(f'Invalid date for {{{token}}}.') from exc
            value = parsed.strftime(DATE_FORMATS[fmt or 'YYYYMMDD'])
        rendered = re.sub(r'[^A-Za-z0-9._()-]+', '_', str(value)).strip('._')
        if not rendered:
            raise ValueError(f'No filename characters remain for {{{token}}}.')
        origin = linked if key.startswith('po.') else ('Client lookup sheet' if key in {'company', 'code'} else 'Current document')
        evidence[token] = {'value': value, 'source': origin}
        return rendered

    filename = TOKEN.sub(replace, template).strip()
    if 'ext' not in tokens:
        filename += '.' + ext
    if len(filename) > 200 or filename.startswith(('.', '_')) or re.match(r'^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]) *\.', filename, re.I):
        raise ValueError('The generated filename is too long, reserved, or starts with a dot or underscore.')
    return filename, evidence
