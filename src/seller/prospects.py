"""Prospects from Hacker News' monthly "Who wants to be hired?" thread: people who posted their own email to be contacted.

Only early-career posts with a US location and an email are kept (CAN-SPAM covers US cold email with an opt-out; EU and
Canadian law want consent first, so those posts are skipped). Each becomes a `prospect` and enters the two-email cold
sequence, sent through the separate cold mailbox under COLD_DAILY_CAP. Anyone already in the database, unsubscribed or not,
is left alone."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx

from seller import db as store
from seller import feeds, sequences
from seller.config import Settings

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
SPELLED_AT = re.compile(r"\s*(?:[\[\(\{<]\s*at\s*[\]\)\}>]|\s+at\s+)\s*", re.I)
SPELLED_DOT = re.compile(r"\s*(?:[\[\(\{<]\s*dot\s*[\]\)\}>]|\s+dot\s+)\s*", re.I)
SPELLED = re.compile(r"[\w.+-]+(?:\s*[\[\(\{<]\s*at\s*[\]\)\}>]\s*|\s+at\s+)[\w-]+(?:(?:\s*[\[\(\{<]\s*dot\s*[\]\)\}>]\s*|\s+dot\s+|\.)[\w-]+)+", re.I)
SKIP_DOMAINS = ("example.com", "example.org", "domain.com", "email.com")

EARLY = re.compile(
    r"\b(new[ -]?grad(uate)?s?|recent(ly)? grad\w*|graduat(e|ed|ing) (in|this|from|20\d\d)|class of 20\d\d|entry[ -]level|junior|"
    r"bootcamp|first (full[ -]time )?(job|role|position)|early[ -]career|internships?|0-2 years|1-2 years|career (change|switch)\w*)\b",
    re.I,
)
SENIOR = re.compile(r"\b(senior|staff|principal|director|vp|cto|head of|([5-9]|\d\d)\+? years)\b", re.I)
LOCATION = re.compile(r"^\s*location\s*:\s*(.+)$", re.I | re.M)
STATES = (
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD "
    "TN TX UT VT VA WA WV WI WY DC"
).split()
US = re.compile(
    r"\b(USA|U\.S\.A?\.?|US|United States|America|NYC|SF|Bay Area|Silicon Valley|" + "|".join(STATES) + r"|Alabama|Alaska|Arizona|"
    r"Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|"
    r"Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|"
    r"New Jersey|New Mexico|New York|North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|South Carolina|"
    r"South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|West Virginia|Wisconsin|Wyoming|Boston|Chicago|Seattle|"
    r"Austin|Denver|Atlanta|Los Angeles|San Francisco|San Diego|Philadelphia|Pittsburgh|Portland|Miami|Dallas|Houston)\b"
)
NOT_US = re.compile(r"\b(Canada|UK|United Kingdom|Europe|EU|Germany|France|India|Australia|Brazil|Mexico|Toronto|London|Berlin)\b", re.I)


@dataclass(frozen=True)
class Prospect:
    email: str
    name: str
    location: str
    url: str


def emails(text: str) -> list[str]:
    found = list(EMAIL.findall(text))
    for spelled in SPELLED.findall(text):
        found.extend(EMAIL.findall(SPELLED_DOT.sub(".", SPELLED_AT.sub("@", spelled))))
    out: list[str] = []
    for email in found:
        email = email.strip(".").lower()
        if email not in out and not email.endswith(SKIP_DOMAINS):
            out.append(email)
    return out


def judge(item: feeds.Item) -> Prospect | str:
    """The prospect in one post, or why it was skipped."""
    text = item.text
    addresses = emails(text)
    if not addresses:
        return "no email"
    if not EARLY.search(text):
        return "not early-career"
    if SENIOR.search(text) and not re.search(r"new[ -]?grad|entry[ -]level|junior", text, re.I):
        return "senior"
    match = LOCATION.search(text)
    location = match.group(1).strip()[:80] if match else ""
    if not location or not US.search(location) or (NOT_US.search(location) and not re.search(r"\bUS(A)?\b", location)):
        return "not a US location"
    return Prospect(addresses[0], item.author, location, item.url)


def collect(settings: Settings, conn: sqlite3.Connection, client: httpx.Client | None = None) -> list[str]:
    """Read the prospect feeds; add new prospects. Returns log lines."""
    done: list[str] = []
    for feed in settings.prospect_feeds:
        try:
            items = feeds.fetch(feed, client)
        except Exception as exc:  # a feed being down is no reason to stop the run
            done.append(f"feed failed: {feed}: {exc}")
            continue
        for item in items:
            key = item.id or item.url
            if not key or conn.execute("SELECT 1 FROM feed_items WHERE id = ?", (key,)).fetchone():
                continue
            verdict = judge(item)
            outcome = verdict if isinstance(verdict, str) else "prospect"
            if isinstance(verdict, Prospect):
                if store.person(conn, verdict.email) is not None:
                    outcome = "already known"
                else:
                    store.upsert_person(conn, verdict.email, name="", kind="prospect", source="hn", location=verdict.location,
                                        note=verdict.url, contact_basis="public_listing")
                    done.append(f"prospect: {verdict.email} ({verdict.location})")
            conn.execute("INSERT INTO feed_items (id, feed, outcome, at) VALUES (?, ?, ?, ?)", (key, "prospects", outcome, store.now()))
        conn.commit()
    return done


def enroll_waiting(settings: Settings, conn: sqlite3.Connection, now: datetime | None = None) -> list[str]:
    """Start cold sequences slowly: new prospects take up to half the daily cap a day and new partners a quarter, which
    leaves room under COLD_DAILY_CAP for the follow-ups."""
    day = (now or datetime.now(UTC)).date().isoformat()
    done: list[str] = []
    for kind, sequence, share in (("prospect", "cold_prospect", 2), ("partner", "partner_outreach", 4)):
        started = conn.execute("SELECT COUNT(*) FROM enrollments WHERE sequence = ? AND started_at >= ?", (sequence, day)).fetchone()[0]
        room = max(settings.cold_daily_cap // share - started, 0)
        rows = conn.execute(
            "SELECT p.id, p.email FROM people p WHERE p.kind = ? AND p.unsubscribed_at IS NULL AND NOT EXISTS "
            "(SELECT 1 FROM enrollments e WHERE e.person_id = p.id AND e.sequence = ?) ORDER BY p.created_at LIMIT ?",
            (kind, sequence, room),
        ).fetchall()
        for row in rows:
            sequences.enroll(conn, row["id"], sequence)
            done.append(f"{sequence} started: {row['email']}")
    return done
