"""Reads one client's applier folder, read-only: the scored jobs in data/jobs.db and the sends in applied.csv.

The seller never writes there and never imports the applier's code, so the two can change apart. If the applier's tables
change, this file is the one place to follow them."""

from __future__ import annotations

import csv
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

CONFIRMED = "sent and confirmed"  # the applier's word for a send the employer's page confirmed (store.SENT_WORDS)


@dataclass(frozen=True)
class Match:
    job_id: str
    company: str
    title: str
    location: str
    url: str
    score: float  # 1 to 5, as the applier shows it
    matched: tuple[str, ...]
    missing: tuple[str, ...]
    blockers: tuple[str, ...]


@dataclass(frozen=True)
class SendRow:
    when: str
    company: str
    role: str
    posting: str
    screenshot: str


def _score(certainty: float) -> float:
    return round(1 + 4 * min(1.0, max(0.0, certainty)), 1)


def top_matches(home: Path, limit: int = 25, min_score: float = 4.0) -> list[Match]:
    """The best-scored jobs with no hard blocker, best first, one per company."""
    path = home / "data" / "jobs.db"
    if not path.is_file():
        raise FileNotFoundError(f"no applier store at {path}: run a search there first")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT j.id, j.company, j.title, j.location, j.url, f.certainty, f.matched, f.missing, f.blockers "
        "FROM fit_scores f JOIN jobs j ON j.id = f.job_id WHERE j.status = 'new' ORDER BY f.certainty DESC"
    ).fetchall()
    conn.close()
    out: list[Match] = []
    companies: set[str] = set()
    for row in rows:
        blockers = tuple(json.loads(row["blockers"] or "[]"))
        score = _score(row["certainty"])
        if blockers or score < min_score or row["company"].casefold() in companies:
            continue
        companies.add(row["company"].casefold())
        out.append(Match(row["id"], row["company"], row["title"], row["location"], row["url"], score,
                         tuple(json.loads(row["matched"] or "[]")), tuple(json.loads(row["missing"] or "[]")), blockers))
        if len(out) == limit:
            break
    return out


def confirmed_sends(home: Path) -> list[SendRow]:
    """Every send the employer's page confirmed, from applied.csv. Only these are billed."""
    for path in (home / "applied.csv", home / "data" / "applied.csv"):
        if path.is_file():
            break
    else:
        return []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    return [
        SendRow(r["When"], r["Company"].lstrip("'"), r["Role"].lstrip("'"), r["Posting"].lstrip("'"), r.get("Screenshot", ""))
        for r in rows if r.get("Status") == CONFIRMED and r.get("Posting")
    ]
