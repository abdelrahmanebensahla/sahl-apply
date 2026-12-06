"""The operator's commands. Run `seller tick` every 15 minutes (cron or Windows Task Scheduler) to send what is due."""

from __future__ import annotations

import os
import time
from datetime import UTC, date, datetime
from pathlib import Path

import click

import csv

from seller import buffer, config, content, digest, emailer, engage, ledger, pilot, prospects, report, sequences, tally, worker
from seller.runner import Batch, BatchError
from seller import db as store


def _ctx():
    settings = config.load()
    return settings, store.connect(settings.db_path)


def _not_pilot(settings) -> None:
    if settings.pilot:
        raise click.ClickException("PILOT_MODE is on: this command is part of the full pipeline. Use `seller pilot ...`.")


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
    _not_pilot(settings)
    for line in sequences.tick(settings, conn, sequences.load(), datetime.now(UTC)):
        click.echo(line)


@main.command("worker")
def worker_cmd() -> None:
    """Move every lead and client one step on: reports, client setup, shortlists, sends, questions (run every 15 minutes)."""
    settings, conn = _ctx()
    _not_pilot(settings)
    lock = settings.data / "worker.lock"
    # A run can take hours (sending applications); the next scheduled one leaves it alone. A lock older than 8 hours is stale.
    if lock.exists() and time.time() - lock.stat().st_mtime < 8 * 3600:
        click.echo("another worker run is going on")
        return
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(str(os.getpid()))
    try:
        for line in worker.run_all(settings, conn, Batch(settings)):
            click.echo(line)
    finally:
        lock.unlink(missing_ok=True)


@main.command("digest")
def digest_cmd() -> None:
    """Email the operator the weekly health digest."""
    settings, conn = _ctx()
    digest.send(settings, conn)
    click.echo(f"sent to {settings.operator_email}")


@main.group()
def person() -> None:
    """Anyone in the database."""


@person.command("reset")
@click.argument("email")
def person_reset(email: str) -> None:
    """Let the worker try again for someone it stopped after 3 failures."""
    _, conn = _ctx()
    conn.execute("UPDATE people SET failures = 0 WHERE id = ?", (_person(conn, email)["id"],))
    conn.commit()
    click.echo("reset")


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
    """Add a partner contact. `seller outreach` starts their two cold emails, a few partners a day, through the cold
    mailbox. Only add people whose role makes the email relevant (career-center staff, club officers, coaches)."""
    _, conn = _ctx()
    added = _add_partner(conn, email, name, org)
    click.echo("added; outreach starts at the next `seller outreach`" if added else "already in the database: left alone")


@partner.command("import")
@click.argument("path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
def partner_import(path: Path) -> None:
    """Add partners from a CSV with the columns email, name, org (a list you built by hand from public staff pages)."""
    _, conn = _ctx()
    with path.open(newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    added = sum(_add_partner(conn, r.get("email", ""), r.get("name", ""), r.get("org", "")) for r in rows if r.get("email"))
    click.echo(f"{added} added, {len(rows) - added} skipped (known already or no email)")


def _add_partner(conn, email: str, name: str, org: str) -> bool:
    if store.person(conn, email) is not None:
        return False
    store.upsert_person(conn, email, name=name, kind="partner", source="partner", note=org, contact_basis="business_contact")
    return True


@main.command()
@click.option("--no-digest", is_flag=True, help="Collect and draft, but do not email the engagement list.")
def outreach(no_digest: bool) -> None:
    """Daily: find prospects in HN's "Who wants to be hired?" thread, start capped cold sequences for prospects and partners,
    find threads worth answering and email you Claude-drafted replies to post by hand."""
    settings, conn = _ctx()
    _not_pilot(settings)
    steps = [
        lambda: prospects.collect(settings, conn),
        lambda: prospects.enroll_waiting(settings, conn),
        lambda: engage.collect(settings, conn),
        lambda: engage.draft(settings, conn),
    ]
    if not no_digest:
        steps.append(lambda: [engage.send_digest(settings, conn)])
    for step in steps:
        for line in step():
            click.echo(line)
    click.echo(f"cold emails today: {emailer.cold_sent_today(conn)}/{settings.cold_daily_cap} (the rest go at the next ticks)")


@main.group("prospects")
def prospects_group() -> None:
    """People found for cold outreach."""


@prospects_group.command("list")
def prospects_list() -> None:
    _, conn = _ctx()
    rows = conn.execute(
        "SELECT p.email, p.location, p.note, p.kind, p.unsubscribed_at, e.next_step, e.done_at FROM people p LEFT JOIN enrollments e "
        "ON e.person_id = p.id AND e.sequence = 'cold_prospect' WHERE p.source = 'hn' ORDER BY p.created_at"
    ).fetchall()
    for r in rows:
        state = "unsubscribed" if r["unsubscribed_at"] else r["kind"] if r["kind"] != "prospect" else (
            "waiting" if r["next_step"] is None else f"{r['next_step']}/2 sent" + (" (done)" if r["done_at"] else ""))
        click.echo(f"{r['email']:<35} {state:<16} {r['location'][:30]:<30} {r['note']}")
    click.echo(f"{len(rows)} from HN")


@main.command("content")
@click.option("--out", type=click.Path(path_type=Path), default=None)
@click.option("--offset", default=None, type=int, help="Topic rotation. Left out, it follows the week of the year.")
@click.option("--queue", is_flag=True, help="Also queue them in Buffer (needs BUFFER_API_KEY). Off unless asked.")
def content_cmd(out: Path | None, offset: int | None, queue: bool) -> None:
    """Draft next week's posts to a CSV for you to post or schedule yourself."""
    settings, conn = _ctx()
    today = date.today()
    rows = content.week(conn, today, offset if offset is not None else 2 * today.isocalendar().week)
    path = content.write(rows, out or settings.data / "content" / f"week-{today.isoformat()}.csv")
    click.echo(f"{len(rows)} drafts: {path}")
    if queue:
        ids = buffer.queue(settings, rows)
        click.echo(f"{len(ids)} posts queued in Buffer")


@main.group("pilot")
def pilot_group() -> None:
    """Email-only pilot: outreach, reply, form and payment, summary. Needs PILOT_MODE=1."""


def _pilot_ctx():
    settings, conn = _ctx()
    if not settings.pilot:
        raise click.ClickException("set PILOT_MODE=1 in .env first")
    return settings, conn


@pilot_group.command("daily")
def pilot_daily() -> None:
    """Find new HN prospects and send today's first emails (at most PILOT_DAILY). Schedule it once a day."""
    settings, conn = _pilot_ctx()
    for line in pilot.daily(settings, conn):
        click.echo(line)


@pilot_group.command("offer")
@click.argument("email")
def pilot_offer(email: str) -> None:
    """Someone replied yes: email them the form and the payment links."""
    settings, conn = _pilot_ctx()
    try:
        pilot.offer(settings, conn, email)
    except ValueError as error:
        raise click.ClickException(str(error)) from error
    click.echo(f"form and payment links sent to {email}")


@pilot_group.command("form")
def pilot_form() -> None:
    """Print the Tally form to build, question by question (docs/tally-form.md)."""
    settings, _ = _ctx()
    click.echo(tally.markdown(settings.brand), nl=False)


@pilot_group.command("apply")
@click.argument("email")
@click.argument("resume", required=False, type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--tally", "tally_csv", type=click.Path(exists=True, dir_okay=False, path_type=Path), default=None,
              help="The Tally CSV export: goals, places, plan, skips and every answer are read from their submission.")
@click.option("--goals", default="", help="The roles they want (read from --tally when given).")
@click.option("--places", default="", help="Places, comma separated (read from --tally when given).")
@click.option("--count", default=0, help="Applications they paid for (read from --tally, else 50).")
@click.option("--answer", "answers", multiple=True, help="name=value, e.g. work_authorization=US citizen. Repeat it. Adds to --tally.")
@click.option("--skip", default="", help="Companies to leave out, comma separated. Adds to --tally.")
@click.option("--summary/--no-summary", default=True, help="Email them the summary when done (default).")
def pilot_apply(email: str, resume: Path | None, tally_csv: Path | None, goals: str, places: str, count: int,
                answers: tuple[str, ...], skip: str, summary: bool) -> None:
    """A paid client: set up, search, apply to the best-fitting jobs, and email the summary. Takes hours.

    Usual use: seller pilot apply ana@gmail.com --tally Downloads\\submissions.csv"""
    settings, conn = _pilot_ctx()
    pairs, skips = list(answers), [s for s in skip.split(",") if s.strip()]
    try:
        if tally_csv:
            intake = tally.read(tally_csv, email)
            goals, places = goals or intake.goals, places or intake.places
            count = count or intake.count
            pairs, skips = intake.answers + pairs, intake.skip + skips
            if intake.name and store.person(conn, email) is None:
                store.upsert_person(conn, email, name=intake.name, source="reply")
            resume = resume or tally.download_resume(intake, settings.clients_dir / "resumes")
        if not resume or not goals:
            raise click.ClickException("give RESUME and --goals, or --tally with their submission")
        done = pilot.apply_for(settings, conn, Batch(settings), email, resume.resolve(), goals, places, count or 50, pairs, skips)
    except (BatchError, ValueError) as error:
        raise click.ClickException(str(error)) from error
    count = count or 50
    click.echo(f"{done['picked']} jobs tried, {done['sent']} confirmed sent in total. Folder: {done['home']}")
    for line in done["stopped"]:
        click.echo(f"  not sent: {line}")
    if summary and done["sent"]:
        pilot.summary(settings, conn, email, done["home"], count)
        click.echo(f"summary emailed to {email}")
    if done["sent"] < count:
        click.echo(f"{count - done['sent']} left: run this again later (new postings) after answering what stopped.")


@pilot_group.command("summary")
@click.argument("email")
@click.argument("aihawk_home", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--bought", default=0, help="Applications they paid for (50 or 150), shown as used of bought.")
def pilot_summary(email: str, aihawk_home: Path, bought: int) -> None:
    """Email the client every confirmed application from their applier folder."""
    settings, conn = _pilot_ctx()
    try:
        count = pilot.summary(settings, conn, email, aihawk_home, bought)
    except ValueError as error:
        raise click.ClickException(str(error)) from error
    click.echo(f"summary of {count} applications sent to {email}")


@pilot_group.command("unsubscribe")
@click.argument("email")
def pilot_unsubscribe(email: str) -> None:
    """They replied "unsubscribe": never email them again."""
    _, conn = _pilot_ctx()
    pilot.unsubscribe(conn, email)
    click.echo(f"{email} unsubscribed")


@pilot_group.command("list")
def pilot_list() -> None:
    """Everyone in the pilot and where they stand."""
    _, conn = _pilot_ctx()
    rows = conn.execute(
        "SELECT p.email, p.kind, p.unsubscribed_at, p.location, (SELECT GROUP_CONCAT(template) FROM emails e WHERE e.person_id = p.id) AS sent "
        "FROM people p WHERE p.kind IN ('prospect', 'lead', 'client') ORDER BY p.created_at"
    ).fetchall()
    for r in rows:
        state = "unsubscribed" if r["unsubscribed_at"] else {"prospect": "found", "lead": "offer sent", "client": "client"}[r["kind"]]
        if r["kind"] == "prospect" and r["sent"]:
            state = "emailed"
        click.echo(f"{r['email']:<35} {state:<13} {(r['location'] or '')[:30]}")
    click.echo(f"{len(rows)} people")


@main.command()
def stats() -> None:
    _, conn = _ctx()
    record = sequences.track_record(conn)
    leads = conn.execute("SELECT COUNT(*) FROM people WHERE kind = 'lead'").fetchone()[0]
    reports = conn.execute("SELECT COUNT(*) FROM people WHERE report_sent_at IS NOT NULL").fetchone()[0]
    click.echo(f"leads {leads}, reports sent {reports}, clients {record['clients']}, confirmed sends {record['sends']}, "
               f"interviews {record['interviews']} ({record['per_100']} per 100)")
