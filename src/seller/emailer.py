"""Email out through Resend, or into data/outbox/ as files when no key is set (a dry run).

Every template is a Jinja file whose first line is `Subject: ...`. Marketing mail gets the unsubscribe link and the postal
address CAN-SPAM asks for; a person who unsubscribed gets no marketing mail, ever. Transactional mail (a receipt, the report
they asked for, their weekly report) still goes.

Cold mail (to prospects and partners who never opted in) goes another way: through the COLD_SMTP_* mailbox, on a separate
domain, never through Resend, whose acceptable use policy forbids cold outreach. Without that mailbox it lands in
data/outbox/ like a dry run."""

from __future__ import annotations

import json
import re
import smtplib
import sqlite3
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import make_msgid
from dataclasses import dataclass
from pathlib import Path

import httpx
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from seller import db as store
from seller.config import Settings

TEMPLATES = Path(__file__).parent / "templates"
RESEND_URL = "https://api.resend.com/emails"

env = Environment(
    loader=FileSystemLoader(TEMPLATES),
    autoescape=select_autoescape(["html"]),
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)


class Unsubscribed(Exception):
    """Marketing mail to someone who opted out, or never opted in: not sent."""


@dataclass(frozen=True)
class Email:
    to: str
    subject: str
    html: str
    unsubscribe_url: str


class DailyCapReached(Exception):
    """COLD_DAILY_CAP cold emails already went today."""


def render(settings: Settings, template: str, person: sqlite3.Row, marketing: bool, **context: object) -> Email:
    unsubscribe_url = f"{settings.public_url}/unsubscribe/{person['token']}"
    first = (person["name"] or "").split(" ")[0] or "there"
    body = env.get_template(f"email/{template}.html").render(
        brand=settings.brand, first=first, person=person, public_url=settings.public_url, links=settings.links,
        intake_url=f"{settings.public_url}/intake/{person['token']}", **context,
    )
    match = re.match(r"\s*Subject:\s*(.+)\n", body)
    if not match:
        raise ValueError(f"template {template} has no Subject line")
    subject, body = match.group(1).strip(), body[match.end():]
    footer = env.get_template("email/_footer.html").render(
        brand=settings.brand, address=settings.address, unsubscribe_url=unsubscribe_url, marketing=marketing,
        basis="" if person["consent_marketing"] else person["contact_basis"], pilot=settings.pilot,
    )
    return Email(person["email"], subject, f"{body}\n{footer}", unsubscribe_url)


def cold_sent_today(conn: sqlite3.Connection, now: datetime | None = None) -> int:
    day = (now or datetime.now(UTC)).date().isoformat()
    return conn.execute("SELECT COUNT(*) FROM emails WHERE channel = 'cold' AND sent_at >= ?", (day,)).fetchone()[0]


def may_market(person: sqlite3.Row) -> bool:
    return not person["unsubscribed_at"] and bool(person["consent_marketing"] or person["contact_basis"])


def send(settings: Settings, conn: sqlite3.Connection, person: sqlite3.Row, template: str, marketing: bool, cold: bool = False,
         **context: object) -> str:
    """Send one email and record it. Returns the provider's id, or the outbox file in a dry run."""
    if marketing and not may_market(person):
        raise Unsubscribed(person["email"])
    if marketing and not settings.address:
        raise ValueError("BUSINESS_ADDRESS is empty: marketing email needs a postal address (CAN-SPAM)")
    if cold and cold_sent_today(conn) >= settings.cold_daily_cap:
        raise DailyCapReached(str(settings.cold_daily_cap))
    smtp = cold or settings.pilot  # in pilot mode the one Gmail carries every email
    email = render(settings, template, person, marketing, **context)
    dry = settings.cold_dry_run if smtp else settings.dry_run
    if dry:
        outbox = settings.data / "outbox"
        outbox.mkdir(parents=True, exist_ok=True)
        path = outbox / f"{store.now().replace(':', '')}-{person['id']}-{template}.html"
        path.write_text(f"<!-- To: {email.to} | Subject: {email.subject} -->\n{email.html}", encoding="utf-8")
        provider_id = f"dry-run:{path.name}"
    elif smtp:
        provider_id = _smtp(settings, email)
    else:
        payload = {
            "from": settings.from_email,
            "to": [email.to],
            "subject": email.subject,
            "html": email.html,
            "headers": {"List-Unsubscribe": f"<{email.unsubscribe_url}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"},
        }
        if settings.reply_to:
            payload["reply_to"] = settings.reply_to
        response = httpx.post(RESEND_URL, headers={"Authorization": f"Bearer {settings.resend_key}"}, json=payload, timeout=30)
        response.raise_for_status()
        provider_id = str(response.json().get("id", ""))
    # A cold dry run still counts against the cap, so the outbox shows the real daily pace.
    channel = "cold" if cold else "outbox" if dry else "smtp" if smtp else "resend"
    conn.execute(
        "INSERT INTO emails (person_id, template, subject, provider_id, channel, sent_at) VALUES (?, ?, ?, ?, ?, ?)",
        (person["id"], template, email.subject, provider_id, channel, store.now()),
    )
    store.log(conn, "email_sent", person["id"], json.dumps({"template": template, "channel": channel}))
    conn.commit()
    return provider_id


def _smtp(settings: Settings, email: Email) -> str:
    message = EmailMessage()
    sender = settings.cold_from_email or settings.cold_smtp_user
    message["From"] = sender
    message["To"] = email.to
    message["Subject"] = email.subject
    message["Reply-To"] = settings.cold_reply_to or sender
    if not settings.pilot:  # the pilot has no site to unsubscribe on: people reply instead, as the footer says
        message["List-Unsubscribe"] = f"<{email.unsubscribe_url}>"
        message["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    else:
        message["List-Unsubscribe"] = f"<mailto:{settings.cold_smtp_user}?subject=unsubscribe>"
    message["Message-ID"] = make_msgid(domain=sender.rsplit("@", 1)[-1].strip(">") or None)
    message.set_content(re.sub(r"<[^>]+>", "", email.html))
    message.add_alternative(email.html, subtype="html")
    with smtplib.SMTP(settings.cold_smtp_host, settings.cold_smtp_port, timeout=30) as server:
        server.starttls()
        if settings.cold_smtp_user:
            server.login(settings.cold_smtp_user, settings.cold_smtp_password)
        server.send_message(message)
    return message["Message-ID"]
