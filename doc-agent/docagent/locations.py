"""Folder context from the indexed path. Never walk the live filesystem for a rule."""
from pathlib import Path

LABELS = {'@folder':'Folder name', '@parent':'Parent folder name', 'Filename':'File name',
          '@same':'Other file in the same folder', '@sibling':'File in a sibling folder',
          'Raw text':'Document text'}
NEIGHBORS = {'@same','@sibling'}
PATH_FIELDS = {'@folder','@parent','Filename'}


def parts(root, relative):
    path=Path(root)/relative
    return path.name, path.parent.name, path.parent.parent.name, str(path.parent).casefold(), str(path.parent.parent).casefold()


def index(db, rows):
    db.executemany('INSERT OR REPLACE INTO flow_locations VALUES(?,?,?,?,?,?)',
                   ((file,*parts(root,relative)) for file,root,relative in rows))


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS flow_locations(file TEXT PRIMARY KEY, filename TEXT,
            folder TEXT, parent TEXT, directory TEXT, parent_path TEXT);
        CREATE INDEX IF NOT EXISTS flow_directory ON flow_locations(directory);
        CREATE INDEX IF NOT EXISTS flow_parent ON flow_locations(parent_path);
        CREATE TRIGGER IF NOT EXISTS flow_remove_location AFTER DELETE ON inventory
            BEGIN DELETE FROM flow_locations WHERE file=OLD.id; END;
    """)
    index(db, db.execute("""SELECT id,root,relative FROM inventory
        WHERE id NOT IN (SELECT file FROM flow_locations)"""))


def context(db,file):
    row=db.execute('SELECT filename,folder,parent FROM flow_locations WHERE file=?',(file,)).fetchone()
    return dict(zip(('Filename','@folder','@parent'),row)) if row else {}


def restriction(place,other='b'):
    if place=='same':
        return f'{other}.directory=a.directory'
    if place=='sibling':
        return f'{other}.parent_path=a.parent_path AND {other}.directory<>a.directory'
    return '1'


def neighbors(db,file,place):
    # Only previously read files. Exclude a duplicate registration of this same path.
    return db.execute(f"""SELECT b.file,b.folder,b.filename FROM flow_locations a
        JOIN flow_locations b ON {restriction(place)}
        JOIN flow_seen s ON s.file=b.file
        WHERE a.file=? AND b.file<>a.file AND
        (a.directory<>b.directory OR a.filename<>b.filename COLLATE NOCASE)""",(file,))


def refresh(db,rules,enqueue,cascade):
    """Recheck geographic neighbors in bulk after a new file is read."""
    for r in rules.values():
        if not r.enabled: continue
        keys={c.field for c in r.when+r.checks}
        for key,place in [('@same','same'),('@sibling','sibling')]:
            if key not in keys and not (r.kind=='link' and r.location==place):continue
            rows=db.execute(f"""SELECT DISTINCT b.file FROM flow_dirty d
                JOIN flow_locations a ON a.file=d.file JOIN flow_locations b ON {restriction(place)}
                JOIN flow_jobs j ON j.file=b.file AND j.name=? WHERE a.file<>b.file""",(r.name,))
            files={row[0] for row in rows}
            if files:
                enqueue(db,r.name,files)
                cascade(db,rules,r.name,files)
