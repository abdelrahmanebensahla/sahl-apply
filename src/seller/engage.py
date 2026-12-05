"""Find public conversations where people talk about the early-career job search, draft a helpful reply with Claude, and
email the operator a short daily list. The operator reads, edits and posts by hand: nothing here posts anywhere.

Replies are drafted to help first. The service is mentioned only when the thread asks for tools or services, and then
with a plain disclosure that it is ours, since HN and most subreddits treat undisclosed promotion as spam."""

from __future__ import annotations

import re
import sqlite3
from datetime import UTC, datetime, timedelta

import httpx

from seller import db as store
from seller import emailer, feeds
from seller.config import Settings

KEYWORDS: dict[str, int] = {
    r"new[ -]?grad": 3, r"entry[ -]level": 3, r"recent(ly)? grad": 3, r"class of 20\d\d": 2, r"junior": 1,
    r"no (callbacks|responses|interviews)": 3, r"hundreds of applications|\d{3}\+? applications": 3, r"ghosted": 2,
    r"job (hunt|search)": 2, r"applying to jobs": 2, r"resume (review|feedback)": 2, r"\bats\b|applicant tracking": 2,
    r"cover letters?": 1, r"internship": 1, r"laid off": 1,
}
MIN_SCORE = 4
SKIP_MARK = "SKIP"

SYSTEM = """You draft forum replies for {brand}, a small service that applies to jobs for early-career candidates: it scores \
open postings against a resume, tailors the resume per job, and applies only to jobs the candidate approves. It offers a free \
report of the 25 best-fit open jobs for a resume.

The operator will read your draft, edit it, and post it under their own name. Write the reply only, in plain text, under 120 \
words, in a direct, specific, peer-to-peer voice. Give concrete, practical advice that answers what the person asked. Never \
invent facts, numbers, results or testimonials. Do not mention {brand} unless the person asks for tools, services or help \
applying at scale; if you do mention it, say plainly it is the operator's own service and offer the free report, once.

If the post is not a person looking for job-search help, or a reply would add nothing, answer with exactly {skip}."""


def score(text: str) -> int:
    return sum(weight for pattern, weight in KEYWORDS.items() if re.search(pattern, text, re.I))


def collect(settings: Settings, conn: sqlite3.Connection, client: httpx.Client | None = None) -> list[str]:
    done: list[str] = []
    for feed in settings.monitor_feeds:
        try:
            items = feeds.fetch(feed, client)
        except Exception as exc:
            done.append(f"feed failed: {feed}: {exc}")
            continue
        source = "reddit" if "reddit.com" in feed else "hn" if "hnrss" in feed or "ycombinator" in feed else "web"
        for item in items:
            if not item.url or conn.execute("SELECT 1 FROM mentions WHERE url = ?", (item.url,)).fetchone():
                continue
            points = score(f"{item.title}\n{item.text}")
            if points < MIN_SCORE:
                continue
            conn.execute(
                "INSERT INTO mentions (url, source, title, text, author, score, found_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (item.url, source, item.title[:300], item.text[:4000], item.author, points, store.now()),
            )
            done.append(f"mention ({points}): {item.url}")
        conn.commit()
    return done


def _client(settings: Settings):
    import anthropic  # only needed when drafting

    return anthropic.Anthropic(api_key=settings.anthropic_key or None)


def draft_one(settings: Settings, client, mention: sqlite3.Row) -> tuple[str, str]:
    """(status, text). Opus 5.5 with server-side refusal fallbacks; a refusal or an error leaves a status, never a guess."""
    try:
        response = client.beta.messages.create(
            model=settings.draft_model,
            max_tokens=2000,
            thinking={"type": "adaptive"},
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=SYSTEM.format(brand=settings.brand, skip=SKIP_MARK),
            messages=[{"role": "user", "content": f"Post title: {mention['title']}\n\nPost:\n{mention['text']}"}],
        )
    except Exception as exc:
        return "error", str(exc)[:300]
    if response.stop_reason == "refusal":
        return "refused", ""
    text = "".join(block.text for block in response.content if block.type == "text").strip()
    if not text or text == SKIP_MARK:
        return "skip", ""
    return "drafted", text


def draft(settings: Settings, conn: sqlite3.Connection, client=None) -> list[str]:
    """Draft replies for the best new mentions, up to DRAFTS_PER_DAY. Without an Anthropic key, mentions go in the list bare."""
    day = datetime.now(UTC).date().isoformat()
    used = conn.execute("SELECT COUNT(*) FROM mentions WHERE drafted_at >= ?", (day,)).fetchone()[0]
    rows = conn.execute(
        "SELECT * FROM mentions WHERE draft_status IS NULL ORDER BY score DESC, found_at DESC LIMIT ?",
        (max(settings.drafts_per_day - used, 0),),
    ).fetchall()
    if not rows:
        return []
    if not settings.anthropic_key:
        for row in rows:
            conn.execute("UPDATE mentions SET draft_status = 'template', drafted_at = ? WHERE id = ?", (store.now(), row["id"]))
        conn.commit()
        return [f"no ANTHROPIC_API_KEY: {len(rows)} mentions listed without drafts"]
    client = client or _client(settings)
    done = []
    for row in rows:
        status, text = draft_one(settings, client, row)
        conn.execute("UPDATE mentions SET draft = ?, draft_status = ?, drafted_at = ? WHERE id = ?",
                     (text or None, status, store.now(), row["id"]))
        done.append(f"{status}: {row['url']}")
    conn.commit()
    return done


def send_digest(settings: Settings, conn: sqlite3.Connection, now: datetime | None = None) -> str:
    """Email the operator what is ready to post. Once a day; mentions older than 3 days are dropped (threads go cold)."""
    if not settings.operator_email:
        return "no OPERATOR_EMAIL: engagement list not sent"
    now = now or datetime.now(UTC)
    cutoff = (now - timedelta(days=3)).isoformat(timespec="seconds")
    rows = conn.execute(
        "SELECT * FROM mentions WHERE digested_at IS NULL AND draft_status IN ('drafted', 'template') AND found_at >= ? "
        "ORDER BY score DESC",
        (cutoff,),
    ).fetchall()
    if not rows:
        return "nothing new to engage with"
    operator = store.upsert_person(conn, settings.operator_email, name="Operator", kind="operator", source="operator")
    emailer.send(settings, conn, operator, "engage_digest", marketing=False, mentions=rows, day=now.date().isoformat())
    conn.executemany("UPDATE mentions SET digested_at = ? WHERE id = ?", [(store.now(), row["id"]) for row in rows])
    conn.commit()
    return f"engagement list sent: {len(rows)} threads"
