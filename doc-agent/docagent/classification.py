"""Workspace document types. Evaluate saved text without changing extracted evidence."""
import json
import re

import regex
from fastapi import HTTPException

from .batch import document_type


DEFAULTS = {'Purchase order': 'PO', 'Sales order': 'SO', 'RFQ': 'RFQ',
            'Quotation': 'QUO', 'Invoice': 'INV', 'Other': 'OTHER'}


def load(db):
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='classification_settings'").fetchone():
        row = db.execute('SELECT data FROM classification_settings WHERE id=1').fetchone()
        if row:
            return Classifier(json.loads(row[0]))
    return Classifier({})


class Classifier:
    def __init__(self, data):
        rules = data.get('rules', [])
        fallback = data.get('fallback', True)
        if not isinstance(rules, list) or len(rules) > 100 or not isinstance(fallback, bool):
            raise HTTPException(400, 'Use at most 100 classification rules.')
        self.config = dict(fallback=fallback, rules=[])
        self.codes = dict(DEFAULTS)
        self.compiled = []
        used = set()
        for i, rule in enumerate(rules, 1):
            def invalid(message):
                raise HTTPException(400, f'Rule {i} · {message}')
            if not isinstance(rule, dict):
                invalid('Invalid rule.')
            name, code = rule.get('name'), rule.get('code')
            if not isinstance(name, str) or not re.fullmatch(r'[\w][\w .()&-]{0,79}', name.strip()):
                invalid('Enter a type name of up to 80 characters without path separators.')
            name = name.strip()
            if name.casefold() in used or name.casefold() in ('any document', '__proto__', 'constructor', 'prototype'):
                invalid('Use a unique document type name.')
            used.add(name.casefold())
            name = next((k for k in DEFAULTS if k.casefold() == name.casefold()), name)
            if not isinstance(code, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,24}', code.strip()):
                invalid('Enter a code using letters, numbers, underscores or hyphens.')
            code = code.strip().upper()
            if any(k != name and v == code for k, v in self.codes.items()):
                invalid('This code is already used by another type.')
            enabled, join = rule.get('enabled', True), rule.get('join', 'AND')
            if not isinstance(enabled, bool) or join not in ('AND', 'OR'):
                invalid('Choose AND or OR.')
            conditions = rule.get('conditions')
            if not isinstance(conditions, list) or not 1 <= len(conditions) <= 20:
                invalid('Add 1 to 20 conditions.')
            normalized, checks = [], []
            for condition in conditions:
                if not isinstance(condition, dict):
                    invalid('Invalid condition.')
                source = condition.get('source')
                op = condition.get('op')
                value = condition.get('value')
                if source not in ('text', 'filename') or op not in ('contains','excludes','regex'):
                    invalid('Choose a field and comparison.')
                if not isinstance(value, str) or not value.strip() or len(value) > 300:
                    invalid('Enter a pattern of up to 300 characters.')
                value = value.strip()
                try:
                    pattern = regex.compile(value if op == 'regex' else regex.escape(value),
                                            regex.I | regex.M)
                except (regex.error, OverflowError, ValueError):
                    invalid('Invalid regular expression.')
                normalized.append(dict(source=source, op=op, value=value))
                checks.append((source, op, pattern))
            self.config['rules'].append(dict(name=name, code=code, enabled=enabled,
                                              join=join, conditions=normalized))
            self.codes[name] = code
            if enabled:
                self.compiled.append((name, all if join == 'AND' else any, checks))

    def classify(self, text, filename=''):
        values = {'text': text or '', 'filename': filename or ''}
        for name, combine, checks in self.compiled:
            try:
                if combine((pattern.search(values[source], timeout=0.05) is not None) != (op == 'excludes')
                           for source, op, pattern in checks):
                    return name, 'Custom rule'
            except TimeoutError:
                raise HTTPException(400, f'Classification timed out for {name}. Simplify its pattern.') from None
        if self.config['fallback']:
            return document_type(values['text']), 'Built-in detection'
        return 'Other', 'No matching rule'

    def kind(self, text, filename):
        return self.classify(text, filename)[0]
