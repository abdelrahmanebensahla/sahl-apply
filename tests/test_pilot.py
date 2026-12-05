import json

import pytest
from click.testing import CliRunner

from seller import cli, config, emailer, pilot
from seller import db as store
from tests_helpers import HIRED, http  # noqa: F401


def pilot_settings(settings, **extra):
    return settings.__class__(**{**settings.__dict__, "pilot": True, "cold_daily_cap": 2, "form_url": "https://tally.so/r/x",
                                 "sender_name": "Abdel", "prospect_feeds": ("https://feed/hired",), **extra})


def test_pilot_env_fills_gmail(monkeypatch, tmp_path):
    for key, value in {"PILOT_MODE": "1", "GMAIL_ADDRESS": "abdel.apply@gmail.com", "GMAIL_APP_PASSWORD": "abcd efgh ijkl mnop",
                       "SENDER_NAME": "Abdel", "FORM_URL": "https://f"}.items():
        monkeypatch.setenv(key, value)
    s = config.load(tmp_path / "none.env")
    assert s.pilot and s.cold_smtp_host == "smtp.gmail.com" and s.cold_smtp_password == "abcdefghijklmnop"
    assert s.cold_from_email == "Abdel <abdel.apply@gmail.com>" and s.cold_daily_cap == 10


def test_daily_sends_one_email_each_within_the_cap(settings, conn):
    s = pilot_settings(settings)
    feed = http({"https://feed/hired": json.dumps(HIRED)})
    for i in range(3):
        store.upsert_person(conn, f"p{i}@x.com", kind="prospect", source="hn", contact_basis="public_listing")
    lines = pilot.daily(s, conn, feed)
    assert sum(line.startswith("emailed") for line in lines) == 2 and lines[-1] == "2 sent today, 3 prospects waiting for the next days"
    assert pilot.daily(s, conn, feed)[-1] == "0 sent today, 3 prospects waiting for the next days"
    body = next((s.data / "outbox").glob("*pilot_intro.html")).read_text()
    assert 'Reply "unsubscribe"' in body and "1 Test St" in body and "advertisement" in body and "/unsubscribe/" not in body


def test_offer_summary_and_unsubscribe(settings, conn, aihawk_home):
    s = pilot_settings(settings, resend_key="re_live")  # even with a Resend key, the pilot sends through Gmail (outbox here)
    store.upsert_person(conn, "p@x.com", kind="prospect", source="hn", contact_basis="public_listing")
    pilot.offer(s, conn, "p@x.com")
    person = store.person(conn, "p@x.com")
    assert person["kind"] == "lead"
    offer = next((s.data / "outbox").glob("*pilot_offer.html")).read_text()
    assert "https://tally.so/r/x" in offer and "https://pay/p" in offer
    assert pilot.summary(s, conn, "p@x.com", aihawk_home, bought=50) == 2
    summary = next((s.data / "outbox").glob("*pilot_summary.html")).read_text()
    assert "Acme" in summary and "Zeta" in summary and "Gamma" not in summary and "2 of your 50" in summary
    assert conn.execute("SELECT COUNT(*) FROM emails WHERE channel = 'cold'").fetchone()[0] == 0  # replies don't use the daily cap
    pilot.unsubscribe(conn, "p@x.com")
    with pytest.raises(ValueError):
        pilot.offer(s, conn, "p@x.com")
    with pytest.raises(emailer.Unsubscribed):
        emailer.send(s, conn, store.person(conn, "p@x.com"), "pilot_intro", True, cold=True, sender="", form_url="")


def test_full_pipeline_commands_refuse_in_pilot(settings, monkeypatch):
    monkeypatch.setattr(cli.config, "load", lambda: pilot_settings(settings))
    result = CliRunner().invoke(cli.main, ["worker"])
    assert result.exit_code != 0 and "PILOT_MODE" in result.output


def test_apply_for_picks_fitting_jobs_and_skips_what_was_sent(settings, conn, aihawk_home, tmp_path):
    s = pilot_settings(settings)
    person = store.upsert_person(conn, "c@x.com", source="reply")
    conn.execute("UPDATE people SET aihawk_home = ? WHERE id = ?", (str(aihawk_home), person["id"]))
    conn.commit()
    calls = []

    def run(home, *args):
        calls.append(args)
        if args[0] == "apply":
            return {"results": [{"id": j, "company": j, "status": "blocked", "reason": "asks salary"} for j in args[1:]]}
        return {"ok": True}

    resume = tmp_path / "cv.pdf"
    resume.write_bytes(b"%PDF")
    done = pilot.apply_for(s, conn, run, "c@x.com", resume, "Data analyst", "NJ", 50, ["work_authorization=US citizen"], ["delta"])
    assert calls[0][:2] == ("setup", "--resume") and "work_authorization=US citizen" in calls[0]
    assert calls[1] == ("search",)
    # Acme already got an application (one per company), Beta has a blocker, Delta scores too low: only Gamma is left
    assert calls[2] == ("apply", "j4")
    assert done["sent"] == 2 and done["stopped"] == ["j4: asks salary"]
    assert store.person(conn, "c@x.com")["kind"] == "client"
    again = pilot.apply_for(s, conn, run, "c@x.com", resume, "Data analyst", "NJ", 50, [], ["Gamma"])
    assert again["picked"] == 0 and calls[-1] == ("search",)
