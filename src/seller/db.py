"""One SQLite file holds the seller's people and what was sent to them. Nothing here touches the applier's own store."""

from __future__ import annotations

import secrets
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS people (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'lead',          -- lead, client, partner
    source TEXT NOT NULL DEFAULT '',            -- where they came from: landing, referral, reddit, ads, campus...
    target_role TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    consent_marketing INTEGER NOT NULL DEFAULT 0,
    consent_at TEXT,
    unsubscribed_at TEXT,
    token TEXT NOT NULL UNIQUE,                 -- for unsubscribe and intake links
    referral_code TEXT UNIQUE,                  -- their own code, once they are a client
    referred_by TEXT,                           -- the code they came with
    cv_path TEXT,
    report_path TEXT,
    report_sent_at TEXT,
    intake_done_at TEXT,
    aihawk_home TEXT,                           -- the applier folder kept for this client
    note TEXT NOT NULL DEFAULT '',
    failures INTEGER NOT NULL DEFAULT 0,        -- automatic steps that failed for this person in a row
    contact_basis TEXT NOT NULL DEFAULT '',     -- why we may email someone who did not opt in: public_listing, business_contact
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS intake (
    person_id INTEGER PRIMARY KEY REFERENCES people(id),
    answers TEXT NOT NULL,                      -- JSON
    authorized_at TEXT NOT NULL,                -- when they ticked the authorization
    authorization_text TEXT NOT NULL,           -- the exact words they agreed to
    ip TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS packages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id INTEGER NOT NULL REFERENCES people(id),
    name TEXT NOT NULL,
    sends INTEGER NOT NULL,
    price_cents INTEGER NOT NULL,
    stripe_session TEXT UNIQUE,
    bought_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS credits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id INTEGER NOT NULL REFERENCES people(id),
    sends INTEGER NOT NULL,
    reason TEXT NOT NULL,
    at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sends (
    person_id INTEGER NOT NULL REFERENCES people(id),
    sent_at TEXT NOT NULL,
    company TEXT NOT NULL,
    role TEXT NOT NULL,
    posting TEXT NOT NULL,
    screenshot TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (person_id, posting)
);
CREATE TABLE IF NOT EXISTS interviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id INTEGER NOT NULL REFERENCES people(id),
    company TEXT NOT NULL,
    at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS enrollments (
    person_id INTEGER NOT NULL REFERENCES people(id),
    sequence TEXT NOT NULL,
    started_at TEXT NOT NULL,
    next_step INTEGER NOT NULL DEFAULT 0,
    done_at TEXT,
    PRIMARY KEY (person_id, sequence)
);
CREATE TABLE IF NOT EXISTS emails (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id INTEGER NOT NULL REFERENCES people(id),
    template TEXT NOT NULL,
    subject TEXT NOT NULL,
    provider_id TEXT NOT NULL DEFAULT '',
    channel TEXT NOT NULL DEFAULT 'resend',      -- resend, cold (the separate SMTP mailbox), outbox (dry run)
    sent_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS shortlists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id INTEGER NOT NULL REFERENCES people(id),
    token TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    approved_at TEXT,
    approved_by TEXT,                           -- client, or timeout when no answer came in time
    closed_at TEXT
);
CREATE TABLE IF NOT EXISTS shortlist_items (
    shortlist_id INTEGER NOT NULL REFERENCES shortlists(id),
    job_id TEXT NOT NULL,
    company TEXT NOT NULL,
    title TEXT NOT NULL,
    location TEXT NOT NULL,
    url TEXT NOT NULL,
    score REAL NOT NULL,
    approved INTEGER NOT NULL DEFAULT 1,
    tried_at TEXT,
    status TEXT,                                -- what the applier said: submitted, blocked...
    reason TEXT,
    PRIMARY KEY (shortlist_id, job_id)
);
CREATE TABLE IF NOT EXISTS questions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id INTEGER NOT NULL REFERENCES people(id),
    job_id TEXT NOT NULL,
    company TEXT NOT NULL,
    title TEXT NOT NULL,
    asked TEXT NOT NULL,
    answer TEXT,
    asked_at TEXT NOT NULL,
    emailed_at TEXT,
    answered_at TEXT,
    retried_at TEXT,
    UNIQUE (person_id, job_id)
);
CREATE TABLE IF NOT EXISTS feed_items (            -- every feed item looked at once, so nothing is judged twice
    id TEXT PRIMARY KEY,
    feed TEXT NOT NULL,
    outcome TEXT NOT NULL,                      -- prospect, skipped: <why>, mention
    at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mentions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT NOT NULL UNIQUE,
    source TEXT NOT NULL,
    title TEXT NOT NULL,
    text TEXT NOT NULL,
    author TEXT NOT NULL DEFAULT '',
    score INTEGER NOT NULL,
    draft TEXT,
    draft_status TEXT,                          -- drafted, skip (the model saw nothing useful to add), refused, error, template
    found_at TEXT NOT NULL,
    drafted_at TEXT,
    digested_at TEXT
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id INTEGER,
    kind TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    at TEXT NOT NULL
);
"""


PERSON_FIELDS = frozenset({
    "name", "kind", "source", "target_role", "location", "consent_marketing", "consent_at", "referred_by", "cv_path",
    "aihawk_home", "note", "failures", "contact_basis",
})


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(SCHEMA)
    columns = {row[1] for row in db.execute("PRAGMA table_info(people)")}
    if "failures" not in columns:  # a database made before the hands-off pipeline
        db.execute("ALTER TABLE people ADD COLUMN failures INTEGER NOT NULL DEFAULT 0")
    if "contact_basis" not in columns:  # made before outreach automation
        db.execute("ALTER TABLE people ADD COLUMN contact_basis TEXT NOT NULL DEFAULT ''")
    if "channel" not in {row[1] for row in db.execute("PRAGMA table_info(emails)")}:
        db.execute("ALTER TABLE emails ADD COLUMN channel TEXT NOT NULL DEFAULT 'resend'")
    return db


def log(db: sqlite3.Connection, kind: str, person_id: int | None = None, detail: str = "") -> None:
    db.execute("INSERT INTO events (person_id, kind, detail, at) VALUES (?, ?, ?, ?)", (person_id, kind, detail, now()))


def person(db: sqlite3.Connection, email: str) -> sqlite3.Row | None:
    return db.execute("SELECT * FROM people WHERE email = ?", (email.strip(),)).fetchone()


def person_by_id(db: sqlite3.Connection, person_id: int) -> sqlite3.Row:
    row = db.execute("SELECT * FROM people WHERE id = ?", (person_id,)).fetchone()
    if row is None:
        raise KeyError(person_id)
    return row


def person_by_token(db: sqlite3.Connection, token: str) -> sqlite3.Row | None:
    return db.execute("SELECT * FROM people WHERE token = ?", (token,)).fetchone()


def upsert_person(db: sqlite3.Connection, email: str, **fields: object) -> sqlite3.Row:
    """The person with this email, made if new; given fields overwrite blank ones only, so a later form never erases what was known."""
    email = email.strip()
    if not email or "@" not in email:
        raise ValueError("an email address is needed")
    found = person(db, email)
    if found is None:
        db.execute(
            "INSERT INTO people (email, token, created_at) VALUES (?, ?, ?)", (email, secrets.token_urlsafe(24), now())
        )
        found = person(db, email)
        log(db, "person_created", found["id"], str(fields.get("source", "")))
    assert found is not None
    for key, value in fields.items():
        if key not in PERSON_FIELDS:
            raise ValueError(f"unknown field: {key}")
        if value in (None, ""):
            continue
        if key in ("kind", "consent_marketing", "consent_at") or not found[key]:
            db.execute(f"UPDATE people SET {key} = ? WHERE id = ?", (value, found["id"]))
    db.commit()
    return person(db, email)  # type: ignore[return-value]


def balance(db: sqlite3.Connection, person_id: int) -> tuple[int, int]:
    """Sends bought or credited, and sends used."""
    bought = db.execute("SELECT COALESCE(SUM(sends), 0) FROM packages WHERE person_id = ?", (person_id,)).fetchone()[0]
    credited = db.execute("SELECT COALESCE(SUM(sends), 0) FROM credits WHERE person_id = ?", (person_id,)).fetchone()[0]
    used = db.execute("SELECT COUNT(*) FROM sends WHERE person_id = ?", (person_id,)).fetchone()[0]
    return bought + credited, used
