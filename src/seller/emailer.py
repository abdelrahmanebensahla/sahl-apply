"""Email out through Resend, or into data/outbox/ as files when no key is set (a dry run).

Every template is a Jinja file whose first line is `Subject: ...`. Marketing mail gets the unsubscribe link and the postal
address CAN-SPAM asks for; a person who unsubscribed gets no marketing mail, ever. Transactional mail (a receipt, the report
they asked for, their weekly report) still goes."""

from __future__ import annotations

import json
import re
import sqlite3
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
        brand=settings.brand, address=settings.address, unsubscribe_url=unsubscribe_url, marketing=marketing
    )
    return Email(person["email"], subject, f"{body}\n{footer}", unsubscribe_url)


def send(settings: Settings, conn: sqlite3.Connection, person: sqlite3.Row, template: str, marketing: bool, **context: object) -> str:
    """Send one email and record it. Returns the provider's id, or the outbox file in a dry run."""
    if marketing and (person["unsubscribed_at"] or not person["consent_marketing"]):
        raise Unsubscribed(person["email"])
    if marketing and not settings.address:
        raise ValueError("BUSINESS_ADDRESS is empty: marketing email needs a postal address (CAN-SPAM)")
    email = render(settings, template, person, marketing, **context)
    if settings.dry_run:
        outbox = settings.data / "outbox"
        outbox.mkdir(parents=True, exist_ok=True)
        path = outbox / f"{store.now().replace(':', '')}-{person['id']}-{template}.html"
        path.write_text(f"<!-- To: {email.to} | Subject: {email.subject} -->\n{email.html}", encoding="utf-8")
        provider_id = f"dry-run:{path.name}"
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
    conn.execute(
        "INSERT INTO emails (person_id, template, subject, provider_id, sent_at) VALUES (?, ?, ?, ?, ?)",
        (person["id"], template, email.subject, provider_id, store.now()),
    )
    store.log(conn, "email_sent", person["id"], json.dumps({"template": template}))
    conn.commit()
    return provider_id
