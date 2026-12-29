"""SQLite storage. State and events commit together, so a restart cannot lose or repeat one."""
import json
import sqlite3
import time

from .detector import Event, State

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs(
  id INTEGER PRIMARY KEY, match_id TEXT, config TEXT, status TEXT, state TEXT,
  snapshot TEXT, polls INTEGER DEFAULT 0, error TEXT);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY, job_id INTEGER, key TEXT, kind TEXT, text TEXT,
  position TEXT, created REAL, sent REAL, UNIQUE(job_id, key));
"""


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def create_job(self, match_id, config):
        with self.db:
            return self.db.execute(
                "INSERT INTO jobs(match_id, config, status, state) VALUES(?,?,'running',?)",
                (match_id, json.dumps(config), json.dumps(State().to_dict()))).lastrowid

    def job(self, job_id):
        row = self.db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            return None
        job = dict(row)
        for name in ("config", "state", "snapshot"):
            job[name] = json.loads(job[name]) if job[name] else None
        return job

    def job_ids(self, status=None):
        rows = self.db.execute("SELECT id FROM jobs WHERE ? IS NULL OR status=? ORDER BY id",
                               (status, status))
        return [r["id"] for r in rows]

    def set_status(self, job_id, status, error=None):
        with self.db:
            self.db.execute("UPDATE jobs SET status=?, error=? WHERE id=?", (status, error, job_id))

    def save_poll(self, job_id, state: State, raw: dict, events: list[Event]):
        position = f"{raw['over']}.{raw['ball']}"
        with self.db:  # one transaction
            self.db.execute(
                "UPDATE jobs SET state=?, snapshot=?, polls=polls+1, error=NULL WHERE id=?",
                (json.dumps(state.to_dict()), json.dumps(raw), job_id))
            self.db.executemany(
                "INSERT OR IGNORE INTO events(job_id,key,kind,text,position,created) VALUES(?,?,?,?,?,?)",
                [(job_id, e.key, e.kind, e.text, position, time.time()) for e in events])

    def events(self, job_id, unsent=False):
        sql = "SELECT * FROM events WHERE job_id=?" + (" AND sent IS NULL" if unsent else "")
        return [dict(r) for r in self.db.execute(sql + " ORDER BY id", (job_id,))]

    def mark_sent(self, event_id):
        with self.db:
            self.db.execute("UPDATE events SET sent=? WHERE id=?", (time.time(), event_id))
