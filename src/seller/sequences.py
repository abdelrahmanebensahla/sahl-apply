"""Timed email sequences: enroll a person, then `tick` (run every 15 minutes by cron or Task Scheduler) sends what is due."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

import yaml

from seller import db as store
from seller import emailer
from seller.config import Settings

DEFAULT_FILE = Path(__file__).resolve().parents[2] / "config" / "sequences.yaml"


@dataclass(frozen=True)
class Step:
    template: str
    after_hours: float
    marketing: bool
    only_if: str = ""
    cold: bool = False


@dataclass(frozen=True)
class Sequence:
    name: str
    steps: tuple[Step, ...]
    exit_if: tuple[str, ...]


def load(path: Path = DEFAULT_FILE) -> dict[str, Sequence]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))["sequences"]
    out = {}
    for name, body in raw.items():
        steps = tuple(
            Step(s["template"], float(s["after_hours"]), bool(s["marketing"]), s.get("only_if", ""), bool(s.get("cold", False)))
            for s in body["steps"]
        )
        for check in (*body.get("exit_if", []), *(s.only_if for s in steps if s.only_if)):
            if check not in PREDICATES:
                raise ValueError(f"sequence {name}: unknown predicate {check}")
        out[name] = Sequence(name, steps, tuple(body.get("exit_if", [])))
    return out


def _since_start(conn: sqlite3.Connection, person: sqlite3.Row, started: str) -> bool:
    return conn.execute("SELECT 1 FROM packages WHERE person_id = ? AND bought_at > ?", (person["id"], started)).fetchone() is None


PREDICATES: dict[str, Callable[[sqlite3.Connection, sqlite3.Row, str], bool]] = {
    "is_client": lambda c, p, s: p["kind"] == "client",
    "intake_incomplete": lambda c, p, s: not p["intake_done_at"],
    "no_package_since_start": _since_start,
    "has_interview": lambda c, p, s: c.execute("SELECT 1 FROM interviews WHERE person_id = ?", (p["id"],)).fetchone() is not None,
    "unsubscribed": lambda c, p, s: bool(p["unsubscribed_at"]),
    "became_lead": lambda c, p, s: p["kind"] in ("lead", "client"),
}


def enroll(conn: sqlite3.Connection, person_id: int, sequence: str, at: str | None = None) -> bool:
    """Start a sequence for a person; False when they are already in it (a sequence runs once per person)."""
    cursor = conn.execute(
        "INSERT OR IGNORE INTO enrollments (person_id, sequence, started_at) VALUES (?, ?, ?)", (person_id, sequence, at or store.now())
    )
    if cursor.rowcount:
        store.log(conn, "enrolled", person_id, sequence)
    conn.commit()
    return bool(cursor.rowcount)


def tick(settings: Settings, conn: sqlite3.Connection, sequences: dict[str, Sequence], now: datetime) -> list[str]:
    """Send every step now due. Returns one line per action, for the log."""
    done: list[str] = []
    rows = conn.execute("SELECT * FROM enrollments WHERE done_at IS NULL").fetchall()
    for enrollment in rows:
        sequence = sequences.get(enrollment["sequence"])
        if sequence is None:
            continue
        person = store.person_by_id(conn, enrollment["person_id"])
        started = enrollment["started_at"]
        step_index = enrollment["next_step"]

        def finish(reason: str) -> None:
            conn.execute("UPDATE enrollments SET done_at = ? WHERE person_id = ? AND sequence = ?", (store.now(), person["id"], sequence.name))
            done.append(f"{person['email']}: {sequence.name} ended ({reason})")

        if any(PREDICATES[check](conn, person, started) for check in sequence.exit_if):
            finish("exit condition")
            continue
        while step_index < len(sequence.steps):
            step = sequence.steps[step_index]
            due = datetime.fromisoformat(started) + timedelta(hours=step.after_hours)
            if due > now:
                break
            if not step.only_if or PREDICATES[step.only_if](conn, person, started):
                try:
                    emailer.send(settings, conn, person, step.template, step.marketing, cold=step.cold, **context(conn, person))
                    done.append(f"{person['email']}: sent {step.template}")
                except emailer.Unsubscribed:
                    done.append(f"{person['email']}: skipped {step.template} (no marketing consent)")
                except emailer.DailyCapReached:
                    done.append(f"{person['email']}: {step.template} waits for tomorrow (cold daily cap)")
                    break
            step_index += 1
            conn.execute("UPDATE enrollments SET next_step = ? WHERE person_id = ? AND sequence = ?", (step_index, person["id"], sequence.name))
            if step.cold:
                break  # one cold email per person per tick, so a late first email is never followed at once by the second
        if step_index >= len(sequence.steps):
            finish("all steps sent")
        conn.commit()
    return done


def context(conn: sqlite3.Connection, person: sqlite3.Row) -> dict[str, object]:
    """What every template may use beyond the person: their balance and referral code, and the service's real track record."""
    bought, used = store.balance(conn, person["id"])
    return {"bought": bought, "used": used, "remaining": max(bought - used, 0), "referral_code": person["referral_code"] or "", "stats": track_record(conn)}


def track_record(conn: sqlite3.Connection) -> dict[str, float | int]:
    """Real numbers only: confirmed sends, interviews and the rate. Templates show them only once there are enough sends."""
    sends = conn.execute("SELECT COUNT(*) FROM sends").fetchone()[0]
    interviews = conn.execute("SELECT COUNT(*) FROM interviews").fetchone()[0]
    clients = conn.execute("SELECT COUNT(*) FROM people WHERE kind = 'client'").fetchone()[0]
    return {"sends": sends, "interviews": interviews, "clients": clients, "per_100": round(100 * interviews / sends, 1) if sends else 0.0, "enough": sends >= 300}
