import csv

import httpx
import pytest

from seller import tally


def export(path, **overrides):
    row = {f.title: "" for f in tally.FIELDS}
    row.update({
        "Full name": "Ana Kim", "Email": "ana@x.com", "Phone": "555-0100", "Resume": "cv.pdf https://storage.tally.so/abc/cv.pdf",
        "Which plan did you pay for?": "150 applications ($199)", "Roles you want": "Data analyst", "Where do you want to work?": "NYC, Remote",
        "Companies to skip": "Acme; Initech", "City and state you live in": "Newark, NJ", "Willing to relocate?": "No",
        "Your work status in the US": "F-1 OPT", "Will you now or in the future need visa sponsorship?": "Yes",
        "Minimum yearly salary you'd accept (USD)": "70000", "Earliest start date": "Immediately", "Highest degree": "Bachelor's",
        "School": "Rutgers", "Major": "Statistics", "Graduation month and year": "May 2026",
        "Years of full-time work experience": "0", "Are you 18 or older?": "Yes",
        "Would you agree to a background check if offered a job?": "Yes", "Do you hold an active US security clearance?": "No",
        "Authorization": "true",
    } | overrides)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, ["Submission ID", "Submitted at", *row])
        writer.writeheader()
        writer.writerow({"Submission ID": "s1", "Submitted at": "2026-12-06", **row})
    return path


def test_read_maps_every_answer(tmp_path):
    intake = tally.read(export(tmp_path / "e.csv"), "ANA@x.com")
    assert intake.count == 150 and intake.goals == "Data analyst" and intake.places == "NYC, Remote"
    assert [s.strip() for s in intake.skip] == ["Acme", "Initech"]
    assert intake.resume_url == "https://storage.tally.so/abc/cv.pdf"
    assert "work_authorization=Authorized to work in the US on F-1 OPT" in intake.answers
    assert "needs_sponsorship=Yes" in intake.answers and "salary=70000" in intake.answers and "school=Rutgers" in intake.answers
    assert not any(a.startswith("email=") or a.startswith("gpa=") for a in intake.answers)


def test_read_refuses_missing_required_or_unknown_email(tmp_path):
    with pytest.raises(ValueError, match="Phone"):
        tally.read(export(tmp_path / "e.csv", Phone=""), "ana@x.com")
    with pytest.raises(ValueError, match="no submission"):
        tally.read(export(tmp_path / "f.csv"), "bo@x.com")


def test_download_resume_refuses_a_login_page(tmp_path):
    intake = tally.read(export(tmp_path / "e.csv"), "ana@x.com")
    ok = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"})))
    assert tally.download_resume(intake, tmp_path / "cv", ok).read_bytes() == b"%PDF"
    login = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text="<html>", headers={"content-type": "text/html"})))
    with pytest.raises(ValueError, match="login"):
        tally.download_resume(intake, tmp_path / "cv2", login)


def test_doc_matches_fields():
    from pathlib import Path

    doc = (Path(__file__).parents[1] / "docs" / "tally-form.md").read_text(encoding="utf-8")
    assert doc == tally.markdown("Sahl Apply")
