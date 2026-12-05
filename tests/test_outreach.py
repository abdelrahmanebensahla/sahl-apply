import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
from click.testing import CliRunner
from fastapi.testclient import TestClient

from seller import cli, emailer, engage, feeds, prospects, sequences, web
from seller import db as store

HIRED = {
    "version": "https://jsonfeed.org/version/1.1",
    "items": [
        {"id": "c1", "url": "https://news.ycombinator.com/item?id=1", "author": {"name": "ana"},
         "content_html": "<p>Location: Newark, NJ<p>Remote: yes<p>Recent grad (class of 2026), looking for my first full-time role in data."
                         "<p>Email: ana.k [at] gmail [dot] com"},
        {"id": "c2", "url": "https://news.ycombinator.com/item?id=2", "author": {"name": "bo"},
         "content_html": "<p>Location: Berlin, Germany<p>Junior developer<p>Email: bo@web.de"},
        {"id": "c3", "url": "https://news.ycombinator.com/item?id=3", "author": {"name": "cy"},
         "content_html": "<p>Location: Austin, TX<p>Senior engineer, 12 years<p>Email: cy@x.io"},
        {"id": "c4", "url": "https://news.ycombinator.com/item?id=4", "author": {"name": "di"},
         "content_html": "<p>Location: Seattle, WA<p>Entry-level, bootcamp grad<p>Email: in profile"},
        {"id": "c5", "url": "https://news.ycombinator.com/item?id=5", "author": {"name": "ed"},
         "content_html": "<p>Location: Chicago, IL<p>New grad SWE<p>Email: ed@known.com"},
    ],
}
RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>No callbacks after 300 applications as a new grad</title><link>https://reddit.com/r/x/1</link>
<description>&lt;p&gt;Entry-level, class of 2026, ghosted everywhere. What am I doing wrong?&lt;/p&gt;</description>
<guid>r1</guid><author>u1</author></item>
<item><title>Best mechanical keyboard?</title><link>https://reddit.com/r/x/2</link><description>switches</description><guid>r2</guid></item>
</channel></rss>"""


def http(routes: dict[str, str]) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        for prefix, body in routes.items():
            if str(request.url).startswith(prefix):
                return httpx.Response(200, text=body)
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_feeds_parse_json_and_rss():
    items = feeds.parse(json.dumps(HIRED))
    assert items[0].author == "ana" and "Location: Newark, NJ" in items[0].text.splitlines()
    rss = feeds.parse(RSS)
    assert rss[0].url == "https://reddit.com/r/x/1" and "ghosted" in rss[0].text and rss[0].id == "r1"


def test_email_deobfuscation():
    assert prospects.emails("mail: ana.k [at] gmail [dot] com") == ["ana.k@gmail.com"]
    assert prospects.emails("reach me at jo (at) mit (dot) edu or jo@mit.edu") == ["jo@mit.edu"]
    assert prospects.emails("x@example.com") == []


def test_collect_keeps_only_early_career_us_posts_with_email(settings, conn):
    store.upsert_person(conn, "ed@known.com", name="Ed", source="landing")
    s = settings.__class__(**{**settings.__dict__, "prospect_feeds": ("https://feed/hired",)})
    lines = prospects.collect(s, conn, http({"https://feed/hired": json.dumps(HIRED)}))
    assert lines == ["prospect: ana.k@gmail.com (Newark, NJ)"]
    ana = store.person(conn, "ana.k@gmail.com")
    assert ana["kind"] == "prospect" and ana["contact_basis"] == "public_listing" and not ana["consent_marketing"]
    assert store.person(conn, "ed@known.com")["kind"] == "lead"  # someone known is never turned into a prospect
    outcomes = dict(conn.execute("SELECT id, outcome FROM feed_items").fetchall())
    assert outcomes == {"c1": "prospect", "c2": "not a US location", "c3": "not early-career", "c4": "no email", "c5": "already known"}
    assert prospects.collect(s, conn, http({"https://feed/hired": json.dumps(HIRED)})) == []  # each post judged once


def test_cold_sequence_caps_goes_to_outbox_and_ends_when_they_ask_for_a_report(settings, conn):
    s = settings.__class__(**{**settings.__dict__, "cold_daily_cap": 4})
    for i in range(6):
        store.upsert_person(conn, f"p{i}@x.com", kind="prospect", source="hn", contact_basis="public_listing")
    store.upsert_person(conn, "org@uni.edu", name="Kim", kind="partner", note="Uni Career Center", contact_basis="business_contact")
    started = prospects.enroll_waiting(s, conn)
    assert len([line for line in started if "cold_prospect" in line]) == 2 and len([line for line in started if "partner" in line]) == 1
    assert prospects.enroll_waiting(s, conn) == []  # today's share is used
    now = datetime.now(UTC)
    lines = sequences.tick(s, conn, sequences.load(), now)
    assert sum(": sent " in line for line in lines) == 3
    assert conn.execute("SELECT COUNT(*) FROM emails WHERE channel = 'cold'").fetchone()[0] == 3
    outbox = sorted((s.data / "outbox").iterdir())
    body = outbox[0].read_text()
    assert "Hacker News" in body or "your role" in body
    # one cold email per person per tick: a follow-up already due waits for a later tick, and the cap holds
    conn.execute("UPDATE enrollments SET started_at = ?", ((now - timedelta(days=5)).isoformat(),))
    conn.commit()
    lines = sequences.tick(s, conn, sequences.load(), now)
    assert sum(": sent " in line for line in lines) == 1 and any("cap" in line for line in lines)
    # a prospect who asks for the report becomes a lead and the cold sequence stops
    late = store.person(conn, "p5@x.com")
    sequences.enroll(conn, late["id"], "cold_prospect")
    client = TestClient(web.create_app(s))
    client.post("/report", data={"email": "p5@x.com", "target_role": "Analyst"}, files={"cv": ("cv.pdf", b"%PDF", "application/pdf")})
    assert store.person(conn, "p5@x.com")["kind"] == "lead"
    lines = sequences.tick(s, conn, sequences.load(), now + timedelta(days=1))
    assert "p5@x.com: cold_prospect ended (exit condition)" in lines


def test_cold_mail_never_uses_resend(settings, conn, monkeypatch):
    s = settings.__class__(**{**settings.__dict__, "resend_key": "re_live"})
    monkeypatch.setattr(emailer.httpx, "post", lambda *a, **k: (_ for _ in ()).throw(AssertionError("Resend used for cold mail")))
    person = store.upsert_person(conn, "p@x.com", kind="prospect", contact_basis="public_listing")
    assert emailer.send(s, conn, person, "cold_intro", marketing=True, cold=True, **sequences.context(conn, person)).startswith("dry-run")


def test_unsubscribed_prospect_gets_nothing(settings, conn):
    person = store.upsert_person(conn, "p@x.com", kind="prospect", contact_basis="public_listing")
    conn.execute("UPDATE people SET unsubscribed_at = ? WHERE id = ?", (store.now(), person["id"]))
    try:
        emailer.send(settings, conn, store.person(conn, "p@x.com"), "cold_intro", True, cold=True, **sequences.context(conn, person))
        raise AssertionError("sent")
    except emailer.Unsubscribed:
        pass


class FakeClaude:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.calls.append(kwargs)
        stop, text = self.replies.pop(0)
        return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text=text)] if text else [])


def test_engage_collects_drafts_and_digests(settings, conn):
    s = settings.__class__(**{**settings.__dict__, "monitor_feeds": ("https://www.reddit.com/r/x/.rss",),
                                "anthropic_key": "sk-test", "operator_email": "me@x.com"})
    assert engage.collect(s, conn, http({"https://www.reddit.com/": RSS})) == ["mention (16): https://reddit.com/r/x/1"]
    conn.execute("INSERT INTO mentions (url, source, title, text, score, found_at) VALUES ('u2', 'hn', 't', 'x', 5, ?)", (store.now(),))
    conn.execute("INSERT INTO mentions (url, source, title, text, score, found_at) VALUES ('u3', 'hn', 't', 'x', 4, ?)", (store.now(),))
    claude = FakeClaude([("end_turn", "Cut the list to roles you fit and tailor each resume."), ("end_turn", "SKIP"), ("refusal", "")])
    lines = engage.draft(s, conn, claude)
    assert lines[0].startswith("drafted") and lines[1].startswith("skip") and lines[2].startswith("refused")
    call = claude.calls[0]
    assert call["model"] == "claude-opus-5-5" and call["fallbacks"] == "default" and call["output_config"] == {"effort": "low"}
    assert "server-side-fallback-2026-07-01" in call["betas"]
    assert engage.send_digest(s, conn) == "engagement list sent: 1 threads"
    assert engage.send_digest(s, conn) == "nothing new to engage with"
    sent = next((s.data / "outbox").glob("*engage_digest.html")).read_text()
    assert "tailor each resume" in sent and "reddit.com/r/x/1" in sent


def test_engage_without_key_lists_threads_bare(settings, conn):
    conn.execute("INSERT INTO mentions (url, source, title, text, score, found_at) VALUES ('u', 'hn', 't', 'x', 5, ?)", (store.now(),))
    assert engage.draft(settings, conn) == ["no ANTHROPIC_API_KEY: 1 mentions listed without drafts"]


def test_partner_import_and_outreach_command(settings, conn, tmp_path, monkeypatch):
    monkeypatch.setattr(cli.config, "load", lambda: settings.__class__(**{**settings.__dict__, "prospect_feeds": (), "monitor_feeds": ()}))
    csv_file = tmp_path / "p.csv"
    csv_file.write_text("email,name,org\nkim@uni.edu,Kim Lee,Uni Career Center\n,No Email,X\n", encoding="utf-8")
    runner = CliRunner()
    assert "1 added, 1 skipped" in runner.invoke(cli.main, ["partner", "import", str(csv_file)]).output
    out = runner.invoke(cli.main, ["outreach", "--no-digest"]).output
    assert "partner_outreach started: kim@uni.edu" in out
