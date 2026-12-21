"""Persistent source occurrences, independent of content deduplication."""
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
import regex

INDEXED = 'Indexed'
READY = 'Read Success (Rename Pending)'
FAILED = 'Read Failed'
RENAMED = 'Rename Success'
REJECTED = 'Rename Failed'
STATES = [INDEXED, READY, FAILED, RENAMED, REJECTED]


def initialize(db):
    from . import batch_rules
    batch_rules.initialize(db)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS inventory (
          id TEXT PRIMARY KEY, source TEXT, root TEXT, relative TEXT, digest TEXT,
          document_id TEXT, created TEXT, author TEXT, state TEXT, error TEXT,
          output TEXT, scan TEXT, UNIQUE(source,root,relative));
        CREATE INDEX IF NOT EXISTS inventory_document ON inventory(document_id);
        CREATE TABLE IF NOT EXISTS checksum_codes (digest TEXT PRIMARY KEY, code TEXT UNIQUE);
        CREATE TABLE IF NOT EXISTS tag_rules (kind TEXT, pattern TEXT, tag TEXT);
        CREATE TABLE IF NOT EXISTS rename_preferences (
          id INTEGER PRIMARY KEY, batch_size INTEGER NOT NULL);
        INSERT OR IGNORE INTO rename_preferences VALUES (1, 50);
        CREATE TABLE IF NOT EXISTS rename_queue (
          inventory_id TEXT PRIMARY KEY, digest TEXT NOT NULL, draft_id TEXT NOT NULL,
          name TEXT NOT NULL, created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS rename_names (batch_id TEXT PRIMARY KEY, name TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS rename_history (
          batch_id TEXT, created TEXT, original TEXT, output TEXT, error TEXT);
        CREATE TABLE IF NOT EXISTS batch_tags (
          document_id TEXT, tag TEXT, PRIMARY KEY(document_id,tag));
        CREATE TABLE IF NOT EXISTS file_tags (document_id TEXT, tag TEXT, evidence TEXT,
          PRIMARY KEY(document_id,tag));
    """)

    # Preserve results from versions that tracked only the output and error.
    db.execute('BEGIN IMMEDIATE')
    migrate_size = 'size' not in {row[1] for row in db.execute('PRAGMA table_info(inventory)')}
    if migrate_size:
        db.execute('ALTER TABLE inventory ADD COLUMN size INTEGER')
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='source_scan_files'").fetchone():
            db.execute("""UPDATE inventory SET size=(
                SELECT f.size FROM source_scan_files f
                WHERE f.scan_id=inventory.scan AND f.path=inventory.relative)""")
    columns = {row[1] for row in db.execute('PRAGMA table_info(rename_history)')}
    for column in ('status', 'inventory_id', 'digest', 'draft_id'):
        if column not in columns:
            db.execute(f'ALTER TABLE rename_history ADD COLUMN {column} TEXT')
    if 'status' not in columns:
        db.execute("""UPDATE rename_history SET status=CASE
                      WHEN output IS NOT NULL AND error IS NULL THEN 'Succeeded' ELSE 'Failed' END""")
    db.execute('CREATE INDEX IF NOT EXISTS history_draft ON rename_history(draft_id, inventory_id, digest)')

    if db.execute("SELECT 1 FROM sqlite_master WHERE name='source_file_state'").fetchone():
        for row in db.execute('''SELECT s.* FROM source_file_state s JOIN documents d ON s.document_id=d.id
            WHERE d.status='Completed' AND NOT EXISTS (SELECT 1 FROM inventory i WHERE i.source=s.source_id
            AND i.root=s.root AND i.relative=s.path)'''):
            job = dict(id=row['last_scan_id'], source_id=row['source_id'], root=row['root'])
            index_file(db, job, row['path'], digest=row['fingerprint'], document=row['document_id'])
            db.execute('UPDATE inventory SET state=?, size=? WHERE source=? AND root=? AND relative=?',
                       (READY, row['size'], row['source_id'], row['root'], row['path']))
        if migrate_size:
            # Older incremental scans omitted sizes for unchanged files.
            db.execute("""UPDATE inventory SET size=(
                SELECT s.size FROM source_file_state s WHERE s.source_id=inventory.source
                AND s.root=inventory.root AND s.path=inventory.relative AND s.fingerprint=inventory.digest)
                WHERE size IS NULL AND digest IS NOT NULL""")


def index_file(db, job, relative, info=None, digest=None, document=None, error=None):
    created = getattr(info, 'st_birthtime', None)
    if created is None and os.name == 'nt' and info:
        created = info.st_ctime
    if created:
        created = datetime.fromtimestamp(created, timezone.utc).isoformat(timespec='seconds')
    if digest:
        for length in range(12, 65):
            db.execute('INSERT OR IGNORE INTO checksum_codes VALUES (?,?)', (digest, digest[:length]))
            if db.execute('SELECT 1 FROM checksum_codes WHERE digest=?', (digest,)).fetchone():
                break
    db.execute("""
        INSERT INTO inventory(id,source,root,relative,created,digest,document_id,scan,state,error,size)
        VALUES(?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(source,root,relative) DO UPDATE SET
          created=excluded.created, scan=excluded.scan, document_id=excluded.document_id,
          digest=excluded.digest, size=excluded.size,
          error=CASE WHEN digest=excluded.digest AND state=? AND excluded.error IS NULL
                     THEN error ELSE excluded.error END,
          author=CASE WHEN digest=excluded.digest THEN author END,
          output=CASE WHEN digest=excluded.digest AND excluded.error IS NULL THEN output END,
          state=CASE WHEN digest=excluded.digest AND state IN (?,?) AND excluded.error IS NULL
                     THEN state ELSE excluded.state END
    """, (uuid.uuid4().hex, job['source_id'], job['root'], relative, created, digest, document,
          job['id'], FAILED if error else INDEXED, error, getattr(info, 'st_size', None),
          REJECTED, RENAMED, REJECTED))


def compile_rule(kind, pattern):
    if kind == 'keyword':
        pattern = r'(?<!\w)' + regex.escape(pattern) + r'(?!\w)'
    return regex.compile(pattern, regex.I)


def tag_document(db, identity, text):
    db.execute('DELETE FROM file_tags WHERE document_id=?', (identity,))
    for kind, pattern, tag in db.execute('SELECT * FROM tag_rules'):
        try:
            match = compile_rule(kind, pattern).search(text, timeout=0.1)
        except TimeoutError:
            raise ValueError(f'Tag rule timed out for {tag}') from None
        if match:
            db.execute('INSERT OR IGNORE INTO file_tags VALUES (?,?,?)',
                       (identity, tag, match.group()[:160]))


    db.execute("""INSERT OR IGNORE INTO file_tags
                  SELECT document_id,tag,'Batch rule' FROM batch_tags WHERE document_id=?""", (identity,))


def finish(db, job, relative, document, author=None):
    tag_document(db, document['id'], document['search_text'] or '')
    db.execute("""UPDATE inventory SET state=CASE WHEN state IN (?,?) THEN state ELSE ? END,
                  author=coalesce(?,author,(SELECT author FROM inventory WHERE document_id=? AND author IS NOT NULL LIMIT 1))
                  WHERE scan=? AND relative=?""",
               (RENAMED, REJECTED, READY, author, document['id'], job['id'], relative))


def files(db):
    for row in db.execute("""
        SELECT i.*, c.code, (SELECT group_concat(tag || ' (' || evidence || ')', ', ') FROM file_tags t
        WHERE t.document_id=i.document_id) evidence, (SELECT group_concat(tag, ', ') FROM file_tags t
        WHERE t.document_id=i.document_id) tags FROM inventory i
        LEFT JOIN checksum_codes c ON c.digest=i.digest ORDER BY i.relative COLLATE NOCASE
    """):
        original = Path(row['root']) / row['relative']
        current = Path(row['output']) if row['output'] else original
        yield dict(row, previous_folder=str(original.parent), previous_name=original.name,
                   current_folder=str(current.parent), current_name=current.name)
