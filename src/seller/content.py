"""A week of social posts, drafted from a topic bank and the service's real numbers, for scheduling through Buffer.

Buffer posts through each network's official API, which LinkedIn's terms allow; automated DMs, connection requests and
scraping are not, so none of that is here. Drafts are written to a CSV to review before anything is queued: nothing posts
by itself, and no number appears that the database does not hold."""

from __future__ import annotations

import csv
import sqlite3
from datetime import date, timedelta
from pathlib import Path

from seller.sequences import track_record

# Each post stands on a public, sourced fact or on how the service works. Edit freely; keep sources in the text.
TOPICS: tuple[str, ...] = (
    "Huntr's Q3 2026 data: people applying to entry-level titles get an interview on about 3.9% of applications. Senior titles: 6.4%. "
    "If you're a new grad, that's roughly 1 interview per 25 applications. Fit matters more than volume: send fewer, better-matched ones.",
    "Applying on the company's own career site converted at 6.0% in Huntr's Q3 2026 data, against 3.4% on job boards. "
    "When a job board links to the employer's form, use the form.",
    "Recruiters are wary of AI-written applications. Greenhouse's Nov 2026 survey: 9 in 10 US employers think they turned away real "
    "candidates because applications looked fake. The fix isn't to stop using tools, it's to never claim a skill you don't have.",
    "How we choose jobs for a client: every posting gets one question, is this in line with you, scored 1 to 5 against your resume. "
    "We only apply to 4s and 5s, and you approve the list before anything is sent.",
    "What a tailored resume means here: reordered and reworded in the posting's terms, never a skill, number or title you don't have. "
    "A draft that adds one is thrown out automatically.",
    "Applying 8+ times to the same company converted at 2.4% per application in Huntr's data. We cap it at 2 per company a month.",
    "Free: send us your resume and target role, get the 25 open jobs that fit you best, with the keywords each one wants that "
    "your resume doesn't show yet. Link in comments.",
)

CHANNELS = ("linkedin", "x")
POST_DAYS = (1, 3)  # Tuesday and Thursday


def week(conn: sqlite3.Connection, start: date, offset: int = 0) -> list[dict[str, str]]:
    stats = track_record(conn)
    posts: list[str] = []
    if stats["enough"]:
        posts.append(
            f"Where our pilot stands: {stats['sends']} applications confirmed for {stats['clients']} clients, "
            f"{stats['interviews']} interview requests so far ({stats['per_100']} per 100 applications). Every number is from our own log."
        )
    while len(posts) < len(POST_DAYS):
        posts.append(TOPICS[(offset + len(posts)) % len(TOPICS)])
    monday = start - timedelta(days=start.weekday())
    rows = []
    for day, text in zip(POST_DAYS, posts):
        for channel in CHANNELS:
            rows.append({"date": (monday + timedelta(days=7 + day)).isoformat(), "channel": channel, "text": text})
    return rows


def write(rows: list[dict[str, str]], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fieldnames=["date", "channel", "text"])
        writer.writeheader()
        writer.writerows(rows)
    return path
