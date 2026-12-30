"""SQLite storage. One connection shared across threads, guarded by a lock."""

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS photos (
  id INTEGER PRIMARY KEY,
  sha256 TEXT NOT NULL UNIQUE,
  filename TEXT NOT NULL,
  ext TEXT NOT NULL,
  width INTEGER NOT NULL,
  height INTEGER NOT NULL,
  taken_at TEXT,
  status TEXT NOT NULL DEFAULT 'pending'   -- pending | done | failed
);
CREATE TABLE IF NOT EXISTS people (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL DEFAULT '',
  -- Confirmed people were named, corrected or shared by the user. Automatic
  -- grouping may add faces to them but never merges two of them together.
  confirmed INTEGER NOT NULL DEFAULT 0,
  share_token TEXT UNIQUE
);
CREATE TABLE IF NOT EXISTS faces (
  id INTEGER PRIMARY KEY,
  photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
  person_id INTEGER REFERENCES people(id) ON DELETE SET NULL,
  ignored INTEGER NOT NULL DEFAULT 0,
  -- Box as fractions of the upright photo.
  x REAL NOT NULL, y REAL NOT NULL, w REAL NOT NULL, h REAL NOT NULL,
  quality REAL NOT NULL,
  embedding BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS faces_photo ON faces(photo_id);
CREATE INDEX IF NOT EXISTS faces_person ON faces(person_id);
"""


class Database:
    def __init__(self, path: Path):
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.executescript(SCHEMA)
        self._lock = threading.RLock()

    @contextmanager
    def tx(self):
        """Run statements atomically; commits on success, rolls back on error."""
        with self._lock, self._conn:
            yield self._conn

    def all(self, sql, args=()):
        with self._lock:
            return self._conn.execute(sql, args).fetchall()

    def one(self, sql, args=()):
        with self._lock:
            return self._conn.execute(sql, args).fetchone()

    def setting(self, key, default):
        row = self.one("SELECT value FROM settings WHERE key = ?", (key,))
        return row["value"] if row else default

    def set_setting(self, key, value):
        with self.tx() as c:
            c.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, value))

    def close(self):
        with self._lock:
            self._conn.close()


def drop_empty_people(conn):
    conn.execute(
        "DELETE FROM people WHERE id NOT IN "
        "(SELECT person_id FROM faces WHERE person_id IS NOT NULL)"
    )
