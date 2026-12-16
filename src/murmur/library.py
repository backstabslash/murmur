import json
import sqlite3
import time

from .reading import Bookmark
from .text import Passage

# what cloud sync carries for each saved reading besides its text, in groups that change together
GROUPS = (("title",), ("notes",), ("added",),
          ("position", "skim", "finished", "completed", "skimmed", "listened", "first_skipped"))
STATE = tuple(field for group in GROUPS for field in group)


class Library:
    def __init__(self, path):
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not path.exists():
            path.touch(mode=0o600)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA secure_delete=ON")
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS readings (
                id TEXT PRIMARY KEY, source TEXT, body TEXT, styles TEXT,
                size INTEGER, position INTEGER, skim INTEGER, finished INTEGER, interrupted INTEGER,
                title TEXT, notes TEXT, recent INTEGER
            )
        """)
        with self.db:
            # sqlite3 doesn't start a transaction for ALTER TABLE.
            self.db.execute("BEGIN")
            columns = {row["name"] for row in self.db.execute("PRAGMA table_info(readings)")}
            if "added" not in columns:
                self.db.execute("ALTER TABLE readings ADD COLUMN added INTEGER")
            if "completed" not in columns:
                self.db.execute("ALTER TABLE readings ADD COLUMN completed INTEGER")
            if "skimmed" not in columns:
                self.db.execute("ALTER TABLE readings ADD COLUMN skimmed INTEGER DEFAULT 0")
                self.db.execute("UPDATE readings SET skimmed=1 WHERE completed IS NOT NULL AND skim")
            self.db.execute("UPDATE readings SET completed=0, skimmed=skim WHERE finished AND completed IS NULL")
            if "listened" not in columns:
                self.db.execute("ALTER TABLE readings ADD COLUMN listened REAL DEFAULT 0")
            if "estimated_seconds" not in columns:
                self.db.execute("ALTER TABLE readings ADD COLUMN estimated_seconds INTEGER DEFAULT 0")
            if "first_skipped" not in columns:
                self.db.execute("ALTER TABLE readings ADD COLUMN first_skipped INTEGER")
            if "is_pdf" not in columns:
                self.db.execute("ALTER TABLE readings ADD COLUMN is_pdf INTEGER")
            if "updated" not in columns:
                self.db.execute("ALTER TABLE readings ADD COLUMN updated REAL")
            # Cloud sync keeps the newer side of each saved reading. A write that sets updated itself is a sync.
            # An edit always lands after the stamp it replaces, even one pulled from a computer whose clock runs ahead.
            self.db.execute("DROP TRIGGER IF EXISTS touched")
            self.db.execute("""
                CREATE TRIGGER touched AFTER UPDATE ON readings
                WHEN NEW.title IS NOT NULL AND NEW.updated IS OLD.updated AND (
                    NEW.title IS NOT OLD.title OR NEW.notes IS NOT OLD.notes OR NEW.position IS NOT OLD.position
                    OR NEW.skim IS NOT OLD.skim OR NEW.finished IS NOT OLD.finished
                    OR NEW.completed IS NOT OLD.completed OR NEW.skimmed IS NOT OLD.skimmed
                    OR NEW.listened IS NOT OLD.listened OR NEW.first_skipped IS NOT OLD.first_skipped)
                BEGIN
                    UPDATE readings SET updated = MAX((julianday('now') - 2440587.5) * 86400,
                                                      COALESCE(OLD.updated, OLD.added, 0) + 0.001) WHERE id = NEW.id;
                END
            """)
            self.db.execute("CREATE TABLE IF NOT EXISTS removed (id TEXT PRIMARY KEY, updated REAL)")
            self.db.execute("CREATE TABLE IF NOT EXISTS synced (id TEXT PRIMARY KEY, etag TEXT, updated REAL, base TEXT)")
            if "base" not in {row["name"] for row in self.db.execute("PRAGMA table_info(synced)")}:
                self.db.execute("ALTER TABLE synced ADD COLUMN base TEXT")

    def _put(self, entry, keep_saved=False):
        p = entry.passage
        row = self.db.execute("SELECT title FROM readings WHERE id=?", (p.key,)).fetchone()
        if not row:
            self.db.execute("""
                INSERT INTO readings (id, source, body, styles, size) VALUES (?, ?, ?, ?, ?)
            """, (p.key, p.source, p.text, json.dumps(p.styles), len(p.text)))
        elif keep_saved and row["title"] is not None:
            # a saved reading's progress may have been synced from another computer since this entry was made
            return
        self._progress(entry)

    def _progress(self, entry):
        self.db.execute("""
            UPDATE readings SET position=?, skim=?, finished=?, interrupted=?, completed=?, skimmed=?, listened=?,
                first_skipped=?, is_pdf=COALESCE(?, is_pdf)
            WHERE id=?
        """, (entry.position, entry.skim, entry.finished, entry.interrupted, entry.completed,
              entry.skimmed, entry.listened, entry.first_skipped, entry.passage.is_pdf, entry.passage.key))

    def finish(self, key, when):
        with self.db:
            self.db.execute("""
                UPDATE readings SET position=0, finished=1, skimmed=0, first_skipped=NULL, completed=? WHERE id=?
            """, (when, key))

    def save(self, entry, title, notes):
        title = title.strip() or entry.passage.text[:120].splitlines()[0]
        key = entry.passage.key
        with self.db:
            saved = self.db.execute("SELECT 1 FROM readings WHERE id=? AND title IS NOT NULL", (key,)).fetchone()
            self._put(entry, keep_saved=True)
            self.db.execute("UPDATE readings SET title=?, notes=?, added=CASE WHEN title IS NULL THEN ? ELSE added END WHERE id=?",
                            (title, notes.strip(), int(time.time()), key))
            self.db.execute("DELETE FROM removed WHERE id=?", (key,))
            if not saved:
                # a removal synced from a computer whose clock runs ahead can carry a stamp later than now
                self.db.execute("""
                    UPDATE readings SET updated = (SELECT updated FROM synced WHERE id=:id) + 0.001
                    WHERE id=:id AND updated <= (SELECT updated FROM synced WHERE id=:id)
                """, {"id": key})

    def remove(self, key):
        with self.db:
            self.db.execute("""
                INSERT OR REPLACE INTO removed SELECT id, MAX(?, COALESCE(updated, added, 0) + 0.001)
                FROM readings WHERE id=? AND title IS NOT NULL
            """, (time.time(), key))
            self.db.execute("UPDATE readings SET title=NULL, notes=NULL, added=NULL WHERE id=?", (key,))
            self._clean()

    def _clean(self):
        self.db.execute("DELETE FROM readings WHERE title IS NULL AND recent IS NULL")

    def sync(self, recent, current):
        with self.db:
            previous = [row[0] for row in self.db.execute(
                "SELECT id FROM readings WHERE recent IS NOT NULL ORDER BY recent")]
            if previous != [entry.passage.key for entry in recent]:
                self.db.execute("UPDATE readings SET recent=NULL WHERE recent IS NOT NULL")
                for rank, entry in enumerate(recent):
                    self._put(entry, keep_saved=True)
                    self.db.execute("UPDATE readings SET recent=? WHERE id=?", (rank, entry.passage.key))
                self._clean()
            if current:
                self._progress(current)

    def saved(self):
        rows = self.db.execute("""
            SELECT id, source, title, notes, position, skim, finished, size, added, completed, skimmed, listened,
                   estimated_seconds, first_skipped
            FROM readings WHERE title IS NOT NULL ORDER BY added DESC, rowid DESC
        """)
        return [dict(row) for row in rows]

    def get(self, key):
        row = self.db.execute("SELECT * FROM readings WHERE id=?", (key,)).fetchone()
        if row is None:
            raise ValueError("This reading is no longer available.")
        passage = Passage(row["body"], tuple(map(tuple, json.loads(row["styles"]))), row["source"], row["is_pdf"])
        return Bookmark(passage, row["position"], bool(row["skim"]), bool(row["finished"]), bool(row["interrupted"]),
                        row["completed"], bool(row["skimmed"]), row["listened"], row["first_skipped"])

    def recent(self):
        rows = self.db.execute("SELECT id FROM readings WHERE recent IS NOT NULL ORDER BY recent")
        return [self.get(row["id"]) for row in rows]

    # cloud sync

    def seen(self):
        """Each synced reading's ETag and its state at that sync, which merges compare both sides with."""
        return {row["id"]: (row["etag"], json.loads(row["base"]) if row["base"] else None)
                for row in self.db.execute("SELECT id, etag, base FROM synced")}

    def state(self, key):
        row = self.db.execute(f"""
            SELECT COALESCE(updated, added, 0) AS updated, {", ".join(STATE)} FROM readings WHERE id=? AND title IS NOT NULL
        """, (key,)).fetchone()
        if row:
            return dict(row)
        row = self.db.execute("SELECT updated FROM removed WHERE id=?", (key,)).fetchone()
        return {"updated": row["updated"], "deleted": True} if row else None

    def has(self, key):
        return self.db.execute("SELECT 1 FROM readings WHERE id=?", (key,)).fetchone() is not None

    def outgoing(self):
        """Saved readings and removals that changed since they were last synced."""
        rows = self.db.execute(f"""
            SELECT r.id, COALESCE(r.updated, r.added, 0) AS updated, {", ".join("r." + c for c in STATE)}
            FROM readings r LEFT JOIN synced s USING (id)
            WHERE r.title IS NOT NULL AND (s.updated IS NULL OR COALESCE(r.updated, r.added, 0) > s.updated)
        """)
        changed = [dict(row) for row in rows]
        rows = self.db.execute("""
            SELECT d.id, d.updated FROM removed d LEFT JOIN synced s USING (id)
            WHERE s.updated IS NULL OR d.updated > s.updated
        """)
        return changed + [{"id": row["id"], "updated": row["updated"], "deleted": True} for row in rows]

    def body(self, key):
        row = self.db.execute("SELECT source, body, styles, is_pdf FROM readings WHERE id=?", (key,)).fetchone()
        if row is None:
            return None
        return {"source": row["source"], "text": row["body"], "styles": json.loads(row["styles"]), "is_pdf": row["is_pdf"]}

    def merge(self, key, state, passage=None):
        with self.db:
            if passage is not None:
                self.db.execute("""
                    INSERT OR IGNORE INTO readings (id, source, body, styles, size, is_pdf) VALUES (?, ?, ?, ?, ?, ?)
                """, (key, passage.source, passage.text, json.dumps(passage.styles), len(passage.text), passage.is_pdf))
            if state.get("deleted"):
                self.db.execute("INSERT OR REPLACE INTO removed VALUES (?, ?)", (key, state["updated"]))
                self.db.execute("UPDATE readings SET title=NULL, notes=NULL, added=NULL, updated=? WHERE id=?",
                                (state["updated"], key))
                self._clean()
            else:
                self.db.execute("DELETE FROM removed WHERE id=?", (key,))
                self.db.execute(f"UPDATE readings SET {', '.join(c + '=?' for c in STATE)}, updated=? WHERE id=?",
                                (*(state.get(c) for c in STATE), state["updated"], key))

    def mark(self, key, etag, state):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO synced (id, etag, updated, base) VALUES (?, ?, ?, ?)",
                            (key, etag, state["updated"], json.dumps(state)))

    def forget(self, keys):
        """Readings gone from the bucket upload again as if never synced."""
        with self.db:
            self.db.executemany("DELETE FROM synced WHERE id=?", ((key,) for key in keys))
