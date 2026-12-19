"""Upgrade the local workspace before workers start. Never rescan source files."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import uuid

from . import __version__

DATABASES = ('work/library/library.sqlite3', 'work/training.sqlite3')
SETTINGS = ('settings.json', 'reference-rules.json', 'lookup.xlsx', 'record.jsonl')
PROTECTED = {
    'documents', 'history', 'document_origins', 'document_search', 'project_sources',
    'source_file_state', 'workspace_roots', 'source_scan_jobs', 'source_scan_files',
    'inventory', 'checksum_codes', 'rename_history', 'rename_queue', 'rename_names',
    'classification_books', 'classified_files', 'batch_settings', 'classification_settings',
    'flow_rules', 'flow_versions', 'flow_jobs', 'flow_history', 'source_options', 'source_scan_runtime',
    'rule_versions', 'tag_rules', 'file_tags', 'examples', 'chats',
}


def _counts(db):
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    return {table: db.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0]
            for table in tables & PROTECTED}


def _write(path, data):
    tmp = path.with_suffix('.tmp')
    with tmp.open('w', encoding='utf8') as f:
        json.dump(data, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


@contextmanager
def _lock(path):
    with path.open('a+b') as f:
        f.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield  # Closing the handle releases the lock, including on process exit.


def _digest(path):
    result = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


def _check(db):
    if db.execute('PRAGMA quick_check').fetchone() != ('ok',):
        raise RuntimeError('Database integrity check failed.')


def _copy_db(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as src, \
            closing(sqlite3.connect(target, timeout=30)) as dst:
        # SQLite includes committed WAL pages and rolls back an incomplete copy.
        src.backup(dst)
        _check(dst)
        return _counts(dst)


def _snapshot(root, folder, version):
    folder.mkdir(parents=True)
    manifest = {'workspace': str(root), 'version': version, 'files': {}, 'counts': {}}
    for name in DATABASES + SETTINGS:
        source = root / name
        try:
            source.stat()
        except FileNotFoundError:
            continue
        target = folder / name
        if name in DATABASES:
            manifest['counts'][name] = _copy_db(source, target)
        else:
            shutil.copyfile(source, target)
        manifest['files'][name] = _digest(target)
    _write(folder / 'manifest.json', manifest)
    return manifest['counts']


def _rollback(root, folder):
    data = json.loads((folder / 'manifest.json').read_text('utf8'))
    if Path(data['workspace']) != root:
        raise RuntimeError('Upgrade backup belongs to another workspace.')
    # Verify every database before replacing any. Upgrades do not write settings.
    for name in DATABASES:
        if name in data['files'] and _digest(folder / name) != data['files'][name]:
            raise RuntimeError('Damaged upgrade backup: ' + name)
    for name in DATABASES:
        if name in data['files']:
            _copy_db(folder / name, root / name)
        elif (root / name).exists():
            # A migration may have created this database for the first time.
            for suffix in ('-wal', '-shm', '-journal', ''):
                path = root / (name + suffix)
                if path.exists():
                    path.rename(folder / ('incomplete-' + path.name + '-' + uuid.uuid4().hex))


def _version(value):
    return tuple(map(int, value.split('.')))


@contextmanager
def protect(root, version=__version__):
    root = Path(root).resolve()
    work = root / 'work'
    work.mkdir(exist_ok=True)
    state = work / 'workspace-version.json'
    with _lock(work / 'upgrade.lock'):
        previous = json.loads(state.read_text('utf8')) if state.exists() else {}
        if _version(previous.get('version', '0')) > _version(version):
            raise RuntimeError('This workspace needs a newer Project RICH version.')
        if 'pending' in previous:
            # A killed process never started workers. Finish recovery before retry.
            folder = work / 'upgrade-backups' / previous['pending']
            if folder.resolve().parent != (work / 'upgrade-backups').resolve():
                raise RuntimeError('Invalid recovery folder.')
            _rollback(root, folder)
            previous.pop('pending')
            _write(state, previous)
        for name in previous.get('databases', []):
            if not (root / name).is_file():
                raise RuntimeError(f'Missing workspace database {name}. Check the data folder before continuing.')
        if previous.get('version') == version:
            yield False
            return

        folder, counts = None, {}
        existing = []
        for name in DATABASES:
            try:
                (root / name).stat()
            except FileNotFoundError:
                continue
            existing.append(name)
        if existing:
            stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
            folder = work / 'upgrade-backups' / f'{stamp}-before-{version}-{uuid.uuid4().hex[:8]}'
            try:
                counts = _snapshot(root, folder, version)
                _write(state, {**previous, 'pending': folder.name})
            except Exception as exc:
                raise RuntimeError(f'Backup failed. Upgrade stopped before database changes. {exc}') from exc
        try:
            yield True
            for name in DATABASES:
                if name in existing or (root / name).is_file():
                    with closing(sqlite3.connect((root / name).as_uri() + '?mode=ro', uri=True)) as db:
                        _check(db)
                        after = _counts(db)
                        for table, before in counts.get(name, {}).items():
                            if after.get(table, -1) < before:
                                raise RuntimeError(f'Migration lost records in {table}.')
            _write(state, {'version': version, 'databases': [n for n in DATABASES if (root / n).is_file()]})
        except BaseException as exc:
            if not folder:
                raise
            try:
                _rollback(root, folder)
                _write(state, previous)
            except Exception as recovery:
                raise RuntimeError(f'Upgrade stopped. Recovery incomplete. Keep backup {folder}. {recovery}') from exc
            raise RuntimeError(f'Upgrade failed. Previous databases restored from {folder}. {exc}') from exc
