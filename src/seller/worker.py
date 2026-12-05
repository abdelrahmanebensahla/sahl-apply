"""The hands-off pipeline. `seller worker` (every 15 minutes, after `seller tick`) moves every person one step on:

1. Free reports: a lead's resume goes into a folder of its own, the applier searches and scores, the report is built and sent.
2. Client setup: once a client's intake is in, their folder gets their resume and answers, set to guess nothing.
3. Shortlists: each week, the best jobs for a client with sends left are emailed for approval. A shortlist not answered
   in AUTO_APPROVE_HOURS counts as approved, as the email says.
4. Sends: approved jobs are applied to, up to the client's balance, and the balance is synced from what was confirmed.
5. Questions: forms that stopped for something the client has not told us become one email of questions. Their answers
   go into their folder and those jobs are tried again.

A step that fails three times in a row for a person stops for that person and goes in the operator's digest."""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from seller import aihawk_bridge, emailer, ledger, report
from seller import db as store
from seller.config import Settings
from seller.runner import BatchError, Runner

MAX_FAILURES = 3
SHORTLIST_EVERY_DAYS = 7
PER_COMPANY_30_DAYS = 2

# Intake answers, as the applier's forms read them.
ANSWER_NAMES = {
    "phone": "phone", "city": "location", "salary_floor": "salary_expectation_minimum_usd", "work_authorization": "work_authorization",
    "needs_sponsorship": "needs_sponsorship", "start_date": "earliest_start_date", "linkedin_url": "linkedin",
    "github_or_portfolio": "portfolio", "eeo": "demographic_questions", "anything_else": "other_facts",
}


def folder_for(settings: Settings, person: sqlite3.Row) -> Path:
    slug = re.sub(r"[^a-z0-9]+", "-", (person["name"] or person["email"].split("@")[0]).lower()).strip("-")[:30] or "person"
    return settings.clients_dir / f"{person['id']:05d}-{slug}" / ".aihawk"


def _failed(conn: sqlite3.Connection, person: sqlite3.Row, stage: str, error: Exception) -> str:
    conn.execute("UPDATE people SET failures = failures + 1 WHERE id = ?", (person["id"],))
    store.log(conn, "worker_failed", person["id"], f"{stage}: {error}"[:1000])
    conn.commit()
    return f"{person['email']}: {stage} failed ({error})"


def _ok(conn: sqlite3.Connection, person: sqlite3.Row) -> None:
    conn.execute("UPDATE people SET failures = 0 WHERE id = ?", (person["id"],))
    conn.commit()


def reports(settings: Settings, conn: sqlite3.Connection, run: Runner) -> list[str]:
    done = []
    waiting = conn.execute(
        "SELECT * FROM people WHERE cv_path IS NOT NULL AND report_sent_at IS NULL AND kind = 'lead' AND failures < ? ORDER BY created_at LIMIT ?",
        (MAX_FAILURES, settings.reports_per_run),
    ).fetchall()
    for person in waiting:
        home = Path(person["aihawk_home"]) if person["aihawk_home"] else folder_for(settings, person)
        try:
            run(home, "setup", "--resume", person["cv_path"], "--goals", person["target_role"], "--places", person["location"] or "",
                "--answer", f"email={person['email']}")
            run(home, "search")
            conn.execute("UPDATE people SET aihawk_home = ? WHERE id = ?", (str(home), person["id"]))
            conn.commit()
            report.build(settings, conn, store.person_by_id(conn, person["id"]), home)
            report.deliver(settings, conn, store.person_by_id(conn, person["id"]))
            _ok(conn, person)
            done.append(f"{person['email']}: report sent")
        except (BatchError, ValueError, FileNotFoundError) as error:
            done.append(_failed(conn, person, "report", error))
    return done


def setup_clients(settings: Settings, conn: sqlite3.Connection, run: Runner) -> list[str]:
    """Clients whose intake is in and whose folder is not set up for them yet."""
    done = []
    rows = conn.execute(
        "SELECT p.*, i.answers FROM people p JOIN intake i ON i.person_id = p.id "
        "WHERE p.kind = 'client' AND p.failures < ? AND NOT EXISTS (SELECT 1 FROM events e WHERE e.person_id = p.id AND e.kind = 'client_ready')",
        (MAX_FAILURES,),
    ).fetchall()
    for person in rows:
        answers = json.loads(person["answers"])
        if not person["cv_path"]:
            continue  # the intake form asks for one; without it nothing can start
        home = Path(person["aihawk_home"]) if person["aihawk_home"] else folder_for(settings, person)
        pairs = [f"email={person['email']}", *(f"{ANSWER_NAMES[k]}={v}" for k, v in answers.items() if k in ANSWER_NAMES and v)]
        args = ["setup", "--resume", person["cv_path"], "--goals", answers.get("target_titles", person["target_role"]),
                "--places", answers.get("locations", person["location"] or "")]
        for pair in pairs:
            args += ["--answer", pair]
        try:
            run(home, *args)
            conn.execute("UPDATE people SET aihawk_home = ? WHERE id = ?", (str(home), person["id"]))
            store.log(conn, "client_ready", person["id"])
            _ok(conn, person)
            done.append(f"{person['email']}: folder set up")
        except BatchError as error:
            done.append(_failed(conn, person, "setup", error))
    return done


def _excluded(answers: dict[str, str]) -> set[str]:
    return {c.strip().casefold() for c in re.split(r"[,\n]", answers.get("exclude_companies", "")) if c.strip()}


def shortlists(settings: Settings, conn: sqlite3.Connection, run: Runner, now: datetime) -> list[str]:
    """A new shortlist for each ready client with sends left and no open shortlist, at most one a week."""
    done = []
    rows = conn.execute(
        "SELECT p.*, i.answers FROM people p JOIN intake i ON i.person_id = p.id WHERE p.kind = 'client' AND p.failures < ? "
        "AND EXISTS (SELECT 1 FROM events e WHERE e.person_id = p.id AND e.kind = 'client_ready')",
        (MAX_FAILURES,),
    ).fetchall()
    for person in rows:
        bought, used = store.balance(conn, person["id"])
        pending = conn.execute(
            "SELECT COUNT(*) FROM shortlist_items i JOIN shortlists s ON s.id = i.shortlist_id "
            "WHERE s.person_id = ? AND i.approved = 1 AND i.tried_at IS NULL AND s.closed_at IS NULL", (person["id"],),
        ).fetchone()[0]
        room = bought - used - pending
        last = conn.execute("SELECT MAX(created_at) FROM shortlists WHERE person_id = ?", (person["id"],)).fetchone()[0]
        open_one = conn.execute("SELECT 1 FROM shortlists WHERE person_id = ? AND approved_at IS NULL", (person["id"],)).fetchone()
        if room <= 0 or open_one or (last and datetime.fromisoformat(last) > now - timedelta(days=SHORTLIST_EVERY_DAYS)):
            continue
        home = Path(person["aihawk_home"])
        try:
            run(home, "search")
            offered = {r[0] for r in conn.execute(
                "SELECT i.job_id FROM shortlist_items i JOIN shortlists s ON s.id = i.shortlist_id WHERE s.person_id = ?", (person["id"],))}
            since = (now - timedelta(days=30)).isoformat()
            recent: dict[str, int] = {}
            for (company,) in conn.execute("SELECT company FROM sends WHERE person_id = ? AND sent_at > ?", (person["id"], since)):
                recent[company.casefold()] = recent.get(company.casefold(), 0) + 1
            excluded = _excluded(json.loads(person["answers"]))
            picks = [
                m for m in aihawk_bridge.top_matches(home, limit=200)
                if m.job_id not in offered and m.company.casefold() not in excluded and recent.get(m.company.casefold(), 0) < PER_COMPANY_30_DAYS
            ][: min(settings.shortlist_size, room)]
            if not picks:
                done.append(f"{person['email']}: no new jobs scored 4+ this week")
                _ok(conn, person)
                continue
            cursor = conn.execute("INSERT INTO shortlists (person_id, token, created_at) VALUES (?, ?, ?)",
                                  (person["id"], secrets.token_urlsafe(24), now.isoformat(timespec="seconds")))
            for m in picks:
                conn.execute("INSERT INTO shortlist_items (shortlist_id, job_id, company, title, location, url, score) VALUES (?, ?, ?, ?, ?, ?, ?)",
                             (cursor.lastrowid, m.job_id, m.company, m.title, m.location, m.url, m.score))
            conn.commit()
            token = conn.execute("SELECT token FROM shortlists WHERE id = ?", (cursor.lastrowid,)).fetchone()[0]
            emailer.send(settings, conn, person, "shortlist_ready", marketing=False, count=len(picks), hours=settings.auto_approve_hours,
                         shortlist_url=f"{settings.public_url}/shortlist/{token}", jobs=picks[:5])
            _ok(conn, person)
            done.append(f"{person['email']}: shortlist of {len(picks)} sent")
        except (BatchError, FileNotFoundError) as error:
            done.append(_failed(conn, person, "shortlist", error))
    return done


def approve_timed_out(settings: Settings, conn: sqlite3.Connection, now: datetime) -> list[str]:
    cutoff = (now - timedelta(hours=settings.auto_approve_hours)).isoformat(timespec="seconds")
    rows = conn.execute("SELECT * FROM shortlists WHERE approved_at IS NULL AND created_at <= ?", (cutoff,)).fetchall()
    for row in rows:
        conn.execute("UPDATE shortlists SET approved_at = ?, approved_by = 'timeout' WHERE id = ?", (now.isoformat(timespec="seconds"), row["id"]))
        store.log(conn, "shortlist_approved", row["person_id"], "timeout")
    conn.commit()
    return [f"shortlist {row['id']}: approved by timeout" for row in rows]


def sends(settings: Settings, conn: sqlite3.Connection, run: Runner, now: datetime) -> list[str]:
    """Apply to approved jobs not tried yet, within each client's balance, then sync and collect questions."""
    done = []
    people = conn.execute(
        "SELECT DISTINCT p.* FROM people p JOIN shortlists s ON s.person_id = p.id JOIN shortlist_items i ON i.shortlist_id = s.id "
        "WHERE s.approved_at IS NOT NULL AND s.closed_at IS NULL AND i.approved = 1 AND i.tried_at IS NULL AND p.failures < ?",
        (MAX_FAILURES,),
    ).fetchall()
    for person in people:
        bought, used = store.balance(conn, person["id"])
        room = bought - used
        items = conn.execute(
            "SELECT i.* FROM shortlist_items i JOIN shortlists s ON s.id = i.shortlist_id WHERE s.person_id = ? AND s.approved_at IS NOT NULL "
            "AND s.closed_at IS NULL AND i.approved = 1 AND i.tried_at IS NULL ORDER BY i.score DESC LIMIT ?", (person["id"], max(room, 0)),
        ).fetchall()
        if not items:
            continue
        home = Path(person["aihawk_home"])
        try:
            answer = run(home, "apply", *[i["job_id"] for i in items])
        except BatchError as error:
            done.append(_failed(conn, person, "apply", error))
            continue
        stamp = now.isoformat(timespec="seconds")
        for result in answer.get("results", []):
            conn.execute("UPDATE shortlist_items SET tried_at = ?, status = ?, reason = ? WHERE job_id = ? AND shortlist_id IN "
                         "(SELECT id FROM shortlists WHERE person_id = ?)", (stamp, result["status"], result.get("reason", ""), result["id"], person["id"]))
        for job_id in answer.get("unknown", []):
            conn.execute("UPDATE shortlist_items SET tried_at = ?, status = 'unknown' WHERE job_id = ? AND shortlist_id IN "
                         "(SELECT id FROM shortlists WHERE person_id = ?)", (stamp, job_id, person["id"]))
        conn.commit()
        ledger.sync(settings, conn, store.person_by_id(conn, person["id"]))
        _close_finished(conn, person["id"])
        done.append(f"{person['email']}: {len(answer.get('results', []))} applications run")
        done += collect_questions(settings, conn, run, store.person_by_id(conn, person["id"]))
        _ok(conn, person)
    return done


def _close_finished(conn: sqlite3.Connection, person_id: int) -> None:
    conn.execute(
        "UPDATE shortlists SET closed_at = ? WHERE person_id = ? AND approved_at IS NOT NULL AND closed_at IS NULL AND NOT EXISTS "
        "(SELECT 1 FROM shortlist_items i WHERE i.shortlist_id = shortlists.id AND i.approved = 1 AND i.tried_at IS NULL)",
        (store.now(), person_id),
    )
    conn.commit()


def collect_questions(settings: Settings, conn: sqlite3.Connection, run: Runner, person: sqlite3.Row) -> list[str]:
    """Forms that stopped for missing information become questions, emailed together."""
    try:
        blocked = run(Path(person["aihawk_home"]), "blocked").get("jobs", [])
    except BatchError as error:
        return [_failed(conn, person, "blocked", error)]
    new = 0
    for job in blocked:
        cursor = conn.execute(
            "INSERT OR IGNORE INTO questions (person_id, job_id, company, title, asked, asked_at) VALUES (?, ?, ?, ?, ?, ?)",
            (person["id"], job["id"], job["company"], job["title"], job.get("asked", "")[:1500], store.now()),
        )
        new += cursor.rowcount
    conn.commit()
    unsent = conn.execute("SELECT * FROM questions WHERE person_id = ? AND emailed_at IS NULL AND answered_at IS NULL", (person["id"],)).fetchall()
    if not unsent:
        return []
    emailer.send(settings, conn, person, "questions_needed", marketing=False, count=len(unsent), questions_url=f"{settings.public_url}/questions/{person['token']}")
    conn.execute("UPDATE questions SET emailed_at = ? WHERE person_id = ? AND emailed_at IS NULL", (store.now(), person["id"]))
    conn.commit()
    return [f"{person['email']}: {len(unsent)} questions emailed"]


def retry_answered(settings: Settings, conn: sqlite3.Connection, run: Runner) -> list[str]:
    """Answers the client gave go into their folder; those jobs are tried again, within the balance."""
    done = []
    people = conn.execute("SELECT DISTINCT p.* FROM people p JOIN questions q ON q.person_id = p.id WHERE q.answered_at IS NOT NULL AND q.retried_at IS NULL").fetchall()
    for person in people:
        rows = conn.execute("SELECT * FROM questions WHERE person_id = ? AND answered_at IS NOT NULL AND retried_at IS NULL", (person["id"],)).fetchall()
        home = Path(person["aihawk_home"])
        bought, used = store.balance(conn, person["id"])
        try:
            for q in rows:
                run(home, "answer", f"answered_for_{q['company']}"[:60], f"The form asked: {q['asked'][:300]} The candidate answered: {q['answer']}")
            ids = [q["job_id"] for q in rows][: max(bought - used, 0)]
            if ids:
                run(home, "apply", *ids)
            conn.execute("UPDATE questions SET retried_at = ? WHERE person_id = ? AND answered_at IS NOT NULL AND retried_at IS NULL", (store.now(), person["id"]))
            conn.commit()
            ledger.sync(settings, conn, store.person_by_id(conn, person["id"]))
            _ok(conn, person)
            done.append(f"{person['email']}: {len(ids)} answered jobs retried")
        except BatchError as error:
            done.append(_failed(conn, person, "retry", error))
    return done


def run_all(settings: Settings, conn: sqlite3.Connection, run: Runner, now: datetime | None = None) -> list[str]:
    now = now or datetime.now(UTC)
    lines: list[str] = []
    for step in (
        lambda: reports(settings, conn, run),
        lambda: setup_clients(settings, conn, run),
        lambda: approve_timed_out(settings, conn, now),
        lambda: sends(settings, conn, run, now),
        lambda: retry_answered(settings, conn, run),
        lambda: shortlists(settings, conn, run, now),
    ):
        lines += step()
    return lines
