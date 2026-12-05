"""The operator's commands. Run `seller tick` every 15 minutes (cron or Windows Task Scheduler) to send what is due."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import click

from seller import config, content, ledger, report, sequences
from seller import db as store


def _ctx():
    settings = config.load()
    return settings, store.connect(settings.db_path)


def _person(conn, email):
    person = store.person(conn, email)
    if person is None:
        raise click.ClickException(f"no one with the email {email}")
    return person


@click.group()
def main() -> None:
    """Seller system for the done-for-you job application service."""


@main.command()
def tick() -> None:
    """Send every sequence email now due."""
    settings, conn = _ctx()
    for line in sequences.tick(settings, conn, sequences.load(), datetime.now(UTC)):
        click.echo(line)


@main.group()
def leads() -> None:
    """Free report requests."""


@leads.command("waiting")
def leads_waiting() -> None:
    """Leads whose free report is not sent yet, oldest first."""
    _, conn = _ctx()
    rows = conn.execute("SELECT * FROM people WHERE cv_path IS NOT NULL AND report_sent_at IS NULL ORDER BY created_at").fetchall()
    for row in rows:
        click.echo(f"{row['created_at']}  {row['email']}  role: {row['target_role']}  cv: {row['cv_path']}")
    click.echo(f"{len(rows)} waiting")


@leads.command("report")
@click.argument("email")
@click.argument("aihawk_home", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--send/--no-send", default=True, help="Email it at once (default) or only build it to look at first.")
def leads_report(email: str, aihawk_home: Path, send: bool) -> None:
    """Build the top-25 report from the applier folder where this lead's CV was searched and scored, and email it."""
    settings, conn = _ctx()
    person = _person(conn, email)
    path = report.build(settings, conn, person, aihawk_home)
    click.echo(f"report: {path}")
    if send:
        report.deliver(settings, conn, person)
        click.echo("emailed, nurture sequence started" if person["consent_marketing"] else "emailed (no marketing consent: no follow-ups)")


@main.group()
def client() -> None:
    """Paying clients."""


@client.command("home")
@click.argument("email")
@click.argument("aihawk_home", type=click.Path(exists=True, file_okay=False, path_type=Path))
def client_home(email: str, aihawk_home: Path) -> None:
    """Set the applier folder kept for this client."""
    _, conn = _ctx()
    person = _person(conn, email)
    conn.execute("UPDATE people SET aihawk_home = ? WHERE id = ?", (str(aihawk_home.resolve()), person["id"]))
    conn.commit()
    click.echo("set")


@client.command("sync")
@click.option("--email", default="", help="One client; all clients when left out.")
def client_sync(email: str) -> None:
    """Copy confirmed sends from each client's applier folder and send low-balance emails."""
    settings, conn = _ctx()
    people = [_person(conn, email)] if email else conn.execute("SELECT * FROM people WHERE kind = 'client' AND aihawk_home IS NOT NULL").fetchall()
    for person in people:
        new, remaining = ledger.sync(settings, conn, person)
        click.echo(f"{person['email']}: {new} new confirmed sends, {remaining} remaining")


@client.command("weekly")
def client_weekly() -> None:
    """Email every active client their weekly report (run Mondays)."""
    settings, conn = _ctx()
    for person in conn.execute("SELECT * FROM people WHERE kind = 'client'").fetchall():
        bought, used = store.balance(conn, person["id"])
        if bought:
            ledger.weekly_report(settings, conn, person)
            click.echo(f"{person['email']}: sent ({used}/{bought})")


@client.command("interview")
@click.argument("email")
@click.argument("company")
def client_interview(email: str, company: str) -> None:
    """Record an interview request a client reported. The first one starts the referral ask."""
    settings, conn = _ctx()
    ledger.interview(settings, conn, _person(conn, email), company)
    click.echo("recorded")


@client.command("credit")
@click.argument("email")
@click.argument("sends", type=int)
@click.argument("reason")
def client_credit(email: str, sends: int, reason: str) -> None:
    """Add free sends (make-good, goodwill)."""
    _, conn = _ctx()
    person = _person(conn, email)
    conn.execute("INSERT INTO credits (person_id, sends, reason, at) VALUES (?, ?, ?, ?)", (person["id"], sends, reason, store.now()))
    conn.commit()
    click.echo("credited")


@client.command("list")
def client_list() -> None:
    _, conn = _ctx()
    for person in conn.execute("SELECT * FROM people WHERE kind = 'client' ORDER BY created_at").fetchall():
        bought, used = store.balance(conn, person["id"])
        intake = "intake done" if person["intake_done_at"] else "INTAKE MISSING"
        click.echo(f"{person['email']:<35} {used:>4}/{bought:<4} {intake}  code {person['referral_code'] or '-'}")


@main.group()
def partner() -> None:
    """Student orgs, coaches and bootcamps you reach by email (business contacts you found yourself, never scraped)."""


@partner.command("add")
@click.argument("email")
@click.argument("name")
@click.option("--org", default="", help="The organization, used in the email.")
def partner_add(email: str, name: str, org: str) -> None:
    """Add a partner contact and start the two-email outreach (opt-out honored). Marketing consent is recorded as the
    business-contact basis: only add people whose role makes the email relevant to them."""
    _, conn = _ctx()
    person = store.upsert_person(conn, email, name=name, kind="partner", source="partner", note=org,
                                 consent_marketing=1, consent_at=store.now())
    sequences.enroll(conn, person["id"], "partner_outreach")
    click.echo("added; the first email goes at the next tick")


@main.command("content")
@click.option("--out", type=click.Path(path_type=Path), default=None)
@click.option("--offset", default=0, help="Topic rotation: raise by 2 each week.")
def content_cmd(out: Path | None, offset: int) -> None:
    """Draft next week's posts to a CSV for review and scheduling in Buffer."""
    settings, conn = _ctx()
    rows = content.week(conn, date.today(), offset)
    path = content.write(rows, out or settings.data / "content" / f"week-{date.today().isoformat()}.csv")
    click.echo(f"{len(rows)} drafts: {path}")


@main.command()
def stats() -> None:
    _, conn = _ctx()
    record = sequences.track_record(conn)
    leads = conn.execute("SELECT COUNT(*) FROM people WHERE kind = 'lead'").fetchone()[0]
    reports = conn.execute("SELECT COUNT(*) FROM people WHERE report_sent_at IS NOT NULL").fetchone()[0]
    click.echo(f"leads {leads}, reports sent {reports}, clients {record['clients']}, confirmed sends {record['sends']}, "
               f"interviews {record['interviews']} ({record['per_100']} per 100)")
