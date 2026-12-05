"""Clients' packages, confirmed sends, low-balance and weekly emails, interviews and referral codes."""

from __future__ import annotations

import secrets
import sqlite3
from pathlib import Path

from seller import aihawk_bridge, emailer, sequences
from seller import db as store
from seller.config import LOW_BALANCE_SHARE, PACKAGES, REFERRAL_CREDIT_SENDS, Settings


def referral_code(conn: sqlite3.Connection, person: sqlite3.Row) -> str:
    if person["referral_code"]:
        return person["referral_code"]
    stem = "".join(ch for ch in (person["name"] or person["email"]).split("@")[0].split(" ")[0].upper() if ch.isalnum())[:8] or "FRIEND"
    code = f"{stem}{secrets.randbelow(900) + 100}"
    conn.execute("UPDATE people SET referral_code = ? WHERE id = ?", (code, person["id"]))
    conn.commit()
    return code


def record_purchase(settings: Settings, conn: sqlite3.Connection, email: str, name: str, amount_cents: int, session_id: str) -> sqlite3.Row | None:
    """A paid Stripe checkout: the package, the client, the referral credit, and the onboarding sequence. Idempotent per session."""
    if amount_cents not in PACKAGES:
        store.log(conn, "unknown_amount", None, f"{session_id}:{amount_cents}")
        conn.commit()
        return None
    if conn.execute("SELECT 1 FROM packages WHERE stripe_session = ?", (session_id,)).fetchone():
        return store.person(conn, email)
    package, sends, _ = PACKAGES[amount_cents]
    person = store.upsert_person(conn, email, name=name, kind="client", source="stripe")
    first_purchase = conn.execute("SELECT 1 FROM packages WHERE person_id = ?", (person["id"],)).fetchone() is None
    conn.execute(
        "INSERT INTO packages (person_id, name, sends, price_cents, stripe_session, bought_at) VALUES (?, ?, ?, ?, ?, ?)",
        (person["id"], package, sends, amount_cents, session_id, store.now()),
    )
    store.log(conn, "purchase", person["id"], package)
    referral_code(conn, person)
    if first_purchase and person["referred_by"]:
        referrer = conn.execute("SELECT * FROM people WHERE referral_code = ?", (person["referred_by"],)).fetchone()
        if referrer and referrer["id"] != person["id"]:
            for who in (referrer["id"], person["id"]):
                conn.execute("INSERT INTO credits (person_id, sends, reason, at) VALUES (?, ?, ?, ?)",
                             (who, REFERRAL_CREDIT_SENDS, f"referral {person['referred_by']}", store.now()))
    conn.commit()
    sequences.enroll(conn, person["id"], "client_onboarding")
    return store.person_by_id(conn, person["id"])


def sync(settings: Settings, conn: sqlite3.Connection, person: sqlite3.Row) -> tuple[int, int]:
    """Copy confirmed sends from the client's applier folder. Returns (new sends, remaining)."""
    if not person["aihawk_home"]:
        raise ValueError(f"{person['email']} has no applier folder: seller client home {person['email']} <path>")
    bought_before, used_before = store.balance(conn, person["id"])
    new = 0
    for row in aihawk_bridge.confirmed_sends(Path(person["aihawk_home"])):
        cursor = conn.execute(
            "INSERT OR IGNORE INTO sends (person_id, sent_at, company, role, posting, screenshot) VALUES (?, ?, ?, ?, ?, ?)",
            (person["id"], row.when, row.company, row.role, row.posting, row.screenshot),
        )
        new += cursor.rowcount
    conn.commit()
    bought, used = store.balance(conn, person["id"])
    remaining = bought - used
    if bought and used_before < bought * (1 - LOW_BALANCE_SHARE) <= used and remaining > 0:
        emailer.send(settings, conn, person, "low_balance", marketing=False, **sequences.context(conn, person))
    if bought and used_before < bought <= used:
        store.log(conn, "balance_used_up", person["id"])
        sequences.enroll(conn, person["id"], "winback")
    if remaining < 0:
        store.log(conn, "over_sent", person["id"], str(-remaining))  # the operator sent past the balance: not billed, but noticed
    conn.commit()
    return new, remaining


def weekly_report(settings: Settings, conn: sqlite3.Connection, person: sqlite3.Row) -> None:
    since = conn.execute("SELECT MAX(sent_at) FROM emails WHERE person_id = ? AND template = 'weekly_report'", (person["id"],)).fetchone()[0] or ""
    rows = conn.execute("SELECT * FROM sends WHERE person_id = ? AND sent_at > ? ORDER BY sent_at", (person["id"], since)).fetchall()
    emailer.send(settings, conn, person, "weekly_report", marketing=False, sends=rows, **sequences.context(conn, person))


def interview(settings: Settings, conn: sqlite3.Connection, person: sqlite3.Row, company: str) -> None:
    first = conn.execute("SELECT 1 FROM interviews WHERE person_id = ?", (person["id"],)).fetchone() is None
    conn.execute("INSERT INTO interviews (person_id, company, at) VALUES (?, ?, ?)", (person["id"], company, store.now()))
    store.log(conn, "interview", person["id"], company)
    conn.commit()
    if first:
        sequences.enroll(conn, person["id"], "referral_ask")
