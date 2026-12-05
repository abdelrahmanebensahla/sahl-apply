"""The public site: landing page with the free report form, intake for paying clients, unsubscribe, Stripe webhook.

Run: uvicorn seller.web:app --port 8000 (behind HTTPS in production)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
import re
import secrets
from pathlib import Path

from fastapi import FastAPI, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.datastructures import UploadFile as StarletteUpload

from seller import config, emailer, ledger, sequences, stripe_hooks
from seller import db as store

MAX_CV_BYTES = 5 * 1024 * 1024
CV_TYPES = {".pdf", ".docx", ".txt", ".md"}
REFERRAL = re.compile(r"^[A-Z0-9]{3,16}$")

AUTHORIZATION_TEXT = (
    "I authorize {brand} to submit job applications in my name, only to jobs I have approved, using only the information "
    "I have given in this form and my resume. I confirm that information is true. {brand} will not add skills, numbers, "
    "employers or statements I did not give; where a form asks something I have not answered, it will ask me first. "
    "I understand employers may reject applications for any reason and that no interview or job is promised."
)

INTAKE_FIELDS = (
    ("full_name", "Full name", True), ("phone", "Phone", True), ("city", "City, state", True),
    ("target_titles", "Job titles you want (comma separated)", True), ("locations", "Where you'd work (cities, or remote)", True),
    ("salary_floor", "Lowest salary you'd accept (USD)", False), ("exclude_companies", "Companies to never apply to", False),
    ("work_authorization", "Countries where you can work without sponsorship", True),
    ("needs_sponsorship", "Do you need visa sponsorship now or later? (yes / no)", True), ("start_date", "Earliest start date", True),
    ("linkedin_url", "LinkedIn URL", False), ("github_or_portfolio", "GitHub or portfolio URL", False),
    ("eeo", "Demographic questions (leave blank to always decline to self-identify)", False),
    ("anything_else", "Anything a form might ask that your resume doesn't say", False),
)


def create_app(settings: config.Settings | None = None) -> FastAPI:
    settings = settings or config.load()
    app = FastAPI(title=settings.brand, docs_url=None, redoc_url=None)
    seqs = sequences.load()

    def conn():
        return store.connect(settings.db_path)

    def save_cv(person_id: int, suffix: str, body: bytes) -> Path:
        folder = settings.data / "cvs"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{person_id}-{secrets.token_hex(4)}{suffix}"
        path.write_bytes(body)
        return path

    def page(name: str, **context: object) -> HTMLResponse:
        html = emailer.env.get_template(f"web/{name}.html").render(brand=settings.brand, links=settings.links, **context)
        return HTMLResponse(html)

    @app.get("/", response_class=HTMLResponse)
    def landing(request: Request) -> HTMLResponse:
        return page("landing", referral=request.cookies.get("ref", ""), stats=sequences.track_record(conn()),
                    src=request.query_params.get("src", "")[:20])

    @app.get("/r/{code}")
    def referral(code: str) -> RedirectResponse:
        response = RedirectResponse("/", status_code=303)
        if REFERRAL.match(code.upper()):
            response.set_cookie("ref", code.upper(), max_age=60 * 60 * 24 * 60, httponly=True, samesite="lax")
        return response

    @app.post("/report", response_class=HTMLResponse)
    async def request_report(
        request: Request, email: str = Form(...), name: str = Form(""), target_role: str = Form(...), location: str = Form(""),
        source: str = Form(""), consent: str = Form(""), referral: str = Form(""), website: str = Form(""), cv: UploadFile | None = None,
    ) -> HTMLResponse:
        if website:  # honeypot: people never see this field
            return page("thanks")
        if cv is None or not cv.filename or Path(cv.filename).suffix.lower() not in CV_TYPES:
            raise HTTPException(400, "Attach your resume as PDF, DOCX or TXT.")
        body = await cv.read(MAX_CV_BYTES + 1)
        if len(body) > MAX_CV_BYTES:
            raise HTTPException(400, "Resume over 5 MB.")
        db = conn()
        code = (referral or request.cookies.get("ref", "")).upper()
        person = store.upsert_person(
            db, email, name=name.strip(), target_role=target_role.strip(), location=location.strip(), source=source or "landing",
            referred_by=code if REFERRAL.match(code) else "",
            **({"consent_marketing": 1, "consent_at": store.now()} if consent else {}),
        )
        # A prospect we wrote to cold is now a lead who asked: the cold sequence ends at the next tick.
        db.execute("UPDATE people SET kind = 'lead' WHERE id = ? AND kind = 'prospect'", (person["id"],))
        path = save_cv(person["id"], Path(cv.filename).suffix.lower(), body)
        db.execute("UPDATE people SET cv_path = ? WHERE id = ?", (str(path), person["id"]))
        store.log(db, "report_requested", person["id"], target_role)
        db.commit()
        emailer.send(settings, db, store.person_by_id(db, person["id"]), "report_received", marketing=False)
        return page("thanks")

    @app.get("/report/{token}", response_class=HTMLResponse)
    def report(token: str) -> HTMLResponse:
        person = store.person_by_token(conn(), token)
        if not person or not person["report_path"] or not Path(person["report_path"]).is_file():
            raise HTTPException(404)
        return HTMLResponse(Path(person["report_path"]).read_text(encoding="utf-8"))

    @app.get("/unsubscribe/{token}", response_class=HTMLResponse)
    def unsubscribe_page(token: str) -> HTMLResponse:
        return unsubscribe(token)

    @app.post("/unsubscribe/{token}", response_class=HTMLResponse)
    def unsubscribe(token: str) -> HTMLResponse:
        db = conn()
        person = store.person_by_token(db, token)
        if person:
            db.execute("UPDATE people SET unsubscribed_at = COALESCE(unsubscribed_at, ?) WHERE id = ?", (store.now(), person["id"]))
            store.log(db, "unsubscribed", person["id"])
            db.commit()
        return page("unsubscribed")

    @app.get("/intake/{token}", response_class=HTMLResponse)
    def intake_form(token: str) -> HTMLResponse:
        person = store.person_by_token(conn(), token)
        if not person or person["kind"] != "client":
            raise HTTPException(404)
        return page("intake", person=person, fields=INTAKE_FIELDS, authorization=AUTHORIZATION_TEXT.format(brand=settings.brand))

    @app.post("/intake/{token}", response_class=HTMLResponse)
    async def intake_submit(token: str, request: Request) -> HTMLResponse:
        db = conn()
        person = store.person_by_token(db, token)
        if not person or person["kind"] != "client":
            raise HTTPException(404)
        form = await request.form()
        if form.get("authorize") != "yes":
            raise HTTPException(400, "Tick the authorization to continue.")
        answers = {key: str(form.get(key, "")).strip() for key, _, _ in INTAKE_FIELDS}
        missing = [label for key, label, required in INTAKE_FIELDS if required and not answers[key]]
        if missing:
            raise HTTPException(400, "Missing: " + "; ".join(missing))
        answers["eeo"] = answers["eeo"] or "decline to self-identify"
        upload = form.get("cv")
        if not person["cv_path"]:
            if not isinstance(upload, StarletteUpload) or not upload.filename or Path(upload.filename).suffix.lower() not in CV_TYPES:
                raise HTTPException(400, "Attach your resume as PDF, DOCX or TXT.")
            body = await upload.read(MAX_CV_BYTES + 1)
            if len(body) > MAX_CV_BYTES:
                raise HTTPException(400, "Resume over 5 MB.")
            db.execute("UPDATE people SET cv_path = ? WHERE id = ?", (str(save_cv(person["id"], Path(upload.filename).suffix.lower(), body)), person["id"]))
        db.execute(
            "INSERT OR REPLACE INTO intake (person_id, answers, authorized_at, authorization_text, ip) VALUES (?, ?, ?, ?, ?)",
            (person["id"], json.dumps(answers), store.now(), AUTHORIZATION_TEXT.format(brand=settings.brand),
             request.client.host if request.client else ""),
        )
        db.execute("UPDATE people SET intake_done_at = ? WHERE id = ?", (store.now(), person["id"]))
        store.log(db, "intake_done", person["id"])
        db.commit()
        return page("intake_done")

    def shortlist_row(token: str):
        db = conn()
        row = db.execute("SELECT * FROM shortlists WHERE token = ?", (token,)).fetchone()
        if row is None:
            raise HTTPException(404)
        return db, row

    @app.get("/shortlist/{token}", response_class=HTMLResponse)
    def shortlist(token: str) -> HTMLResponse:
        db, row = shortlist_row(token)
        items = db.execute("SELECT * FROM shortlist_items WHERE shortlist_id = ? ORDER BY score DESC", (row["id"],)).fetchall()
        deadline = (datetime.fromisoformat(row["created_at"]) + timedelta(hours=settings.auto_approve_hours)).strftime("%b %d, %H:%M UTC")
        return page("shortlist", items=items, approved=bool(row["approved_at"]), by=row["approved_by"], deadline=deadline)

    @app.post("/shortlist/{token}", response_class=HTMLResponse)
    async def shortlist_approve(token: str, request: Request) -> HTMLResponse:
        db, row = shortlist_row(token)
        if row["approved_at"]:
            return page("done", heading="Already approved", text="This list was approved already. Applications are going out.")
        keep = set((await request.form()).getlist("keep"))
        db.execute("UPDATE shortlist_items SET approved = CASE WHEN job_id IN (%s) THEN 1 ELSE 0 END WHERE shortlist_id = ?"
                   % ",".join("?" * len(keep)) if keep else "UPDATE shortlist_items SET approved = 0 WHERE shortlist_id = ?",
                   (*keep, row["id"]))
        db.execute("UPDATE shortlists SET approved_at = ?, approved_by = 'client' WHERE id = ?", (store.now(), row["id"]))
        store.log(db, "shortlist_approved", row["person_id"], f"client:{len(keep)}")
        db.commit()
        return page("done", heading=f"{len(keep)} jobs approved", text="Applications go out over the next day. You'll see them in your weekly report.")

    def client_by_token(db, token: str):
        person = store.person_by_token(db, token)
        if not person or person["kind"] != "client":
            raise HTTPException(404)
        return person

    @app.get("/questions/{token}", response_class=HTMLResponse)
    def questions(token: str) -> HTMLResponse:
        db = conn()
        person = client_by_token(db, token)
        rows = db.execute("SELECT * FROM questions WHERE person_id = ? AND answered_at IS NULL ORDER BY id", (person["id"],)).fetchall()
        if not rows:
            return page("done", heading="Nothing to answer", text="There are no questions waiting for you right now.")
        return page("questions", questions=rows)

    @app.post("/questions/{token}", response_class=HTMLResponse)
    async def questions_answer(token: str, request: Request) -> HTMLResponse:
        db = conn()
        person = client_by_token(db, token)
        form = await request.form()
        answered = 0
        for row in db.execute("SELECT * FROM questions WHERE person_id = ? AND answered_at IS NULL", (person["id"],)).fetchall():
            text = str(form.get(f"q{row['id']}", "")).strip()[:1000]
            if text:
                db.execute("UPDATE questions SET answer = ?, answered_at = ? WHERE id = ?", (text, store.now(), row["id"]))
                answered += 1
        db.commit()
        return page("done", heading="Thanks", text=f"{answered} answer{'s' if answered != 1 else ''} saved. Those applications go out with the next run.")

    @app.get("/interview/{token}", response_class=HTMLResponse)
    def interview_page(token: str) -> HTMLResponse:
        client_by_token(conn(), token)
        return page("interview")

    @app.post("/interview/{token}", response_class=HTMLResponse)
    def interview_record(token: str, company: str = Form(...)) -> HTMLResponse:
        db = conn()
        person = client_by_token(db, token)
        ledger.interview(settings, db, person, company.strip()[:120])
        return page("done", heading="Recorded, and congrats", text="Good luck in the interview.")

    @app.post("/stripe/webhook")
    async def stripe_webhook(request: Request, stripe_signature: str = Header("")) -> JSONResponse:
        payload = await request.body()
        try:
            event = stripe_hooks.verify(payload, stripe_signature, settings.stripe_secret)
        except stripe_hooks.BadSignature as error:
            raise HTTPException(400, str(error)) from error
        paid = stripe_hooks.paid_checkout(event)
        if paid:
            db = conn()
            ledger.record_purchase(settings, db, *paid)
            sequences.tick(settings, db, seqs, datetime.now(UTC))  # the welcome email goes at once
        return JSONResponse({"ok": True})

    @app.get("/admin/stats")
    def admin_stats(token: str = "") -> JSONResponse:
        if not settings.admin_token or not secrets.compare_digest(token, settings.admin_token):
            raise HTTPException(404)
        db = conn()
        count = lambda sql: db.execute(sql).fetchone()[0]  # noqa: E731
        return JSONResponse({
            "leads": count("SELECT COUNT(*) FROM people WHERE kind = 'lead'"),
            "opted_in": count("SELECT COUNT(*) FROM people WHERE consent_marketing = 1 AND unsubscribed_at IS NULL"),
            "reports_waiting": count("SELECT COUNT(*) FROM people WHERE cv_path IS NOT NULL AND report_sent_at IS NULL AND kind = 'lead'"),
            **sequences.track_record(db),
        })

    return app


app = create_app()
