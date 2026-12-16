import json
import sqlite3
import time

from .reading import Bookmark
from .text import Passage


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

    def _put(self, entry):
        p = entry.passage
        if not self.db.execute("SELECT 1 FROM readings WHERE id=?", (p.key,)).fetchone():
            self.db.execute("""
                INSERT INTO readings (id, source, body, styles, size) VALUES (?, ?, ?, ?, ?)
            """, (p.key, p.source, p.text, json.dumps(p.styles), len(p.text)))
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
        with self.db:
            self._put(entry)
            self.db.execute("UPDATE readings SET title=?, notes=?, added=CASE WHEN title IS NULL THEN ? ELSE added END WHERE id=?",
                            (title, notes.strip(), int(time.time()), entry.passage.key))

    def remove(self, key):
        with self.db:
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
                    self._put(entry)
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
