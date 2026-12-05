"""The free "top jobs for your resume" report: the lead magnet. Built from the applier's scores for the lead's CV."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from seller import aihawk_bridge, emailer, sequences
from seller import db as store
from seller.config import Settings


def build(settings: Settings, conn: sqlite3.Connection, person: sqlite3.Row, home: Path, limit: int = 25) -> Path:
    matches = aihawk_bridge.top_matches(home, limit)
    if not matches:
        raise ValueError("no job scored 4 or more without a blocker: widen the search before sending a report")
    html = emailer.env.get_template("web/report.html").render(brand=settings.brand, person=person, matches=matches, links=settings.links,
                                                              public_url=settings.public_url)
    out = settings.data / "reports" / f"{person['id']}-{person['token'][:8]}.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    conn.execute("UPDATE people SET report_path = ?, aihawk_home = COALESCE(aihawk_home, ?) WHERE id = ?", (str(out), str(home), person["id"]))
    conn.commit()
    return out


def deliver(settings: Settings, conn: sqlite3.Connection, person: sqlite3.Row) -> None:
    """Email the report link (the person asked for it, so it is not marketing) and start the nurture sequence."""
    person = store.person_by_id(conn, person["id"])
    if not person["report_path"]:
        raise ValueError("build the report first")
    matches = len(aihawk_bridge.top_matches(Path(person["aihawk_home"]))) if person["aihawk_home"] else 0
    emailer.send(settings, conn, person, "report_ready", marketing=False,
                 report_url=f"{settings.public_url}/report/{person['token']}", count=matches)
    conn.execute("UPDATE people SET report_sent_at = ? WHERE id = ?", (store.now(), person["id"]))
    conn.commit()
    if person["consent_marketing"]:
        sequences.enroll(conn, person["id"], "lead_nurture")
