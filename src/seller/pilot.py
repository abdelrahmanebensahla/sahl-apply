"""The pilot: email only. Outreach to HN prospects, a reply, a form and a Stripe link, then a summary of what was sent.

No site, no Resend, no sequences. One Gmail sends everything (at most PILOT_DAILY first emails a day, no follow-ups), and
people unsubscribe by replying. Everything after the first email is something you start with one command."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from seller import aihawk_bridge, emailer, prospects, worker
from seller import db as store
from seller.config import Settings
from seller.runner import Runner


def _context(settings: Settings) -> dict[str, object]:
    return {"sender": settings.sender_name, "form_url": settings.form_url}


def daily(settings: Settings, conn: sqlite3.Connection, client=None, now: datetime | None = None) -> list[str]:
    """Find new prospects and send today's first emails, one per person, oldest found first."""
    done = prospects.collect(settings, conn, client)
    room = max(settings.cold_daily_cap - emailer.cold_sent_today(conn, now), 0)
    waiting = conn.execute(
        "SELECT * FROM people p WHERE kind = 'prospect' AND unsubscribed_at IS NULL AND NOT EXISTS "
        "(SELECT 1 FROM emails e WHERE e.person_id = p.id) ORDER BY created_at LIMIT ?",
        (room,),
    ).fetchall()
    for person in waiting:
        try:
            emailer.send(settings, conn, person, "pilot_intro", marketing=True, cold=True, **_context(settings))
            done.append(f"emailed {person['email']}")
        except emailer.DailyCapReached:
            break
    left = conn.execute(
        "SELECT COUNT(*) FROM people p WHERE kind = 'prospect' AND unsubscribed_at IS NULL AND NOT EXISTS "
        "(SELECT 1 FROM emails e WHERE e.person_id = p.id)"
    ).fetchone()[0]
    done.append(f"{len(waiting)} sent today, {left} prospects waiting for the next days")
    return done


def offer(settings: Settings, conn: sqlite3.Connection, email: str) -> None:
    """They replied: send the form and the payment links. Works for anyone, found on HN or not."""
    if not settings.form_url or not settings.links.get("pilot"):
        raise ValueError("set FORM_URL and STRIPE_LINK_PILOT first")
    person = store.person(conn, email) or store.upsert_person(conn, email, source="reply")
    if person["unsubscribed_at"]:
        raise ValueError(f"{email} unsubscribed")
    conn.execute("UPDATE people SET kind = 'lead' WHERE id = ? AND kind = 'prospect'", (person["id"],))
    emailer.send(settings, conn, store.person_by_id(conn, person["id"]), "pilot_offer", marketing=False, **_context(settings))


def summary(settings: Settings, conn: sqlite3.Connection, email: str, home: Path, bought: int = 0) -> int:
    """Email the client every confirmed send in their applier folder. Returns how many."""
    person = store.person(conn, email)
    if person is None:
        raise ValueError(f"no one with the email {email}: run `seller pilot offer` first")
    sends = aihawk_bridge.confirmed_sends(home)
    if not sends:
        raise ValueError(f"no confirmed sends in {home}")
    conn.execute("UPDATE people SET kind = 'client', aihawk_home = COALESCE(aihawk_home, ?) WHERE id = ?", (str(home), person["id"]))
    emailer.send(settings, conn, store.person_by_id(conn, person["id"]), "pilot_summary", marketing=False, sends=sends,
                 bought=bought, **_context(settings))
    return len(sends)


def apply_for(settings: Settings, conn: sqlite3.Connection, run: Runner, email: str, resume: Path, goals: str, places: str,
              count: int, answers: list[str], skip: list[str]) -> dict[str, object]:
    """A paid client's whole job in one go: set up their folder from the form, search, pick the best-fitting jobs (score 4+,
    one per company, no blockers, none they skipped or already got) and apply. The applier guesses nothing: a form that asks
    what the client never told us stops, and is listed under `stopped` for you to ask them about."""
    person = store.person(conn, email) or store.upsert_person(conn, email, source="reply")
    conn.execute("UPDATE people SET kind = 'client', cv_path = ? WHERE id = ?", (str(resume), person["id"]))
    conn.commit()
    person = store.person_by_id(conn, person["id"])
    home = Path(person["aihawk_home"]) if person["aihawk_home"] else worker.folder_for(settings, person)
    args = ["setup", "--resume", str(resume), "--goals", goals, "--places", places]
    for pair in [f"email={email}", *answers]:
        args += ["--answer", pair]
    run(home, *args)
    conn.execute("UPDATE people SET aihawk_home = ? WHERE id = ?", (str(home), person["id"]))
    conn.commit()
    run(home, "search")
    done = {s.posting for s in aihawk_bridge.confirmed_sends(home)}
    skipped = {name.strip().lower() for name in skip if name.strip()}
    room = max(count - len(done), 0)
    picks = [m for m in aihawk_bridge.top_matches(home, limit=10_000)
             if m.url not in done and m.company.lower() not in skipped][:room]
    if not picks:
        return {"home": home, "picked": 0, "sent": 0, "stopped": []}
    answer = run(home, "apply", *[m.job_id for m in picks])
    results = answer.get("results", [])
    stopped = [f"{r.get('company', r['id'])}: {r.get('reason', r['status'])}" for r in results if r["status"] != "submitted"]
    return {"home": home, "picked": len(picks), "sent": len(aihawk_bridge.confirmed_sends(home)), "stopped": stopped}


def unsubscribe(conn: sqlite3.Connection, email: str) -> None:
    """They replied "unsubscribe". Kept on file so they are never found and emailed again."""
    person = store.person(conn, email) or store.upsert_person(conn, email, source="unsubscribe")
    conn.execute("UPDATE people SET unsubscribed_at = COALESCE(unsubscribed_at, ?) WHERE id = ?", (store.now(), person["id"]))
    store.log(conn, "unsubscribed", person["id"], "reply")
    conn.commit()


