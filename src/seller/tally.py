"""The pilot's intake form, built in Tally, and reading its CSV export into what `seller pilot apply` needs.

FIELDS is the single source: docs/tally-form.md lists the same questions in the same order. A question's title in Tally
must match `title` here exactly, since the CSV export names its columns by title."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

import httpx


@dataclass(frozen=True)
class Field:
    title: str
    kind: str                      # Tally block: short, long, email, phone, number, url, file, choice, dropdown, checkbox, date
    required: bool
    key: str = ""                  # the applier answer it fills ('' when it is used another way)
    options: tuple[str, ...] = ()
    help: str = ""
    to_answer: dict[str, str] = field(default_factory=dict)   # option -> answer text, when the answer is not the option itself


WORK_STATUS = {
    "US citizen": "Authorized to work in the US (US citizen)",
    "Green card holder": "Authorized to work in the US (permanent resident)",
    "F-1 OPT": "Authorized to work in the US on F-1 OPT",
    "F-1 STEM OPT": "Authorized to work in the US on F-1 STEM OPT",
    "H-1B": "Authorized to work in the US on an H-1B visa (transfer needed)",
    "Other work permit (EAD)": "Authorized to work in the US with an EAD",
    "Not authorized yet": "Not currently authorized to work in the US",
}
DECLINE = "Decline to self-identify"
PLANS = {"50 applications ($79)": 50, "150 applications ($199)": 150}

FIELDS: tuple[Field, ...] = (
    Field("Full name", "short", True, "full_name"),
    Field("Email", "email", True, "email", help="The email employers should use. Use the same one you paid with."),
    Field("Phone", "phone", True, "phone"),
    Field("Resume", "file", True, help="PDF or Word. One file."),
    Field("Which plan did you pay for?", "choice", True, options=tuple(PLANS)),
    Field("Roles you want", "long", True, help="Job titles in your words, e.g. Data analyst, BI analyst, junior data engineer."),
    Field("Where do you want to work?", "short", True,
          help="Cities or states, comma separated. Add Remote if you're open to it. e.g. New York, New Jersey, Remote"),
    Field("Companies to skip", "short", False, help="Comma separated: your current employer, places you already applied, anywhere you won't work."),
    Field("City and state you live in", "short", True, "location"),
    Field("Willing to relocate?", "choice", True, "willing_to_relocate", ("Yes", "No", "Only to the places I listed")),
    Field("Your work status in the US", "dropdown", True, "work_authorization", tuple(WORK_STATUS), to_answer=WORK_STATUS),
    Field("Will you now or in the future need visa sponsorship?", "choice", True, "needs_sponsorship", ("Yes", "No")),
    Field("Minimum yearly salary you'd accept (USD)", "number", True, "salary",
          help="Used when a form asks for salary expectations. Leave room to negotiate: this is your floor."),
    Field("Earliest start date", "short", True, "earliest_start_date", help="Immediately, two weeks' notice, or a date."),
    Field("Highest degree", "dropdown", True, "highest_degree", ("High school", "Associate's", "Bachelor's", "Master's", "PhD", "Bootcamp certificate")),
    Field("School", "short", True, "school"),
    Field("Major", "short", True, "major"),
    Field("Graduation month and year", "short", True, "graduation_date", help="e.g. May 2026. Expected date if you haven't graduated."),
    Field("GPA", "short", False, "gpa", help="Leave blank if you'd rather not share it. Forms that require it will be skipped."),
    Field("Years of full-time work experience", "number", True, "years_of_experience", help="After school, not counting internships. 0 is fine."),
    Field("Companies you've worked for before, including internships", "short", False, "previous_employers",
          help="Forms often ask 'Have you worked for us before?'"),
    Field("LinkedIn URL", "url", False, "linkedin"),
    Field("GitHub or portfolio URL", "url", False, "website"),
    Field("Are you 18 or older?", "choice", True, "over_18", ("Yes", "No")),
    Field("Would you agree to a background check if offered a job?", "choice", True, "background_check", ("Yes", "No")),
    Field("Do you hold an active US security clearance?", "dropdown", True, "security_clearance",
          ("No", "Public Trust", "Secret", "Top Secret", "TS/SCI")),
    Field("Gender (optional, voluntary)", "dropdown", False, "gender", ("Male", "Female", "Non-binary", DECLINE)),
    Field("Race or ethnicity (optional, voluntary)", "dropdown", False, "ethnicity",
          ("Hispanic or Latino", "White", "Black or African American", "Asian", "Native Hawaiian or Other Pacific Islander",
           "American Indian or Alaska Native", "Two or more races", DECLINE)),
    Field("Veteran status (optional, voluntary)", "dropdown", False, "veteran_status",
          ("I am not a protected veteran", "I am a protected veteran", DECLINE)),
    Field("Disability status (optional, voluntary)", "dropdown", False, "disability_status",
          ("No, I don't have a disability", "Yes, I have a disability", DECLINE)),
    Field("Anything else employers should know?", "long", False, "other_facts",
          help="e.g. 'I'll finish my degree in May', 'open to contract roles'. Only true things: it may go into forms."),
    Field("Authorization", "checkbox", True,
          help="I authorize {brand} to apply to jobs on my behalf using the information above and my resume, which may be tailored "
               "to each job without adding anything untrue. My answers are true. I understand applying does not guarantee "
               "interviews or offers, and that forms asking something I haven't answered will not be sent until I answer."),
)


@dataclass(frozen=True)
class Intake:
    email: str
    name: str
    resume_url: str
    count: int
    goals: str
    places: str
    skip: list[str]
    answers: list[str]          # name=value pairs for aihawk-batch setup --answer


def _by_title(row: dict[str, str], title: str) -> str:
    for column, value in row.items():
        if column and column.strip().casefold() == title.casefold():
            return (value or "").strip()
    return ""


def read(path: Path, email: str) -> Intake:
    """The latest submission for this email in a Tally CSV export."""
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = [r for r in csv.DictReader(handle) if _by_title(r, "Email").casefold() == email.strip().casefold()]
    if not rows:
        raise ValueError(f"no submission from {email} in {path.name}")
    row = rows[-1]
    missing = [f.title for f in FIELDS if f.required and f.kind != "checkbox" and not _by_title(row, f.title)]
    if missing:
        raise ValueError(f"the export has no answer for: {', '.join(missing)} (check the question titles match docs/tally-form.md)")
    answers = []
    for f in FIELDS:
        value = _by_title(row, f.title)
        if f.key and value and f.key != "email":
            answers.append(f"{f.key}={f.to_answer.get(value, value)}")
    plan = _by_title(row, "Which plan did you pay for?")
    return Intake(
        email=_by_title(row, "Email"), name=_by_title(row, "Full name"), resume_url=_first_url(_by_title(row, "Resume")),
        count=PLANS.get(plan, 50), goals=_by_title(row, "Roles you want"), places=_by_title(row, "Where do you want to work?"),
        skip=[s.strip() for s in re.split(r"[,;\n]", _by_title(row, "Companies to skip")) if s.strip()], answers=answers,
    )


def _first_url(cell: str) -> str:
    match = re.search(r"https?://\S+", cell)
    return match.group(0).rstrip(",") if match else ""


def download_resume(intake: Intake, folder: Path, client: httpx.Client | None = None) -> Path:
    if not intake.resume_url:
        raise ValueError("the submission has no resume link")
    folder.mkdir(parents=True, exist_ok=True)
    suffix = Path(intake.resume_url.split("?")[0]).suffix.lower()
    suffix = suffix if suffix in (".pdf", ".docx", ".doc", ".txt") else ".pdf"
    slug = re.sub(r"[^a-z0-9]+", "-", intake.email.lower()).strip("-")
    out = folder / f"{slug}{suffix}"
    owned = client is None
    client = client or httpx.Client(timeout=60, follow_redirects=True)
    try:
        response = client.get(intake.resume_url)
        if response.status_code >= 400 or "text/html" in response.headers.get("content-type", ""):
            raise ValueError("Tally wants a login for this file: download the resume from the submission and pass its path")
        out.write_bytes(response.content)
    finally:
        if owned:
            client.close()
    return out


def markdown(brand: str) -> str:
    """docs/tally-form.md, from FIELDS."""
    kinds = {"short": "Short answer", "long": "Long answer", "email": "Email", "phone": "Phone number", "number": "Number",
             "url": "Link", "file": "File upload", "choice": "Multiple choice", "dropdown": "Dropdown", "checkbox": "Checkbox"}
    lines = [
        "# The pilot intake form (Tally)",
        "",
        "Build this in [Tally](https://tally.so) as written: the question titles must match exactly, because",
        "`seller pilot apply --tally export.csv` reads the CSV export by title. Generated from `src/seller/tally.py`;",
        "change the questions there, then run `seller pilot form > docs/tally-form.md`.",
        "",
        "**Form title:** Get started with " + brand,
        "",
        "**Intro text:** A few minutes of questions. Employers' application forms ask these again and again; with your answers",
        "on file I can send every application without guessing. Anything a form asks that isn't here, I'll email you about",
        "first. Your details are used only to apply for you.",
        "",
        "**Settings:** turn on email notifications for new submissions. Thank-you page: \"Thanks. I'll start within 2",
        "business days and email you a summary when your applications are out.\"",
        "",
    ]
    for number, f in enumerate(FIELDS, 1):
        title = f.title if f.kind != "checkbox" else f.help.format(brand=brand)
        lines.append(f"{number}. **{f.title}**: {kinds[f.kind]}, {'required' if f.required else 'optional'}")
        if f.kind == "checkbox":
            lines.append(f"   - Checkbox label: \"{title}\"")
        elif f.help:
            lines.append(f"   - Help text: {f.help}")
        if f.options:
            lines.append(f"   - Options: {' / '.join(f.options)}")
        if f.kind == "file":
            lines.append("   - Allowed: PDF, DOC, DOCX. Max 1 file, 10 MB.")
    lines += [
        "",
        "## Why each one is there",
        "",
        "- Work status, sponsorship, salary, start date, relocation, 18+, background check and clearance are the screening",
        "  questions most ATS forms (Greenhouse, Lever, Ashby) ask. With them on file the applier answers instead of stopping.",
        "- Degree, school, major, graduation date and GPA: early-career forms ask these as separate fields even when the",
        "  resume shows them.",
        "- The four self-ID questions are voluntary under US law. Left blank, the applier picks the form's decline option.",
        "- The authorization checkbox is your record that they asked you to apply for them. Keep the Tally export.",
        "",
        "Not asked on purpose: passwords or logins (no account-based sites in the pilot), Social Security number, date of",
        "birth, and criminal history. A form that needs one of those stops and is listed as not sent.",
        "",
    ]
    return "\n".join(lines)
