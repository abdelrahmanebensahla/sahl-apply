"""The operator's weekly health digest: what came in, what went out, what failed, and five sends to spot-check."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

from seller import db as store
from seller import emailer
from seller.config import PACKAGES, Settings
from seller.sequences import track_record


def numbers(conn: sqlite3.Connection, since: str) -> dict[str, object]:
    one = lambda sql, *a: conn.execute(sql, a).fetchone()[0]  # noqa: E731
    revenue = sum(PACKAGES.get(r[0], ("", 0, 0))[2] for r in conn.execute("SELECT price_cents FROM packages WHERE bought_at > ?", (since,)))
    return {
        "leads": one("SELECT COUNT(*) FROM people WHERE kind = 'lead' AND created_at > ?", since),
        "reports": one("SELECT COUNT(*) FROM people WHERE report_sent_at > ?", since),
        "purchases": one("SELECT COUNT(*) FROM packages WHERE bought_at > ?", since),
        "revenue": revenue,
        "sends": one("SELECT COUNT(*) FROM sends WHERE sent_at > ?", since),
        "tried": one("SELECT COUNT(*) FROM shortlist_items WHERE tried_at > ?", since),
        "blocked": one("SELECT COUNT(*) FROM shortlist_items WHERE tried_at > ? AND status NOT IN ('submitted', 'unconfirmed')", since),
        "interviews": one("SELECT COUNT(*) FROM interviews WHERE at > ?", since),
        "questions_open": one("SELECT COUNT(*) FROM questions WHERE answered_at IS NULL"),
        "unsubscribes": one("SELECT COUNT(*) FROM events WHERE kind = 'unsubscribed' AND at > ?", since),
        "emails": one("SELECT COUNT(*) FROM emails WHERE sent_at > ?", since),
        "prospects": one("SELECT COUNT(*) FROM people WHERE kind = 'prospect' AND created_at > ?", since),
        "cold_emails": one("SELECT COUNT(*) FROM emails WHERE channel = 'cold' AND sent_at > ?", since),
        "hn_leads": one("SELECT COUNT(*) FROM events e JOIN people p ON p.id = e.person_id WHERE e.kind = 'report_requested' "
                       "AND p.source = 'hn' AND e.at > ?", since),
        "intake_missing": one("SELECT COUNT(*) FROM people WHERE kind = 'client' AND intake_done_at IS NULL"),
    }


def send(settings: Settings, conn: sqlite3.Connection, now: datetime | None = None) -> None:
    if not settings.operator_email:
        raise ValueError("OPERATOR_EMAIL is not set")
    now = now or datetime.now(UTC)
    since = (now - timedelta(days=7)).isoformat(timespec="seconds")
    failures = conn.execute(
        "SELECT p.email, e.detail, e.at FROM events e JOIN people p ON p.id = e.person_id WHERE e.kind = 'worker_failed' AND e.at > ? ORDER BY e.at DESC LIMIT 20",
        (since,),
    ).fetchall()
    stuck = conn.execute("SELECT email, failures FROM people WHERE failures >= 3").fetchall()
    sample = conn.execute(
        "SELECT p.email, s.company, s.role, s.screenshot FROM sends s JOIN people p ON p.id = s.person_id WHERE s.sent_at > ? ORDER BY RANDOM() LIMIT 5",
        (since,),
    ).fetchall()
    operator = store.upsert_person(conn, settings.operator_email, name="Operator", kind="operator", source="operator")
    emailer.send(settings, conn, operator, "digest", marketing=False, n=numbers(conn, since), record=track_record(conn),
                 failures=failures, stuck=stuck, sample=sample, week=now.date().isoformat())
