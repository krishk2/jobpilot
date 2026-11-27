"""SQLite storage for jobs, referral contacts and fetch runs."""
from __future__ import annotations

import json
import sqlite3
import threading
from typing import Any, Iterable

from .config import DB_PATH
from .util import now_iso

_lock = threading.RLock()
JSON_COLS = {"eligibility", "analysis", "tailored", "research", "ats"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    source TEXT, company TEXT, title TEXT, location TEXT,
    url TEXT, apply_url TEXT, description TEXT,
    posted_at TEXT, deadline TEXT, deadline_source TEXT,
    salary TEXT, employment_type TEXT, remote INTEGER DEFAULT 0,
    status TEXT DEFAULT 'new',
    eligibility TEXT, eligibility_status TEXT,
    ats TEXT, ats_score INTEGER,
    analysis TEXT, tailored TEXT, cover_letter TEXT, research TEXT,
    notes TEXT DEFAULT '', applied_at TEXT,
    first_seen TEXT, last_seen TEXT, is_new INTEGER DEFAULT 1, manual INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE TABLE IF NOT EXISTS contacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT, company TEXT, position TEXT, url TEXT, email TEXT,
    source TEXT, status TEXT DEFAULT 'to_contact', notes TEXT DEFAULT '',
    connected_on TEXT, job_id TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT, finished_at TEXT, source TEXT, found INTEGER, new INTEGER, error TEXT
);
"""


def conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c


_conn = conn()
with _lock:
    _conn.executescript(SCHEMA)
    _conn.commit()


def _row(r: sqlite3.Row | None) -> dict[str, Any] | None:
    if r is None:
        return None
    d = dict(r)
    for k in JSON_COLS & d.keys():
        if d[k]:
            try:
                d[k] = json.loads(d[k])
            except json.JSONDecodeError:
                d[k] = None
    return d


def _enc(v: Any) -> Any:
    return json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v


def query(sql: str, args: Iterable[Any] = ()) -> list[dict[str, Any]]:
    with _lock:
        return [_row(r) for r in _conn.execute(sql, tuple(args)).fetchall()]


def execute(sql: str, args: Iterable[Any] = ()) -> int:
    with _lock:
        cur = _conn.execute(sql, tuple(args))
        _conn.commit()
        return cur.lastrowid


def get_job(jid: str) -> dict[str, Any] | None:
    with _lock:
        return _row(_conn.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone())


def update_job(jid: str, **fields: Any) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k}=?" for k in fields)
    execute(f"UPDATE jobs SET {cols} WHERE id=?", [*(_enc(v) for v in fields.values()), jid])


def upsert_job(job: dict[str, Any]) -> bool:
    """Insert a job or refresh last_seen. Returns True when the job is new."""
    ts = now_iso()
    with _lock:
        existing = _conn.execute("SELECT id, description, deadline_source FROM jobs WHERE id=?", (job["id"],)).fetchone()
        if existing:
            upd = {"last_seen": ts}
            # Fill in data the previous fetch didn't have, never clobber manual edits.
            if job.get("description") and not existing["description"]:
                upd["description"] = job["description"]
            if job.get("deadline") and existing["deadline_source"] in (None, "", "estimated"):
                upd["deadline"], upd["deadline_source"] = job["deadline"], job.get("deadline_source", "source")
            update_job(job["id"], **upd)
            return False
        job = {**job, "first_seen": ts, "last_seen": ts}
        cols = ", ".join(job)
        _conn.execute(f"INSERT INTO jobs ({cols}) VALUES ({', '.join('?' * len(job))})", [_enc(v) for v in job.values()])
        _conn.commit()
        return True
