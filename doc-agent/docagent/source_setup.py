"""One-time folder selection for an unconfigured local workspace."""
import json
import os
from pathlib import Path
import subprocess
import threading
import uuid

from . import config
from .sources import SourcePolicy, Sources

_picker = threading.Lock()


def roots(store):
    # Nonempty administrator policy takes priority, including on installed PCs.
    configured = json.loads(os.environ.get('DOCAGENT_SOURCE_ROOTS') or '[]')
    if configured != []:
        SourcePolicy(configured)
        return configured
    with store.db() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='workspace_roots'").fetchone():
            return []
        return [row[0] for row in db.execute('SELECT path FROM workspace_roots ORDER BY rowid')]


def needs_setup(store):
    try:
        return not roots(store)
    except (ValueError, TypeError):
        # Invalid administrator settings must never grant a new folder choice.
        return False


def configure(store, paths, register=True):
    if not needs_setup(store):
        raise ValueError('Source folders are already configured. Refresh this page.')
    policy = SourcePolicy([p.strip() for p in paths])
    checked = []
    private = [folder.resolve() for folder in (config.WORK_DIR, config.OUT_DIR, config.REVIEW_DIR)]
    for index, folder in enumerate(policy.roots, 1):
        try:
            path, target = policy.validate(str(folder))
        except (ValueError, RuntimeError) as exc:
            raise ValueError(f'Folder {index} · {exc}') from None
        actual = Path(target)
        if any(policy.within(actual, root) for root in private):
            raise ValueError(f'Folder {index} is managed by Project RICH. Choose a source folder.')
        if any(Path(old) == actual for _, old in checked):
            raise ValueError(f'Folder {index} is already in this list.')
        checked.append((path, target))

    sources = Sources(store, policy)
    now = sources.now()
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS workspace_roots(path TEXT PRIMARY KEY)')
        if db.execute('SELECT 1 FROM workspace_roots').fetchone():
            raise ValueError('Setup was completed in another window. Refresh this page.')
        existing = {Path(r[0]) for r in db.execute('SELECT resolved_path FROM project_sources')}
        for path, target in checked:
            db.execute('INSERT INTO workspace_roots VALUES (?)', (path,))
            if register and Path(target) not in existing:
                name = (Path(path).name or path)[:120]
                kind = 'network' if path.startswith('\\\\') else 'local'
                db.execute('''INSERT INTO project_sources
                    (id,name,source_type,path,resolved_path,created_at,updated_at)
                    VALUES (?,?,?,?,?,?,?)''', (uuid.uuid4().hex, name, kind, path, target, now, now))


def pick_folder():
    """Use the Windows desktop picker even on the embedded Python distribution."""
    if os.name != 'nt':
        raise ValueError('Paste the absolute folder path below.')
    if not _picker.acquire(blocking=False):
        raise ValueError('A folder picker is already open.')
    try:
        script = """
Add-Type -AssemblyName System.Windows.Forms
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$picker = New-Object System.Windows.Forms.FolderBrowserDialog
$picker.Description = 'Choose a source folder for Project RICH'
$picker.ShowNewFolderButton = $false
if ($picker.ShowDialog() -eq 'OK') { [Console]::WriteLine($picker.SelectedPath) }
$picker.Dispose()
"""
        shell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
        result = subprocess.run([str(shell), '-NoProfile', '-STA', '-Command', script],
                                capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
                                timeout=300, check=True)
        if result.stderr:
            raise ValueError('Folder picker unavailable. Paste the folder path instead.')
        return result.stdout.decode('utf-8-sig').strip()
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise ValueError('Folder picker unavailable. Paste the folder path instead.') from None
    finally:
        _picker.release()
