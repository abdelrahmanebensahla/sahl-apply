import hashlib
import hmac
import json
import time
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from seller import aihawk_bridge, content, emailer, ledger, report, sequences, stripe_hooks, web
from seller import db as store


def outbox(settings):
    folder = settings.data / "outbox"
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def test_bridge_top_matches_skips_blockers_low_scores_and_repeat_companies(aihawk_home):
    matches = aihawk_bridge.top_matches(aihawk_home)
    assert [m.job_id for m in matches] == ["j1", "j4"]
    assert matches[0].score == 4.8 and matches[0].missing == ("Tableau",)


def test_bridge_counts_only_confirmed_sends(aihawk_home):
    assert [s.company for s in aihawk_bridge.confirmed_sends(aihawk_home)] == ["Acme", "Zeta"]


def test_marketing_needs_consent_and_address(settings, conn):
    lead = store.upsert_person(conn, "a@x.com", name="Ana")
    with pytest.raises(emailer.Unsubscribed):
        emailer.send(settings, conn, lead, "nurture_pilot_offer", marketing=True, **sequences.context(conn, lead))
    emailer.send(settings, conn, lead, "report_received", marketing=False)
    assert len(outbox(settings)) == 1


def test_report_build_and_deliver_starts_nurture_only_with_consent(settings, conn, aihawk_home):
    yes = store.upsert_person(conn, "y@x.com", name="Yas Lee", consent_marketing=1, consent_at=store.now())
    no = store.upsert_person(conn, "n@x.com", name="Noor")
    for person in (yes, no):
        path = report.build(settings, conn, person, aihawk_home)
        assert "Data Analyst" in path.read_text() and "Clerk" not in path.read_text()
        report.deliver(settings, conn, person)
    enrolled = {r["person_id"] for r in conn.execute("SELECT person_id FROM enrollments WHERE sequence = 'lead_nurture'")}
    assert enrolled == {yes["id"]}


def test_nurture_sends_on_schedule_and_stops_on_unsubscribe(settings, conn):
    seqs = sequences.load()
    lead = store.upsert_person(conn, "l@x.com", name="Lu", consent_marketing=1, consent_at=store.now())
    start = datetime(2026, 12, 1, tzinfo=UTC)
    sequences.enroll(conn, lead["id"], "lead_nurture", start.isoformat())
    assert sequences.tick(settings, conn, seqs, start + timedelta(hours=1)) == []
    assert any("nurture_how_it_works" in line for line in sequences.tick(settings, conn, seqs, start + timedelta(hours=49)))
    conn.execute("UPDATE people SET unsubscribed_at = ? WHERE id = ?", (store.now(), lead["id"]))
    conn.commit()
    lines = sequences.tick(settings, conn, seqs, start + timedelta(days=30))
    assert lines == ["l@x.com: lead_nurture ended (exit condition)"]
    assert len(outbox(settings)) == 1


def test_purchase_referral_credits_and_onboarding(settings, conn):
    referrer = ledger.record_purchase(settings, conn, "r@x.com", "Rae", 19900, "cs_1")
    code = referrer["referral_code"]
    store.upsert_person(conn, "f@x.com", name="Fin", referred_by=code)
    friend = ledger.record_purchase(settings, conn, "f@x.com", "Fin", 7900, "cs_2")
    assert ledger.record_purchase(settings, conn, "f@x.com", "Fin", 7900, "cs_2")["id"] == friend["id"]  # idempotent
    assert store.balance(conn, referrer["id"]) == (165, 0)
    assert store.balance(conn, friend["id"]) == (65, 0)
    assert ledger.record_purchase(settings, conn, "z@x.com", "", 1234, "cs_3") is None
    lines = sequences.tick(settings, conn, sequences.load(), datetime.now(UTC))
    assert sum("client_welcome" in line for line in lines) == 2


def test_sync_bills_confirmed_sends_and_triggers_low_balance_and_winback(settings, conn, aihawk_home):
    client = ledger.record_purchase(settings, conn, "c@x.com", "Cy", 6900, "cs_9")
    conn.execute("DELETE FROM packages")
    conn.execute("INSERT INTO packages (person_id, name, sends, price_cents, stripe_session, bought_at) VALUES (?, 'test', 2, 0, 't', ?)",
                 (client["id"], store.now()))
    conn.execute("UPDATE people SET aihawk_home = ? WHERE id = ?", (str(aihawk_home), client["id"]))
    conn.commit()
    new, remaining = ledger.sync(settings, conn, store.person_by_id(conn, client["id"]))
    assert (new, remaining) == (2, 0)
    assert ledger.sync(settings, conn, store.person_by_id(conn, client["id"])) == (0, 0)
    assert conn.execute("SELECT 1 FROM enrollments WHERE sequence = 'winback'").fetchone()


def test_stripe_signature(settings):
    payload = json.dumps({"type": "checkout.session.completed", "data": {"object": {
        "id": "cs_x", "payment_status": "paid", "amount_total": 7900, "customer_details": {"email": "p@x.com", "name": "Pat"}}}}).encode()
    stamp = int(time.time())
    sig = hmac.new(b"whsec_test", f"{stamp}.".encode() + payload, hashlib.sha256).hexdigest()
    event = stripe_hooks.verify(payload, f"t={stamp},v1={sig}", "whsec_test")
    assert stripe_hooks.paid_checkout(event) == ("p@x.com", "Pat", 7900, "cs_x")
    with pytest.raises(stripe_hooks.BadSignature):
        stripe_hooks.verify(payload, f"t={stamp},v1={'0' * 64}", "whsec_test")
    with pytest.raises(stripe_hooks.BadSignature):
        stripe_hooks.verify(payload, f"t={stamp - 1000},v1={sig}", "whsec_test")


def test_web_flow(settings, conn):
    client = TestClient(web.create_app(settings))
    assert "Send me my 25 jobs" in client.get("/").text
    client.get("/r/abc123", follow_redirects=False)
    response = client.post("/report", data={"email": "w@x.com", "name": "Wen", "target_role": "Analyst", "consent": "yes"},
                           files={"cv": ("cv.pdf", b"%PDF-1.4 test", "application/pdf")})
    assert response.status_code == 200
    person = store.person(conn, "w@x.com")
    assert person["consent_marketing"] == 1 and person["cv_path"]
    assert client.post("/report", data={"email": "w@x.com", "target_role": "A"}, files={"cv": ("cv.exe", b"x", "x")}).status_code == 400
    # intake is for clients only
    assert client.get(f"/intake/{person['token']}").status_code == 404
    conn.execute("UPDATE people SET kind = 'client' WHERE id = ?", (person["id"],))
    conn.commit()
    assert "authorize" in client.get(f"/intake/{person['token']}").text
    form = {key: "x" for key, _, _ in web.INTAKE_FIELDS} | {"eeo": "", "authorize": "yes"}
    assert client.post(f"/intake/{person['token']}", data=form).status_code == 200
    saved = json.loads(conn.execute("SELECT answers FROM intake").fetchone()[0])
    assert saved["eeo"] == "decline to self-identify"
    client.get(f"/unsubscribe/{person['token']}")
    assert store.person(conn, "w@x.com")["unsubscribed_at"]
    assert client.get("/admin/stats?token=wrong").status_code == 404
    assert client.get("/admin/stats?token=admintoken").json()["leads"] == 0


def test_content_uses_real_numbers_only(conn, tmp_path):
    rows = content.week(conn, datetime(2026, 12, 7).date())
    assert len(rows) == 4 and not any("Where our pilot stands" in r["text"] for r in rows)
    assert content.write(rows, tmp_path / "w.csv").read_text().startswith("date,channel,text")


def test_every_sequence_template_renders(settings, conn):
    person = store.upsert_person(conn, "t@x.com", name="Tess", consent_marketing=1, consent_at=store.now())
    for seq in sequences.load().values():
        for step in seq.steps:
            emailer.render(settings, step.template, person, step.marketing, **sequences.context(conn, person))
    for name in ("low_balance", "report_received"):
        emailer.render(settings, name, person, False, **sequences.context(conn, person))
    emailer.render(settings, "weekly_report", person, False, sends=[], **sequences.context(conn, person))
