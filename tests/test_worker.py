import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from seller import buffer, content, digest, ledger, web, worker
from seller import db as store


class FakeBatch:
    """Stands in for aihawk-batch: records calls, copies a scored store into the folder, answers like the real one."""

    def __init__(self, template_home: Path, apply_status: str = "submitted", blocked: list | None = None):
        self.template, self.calls, self.apply_status, self.blocked = template_home, [], apply_status, blocked or []

    def __call__(self, home: Path, *args: str) -> dict:
        self.calls.append((home, args))
        if args[0] in ("setup", "search"):
            (home / "data").mkdir(parents=True, exist_ok=True)
            (home / "data" / "jobs.db").write_bytes((self.template / "data" / "jobs.db").read_bytes())
            return {"ok": True}
        if args[0] == "apply":
            ids = list(args[1:])
            rows = [f"2026-12-0{i + 1}T10:00:00,Co{job},Role,sent and confirmed,Thanks,,https://p/{job},,s.png,," for i, job in enumerate(ids)]
            path = home / "applied.csv"
            old = path.read_text(encoding="utf-8") if path.exists() else "When,Company,Role,Status,What the page said,Outreach draft (not sent),Posting,Final address,Screenshot,What was filled,Page text\n"
            if self.apply_status == "submitted":
                path.write_text(old + "\n".join(rows) + "\n", encoding="utf-8")
            return {"ok": True, "unknown": [], "results": [{"id": j, "company": "Co", "title": "Role", "status": self.apply_status, "reason": ""} for j in ids]}
        if args[0] == "blocked":
            return {"ok": True, "jobs": self.blocked}
        return {"ok": True}


def _settings(settings, tmp_path):
    from dataclasses import replace
    return replace(settings, clients_dir=tmp_path / "clients", operator_email="op@x.com", buffer_key="k", buffer_channels=("ch1",))


def test_free_report_runs_end_to_end(settings, conn, aihawk_home, tmp_path):
    s = _settings(settings, tmp_path)
    cv = tmp_path / "cv.pdf"
    cv.write_bytes(b"%PDF")
    lead = store.upsert_person(conn, "l@x.com", name="Lee Park", target_role="Data analyst", consent_marketing=1, consent_at=store.now())
    conn.execute("UPDATE people SET cv_path = ? WHERE id = ?", (str(cv), lead["id"]))
    conn.commit()
    fake = FakeBatch(aihawk_home)
    assert worker.reports(s, conn, fake) == ["l@x.com: report sent"]
    assert [c[1][0] for c in fake.calls] == ["setup", "search"]
    assert "--resume" in fake.calls[0][1] and "email=l@x.com" in fake.calls[0][1]
    assert store.person(conn, "l@x.com")["report_sent_at"]
    assert worker.reports(s, conn, fake) == []  # sent once


def test_failures_stop_after_three(settings, conn, tmp_path):
    s = _settings(settings, tmp_path)
    lead = store.upsert_person(conn, "f@x.com", target_role="x")
    conn.execute("UPDATE people SET cv_path = 'cv.pdf' WHERE id = ?", (lead["id"],))
    conn.commit()

    def broken(home, *args):
        from seller.runner import BatchError
        raise BatchError("no key")

    for _ in range(5):
        worker.reports(s, conn, broken)
    assert store.person(conn, "f@x.com")["failures"] == 3


def _client(settings, conn, tmp_path, amount=7900):
    person = ledger.record_purchase(settings, conn, "c@x.com", "Cam Diaz", amount, f"cs_{amount}")
    cv = tmp_path / "cv.pdf"
    cv.write_bytes(b"%PDF")
    answers = {"target_titles": "Data analyst", "locations": "Newark", "exclude_companies": "Gamma", "phone": "555", "work_authorization": "US",
               "needs_sponsorship": "no", "start_date": "now", "eeo": "decline to self-identify"}
    conn.execute("INSERT INTO intake (person_id, answers, authorized_at, authorization_text) VALUES (?, ?, ?, 'x')", (person["id"], json.dumps(answers), store.now()))
    conn.execute("UPDATE people SET cv_path = ?, intake_done_at = ? WHERE id = ?", (str(cv), store.now(), person["id"]))
    conn.commit()
    return store.person_by_id(conn, person["id"])


def test_client_pipeline_shortlist_timeout_send_and_bill(settings, conn, aihawk_home, tmp_path):
    s = _settings(settings, tmp_path)
    client = _client(s, conn, tmp_path)
    fake = FakeBatch(aihawk_home)
    now = datetime(2026, 12, 7, 9, tzinfo=UTC)
    lines = worker.run_all(s, conn, fake, now)
    assert "c@x.com: folder set up" in lines and any("shortlist of 1 sent" in line for line in lines)  # Gamma excluded, Acme kept
    setup_args = next(c[1] for c in fake.calls if c[1][0] == "setup")
    assert "needs_sponsorship=no" in setup_args and "phone=555" in setup_args
    # nothing sent before approval
    assert not any(c[1][0] == "apply" for c in fake.calls)
    lines = worker.run_all(s, conn, fake, now + timedelta(hours=49))
    assert any("approved by timeout" in line for line in lines) and any("1 applications run" in line for line in lines)
    assert store.balance(conn, client["id"]) == (50, 1)
    # no second shortlist within the week
    assert not any("shortlist of" in line for line in worker.run_all(s, conn, fake, now + timedelta(days=3)))


def test_client_approves_part_of_the_list_on_the_page(settings, conn, aihawk_home, tmp_path):
    s = _settings(settings, tmp_path)
    _client(s, conn, tmp_path)
    fake = FakeBatch(aihawk_home)
    now = datetime(2026, 12, 7, 9, tzinfo=UTC)
    worker.run_all(s, conn, fake, now)
    token = conn.execute("SELECT token FROM shortlists").fetchone()[0]
    page = TestClient(web.create_app(s))
    assert "Approve the ticked jobs" in page.get(f"/shortlist/{token}").text
    assert page.post(f"/shortlist/{token}", data={}).status_code == 200  # unticked everything
    worker.run_all(s, conn, fake, now + timedelta(hours=1))
    assert not any(c[1][0] == "apply" for c in fake.calls)


def test_missing_answers_become_questions_and_retry(settings, conn, aihawk_home, tmp_path):
    s = _settings(settings, tmp_path)
    client = _client(s, conn, tmp_path)
    fake = FakeBatch(aihawk_home, apply_status="blocked", blocked=[{"id": "j1", "company": "Acme", "title": "Data Analyst", "asked": "Willing to relocate?"}])
    now = datetime(2026, 12, 7, 9, tzinfo=UTC)
    worker.run_all(s, conn, fake, now)
    worker.run_all(s, conn, fake, now + timedelta(hours=49))
    q = conn.execute("SELECT * FROM questions").fetchone()
    assert q["asked"] == "Willing to relocate?" and q["emailed_at"]
    page = TestClient(web.create_app(s))
    assert "Willing to relocate?" in page.get(f"/questions/{client['token']}").text
    page.post(f"/questions/{client['token']}", data={f"q{q['id']}": "No, Newark only"})
    fake.apply_status = "submitted"
    lines = worker.run_all(s, conn, fake, now + timedelta(hours=50))
    assert any("1 answered jobs retried" in line for line in lines)
    answer_call = next(c[1] for c in fake.calls if c[1][0] == "answer")
    assert "No, Newark only" in answer_call[2]


def test_interview_page_and_digest(settings, conn, aihawk_home, tmp_path):
    s = _settings(settings, tmp_path)
    client = _client(s, conn, tmp_path)
    page = TestClient(web.create_app(s))
    page.post(f"/interview/{client['token']}", data={"company": "Acme"})
    assert conn.execute("SELECT company FROM interviews").fetchone()[0] == "Acme"
    digest.send(s, conn)
    files = list((s.data / "outbox").glob("*digest*"))
    assert files and "Interviews reported</td><td>1" in files[0].read_text()


def test_buffer_queue(settings, conn, tmp_path):
    s = _settings(settings, tmp_path)
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"data": {"createPost": {"post": {"id": f"p{len(seen)}"}}}})

    rows = content.week(conn, datetime(2026, 12, 7).date())
    ids = buffer.queue(s, rows, httpx.Client(transport=httpx.MockTransport(handler)))
    assert len(ids) == 2  # two texts, one channel
    assert seen[0]["variables"]["input"]["dueAt"].endswith("T14:00:00Z")
