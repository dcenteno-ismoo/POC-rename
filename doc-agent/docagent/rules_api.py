"""Edit and preview the document reference rules used by extraction."""
import hashlib
import json
import re
import tempfile
from pathlib import Path
from threading import Lock

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from . import config, lookup
from .categorize import find_category
from .document_auth import authorized
from .extract import find_date
from .filenames import render_filename, template_for, validate_template
from .references import find_references, rules_path
from .ui import render_page

router = APIRouter()
write_lock = Lock()


class Rule(BaseModel):
    id: str = Field(min_length=1, max_length=80, pattern=r'^[a-zA-Z0-9_.-]+$')
    category: str = Field(min_length=1, max_length=120)
    aliases: list[str] = Field(default_factory=list, max_length=100)
    headings: list[str] = Field(default_factory=list, max_length=100)
    labels: list[str] = Field(default_factory=list, max_length=100)
    prefixes: list[str] = Field(default_factory=list, max_length=100)
    filename_template: str = Field(default='', max_length=240)


class RuleSet(BaseModel):
    rules: list[Rule] = Field(min_length=1, max_length=100)


class SaveRules(RuleSet):
    revision: str


class PreviewRules(RuleSet):
    text: str = Field(min_length=1, max_length=20000)
    category: str = Field(default='', max_length=120)
    extension: str = Field(default='pdf', pattern=r'^[a-z0-9]{1,10}$')


def normalize(rule_set):
    ids, headings, names = set(), set(), set()
    configured = []
    for model in rule_set.rules:
        rule = model.model_dump()
        rule['category'] = rule['category'].strip()
        rule['filename_template'] = rule['filename_template'].strip()
        if rule['filename_template']:
            try:
                validate_template(rule['filename_template'], rule['category'])
            except ValueError as exc:
                raise HTTPException(422, f'{model.id}: {exc}') from exc
        for key in ('aliases', 'headings', 'labels', 'prefixes'):
            rule[key] = list(dict.fromkeys(value.strip() for value in rule[key] if value.strip()))
            if any(len(value) > 120 or '\n' in value or '\r' in value for value in rule[key]):
                raise HTTPException(422, f'Invalid {key} for {model.id}. Use one value per line.')
        rule['headings'] = list(dict.fromkeys(' '.join(value.strip(' :\t').upper().split()) for value in rule['headings']))
        if any(not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9./-]*', prefix) for prefix in rule['prefixes']):
            raise HTTPException(422, f'Invalid prefix for {model.id}. Use letters, digits, dots, slashes, or hyphens.')
        rule_names = {name.casefold() for name in [rule['category'], *rule['aliases']]}
        if not rule['category'] or '' in rule['headings'] or model.id.casefold() in ids or headings.intersection(rule['headings']) or names.intersection(rule_names):
            raise HTTPException(422, f'Rule {model.id} needs a category and unique ID, headings, category, and aliases.')
        ids.add(model.id.casefold())
        headings.update(rule['headings'])
        names.update(rule_names)
        configured.append(rule)
    return configured


@router.get('/rules', response_class=HTMLResponse)
def rules_page():
    return render_page('rules')


@router.get('/api/rules')
def get_rules(request: Request):
    authorized(request, required=False)
    raw = rules_path().read_bytes()
    return {'rules': json.loads(raw)['rules'], 'revision': hashlib.sha256(raw).hexdigest()}


@router.put('/api/rules')
def save_rules(payload: SaveRules, request: Request):
    authorized(request, required=False)
    configured = normalize(payload)
    path = rules_path()
    with write_lock:
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != payload.revision:
            raise HTTPException(409, 'The rules changed on disk. Reload the page before saving edits.')
        data = json.loads(raw)
        data['rules'] = configured
        updated = (json.dumps(data, indent=2, ensure_ascii=False) + '\n').encode('utf-8')
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
            staged = Path(temporary.name)
        try:
            staged.write_bytes(updated)
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)
    return {'rules': configured, 'revision': hashlib.sha256(updated).hexdigest()}


@router.post('/api/rules/preview')
def preview_rules(payload: PreviewRules, request: Request):
    authorized(request, required=False)
    configured = normalize(payload)
    lines = payload.text.splitlines()
    sources = [{'id': 'preview', 'text': payload.text}]
    match = find_category(lines, configured)
    category = payload.category or (match.name if match else 'Unknown')
    result = {'category': category, 'evidence': match.evidence if match and match.name == category else None,
              'references': find_references(sources, category, configured)}
    template = template_for(category, configured)
    if template:
        try:
            variables = validate_template(template, category)
            company = lookup.find_client(lines)[0] if {'company', 'code'}.intersection(variables) else None
            if 'code' in variables and company and not config.CODE_FORMAT.fullmatch(company.code):
                raise ValueError('The matched client code has the wrong format.')
            found_date = find_date(lines, {})
            result['filename'], result['filename_values'] = render_filename(
                template, category, sources, payload.extension, found_date.value if found_date else None,
                company, configured)
        except ValueError as exc:
            result['filename_error'] = str(exc)
    return result
