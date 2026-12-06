# The pilot intake form (Tally)

Build this in [Tally](https://tally.so) as written: the question titles must match exactly, because
`seller pilot apply --tally export.csv` reads the CSV export by title. Generated from `src/seller/tally.py`;
change the questions there, then run `seller pilot form > docs/tally-form.md`.

**Form title:** Get started with Sahl Apply

**Intro text:** A few minutes of questions. Employers' application forms ask these again and again; with your answers
on file I can send every application without guessing. Anything a form asks that isn't here, I'll email you about
first. Your details are used only to apply for you.

**Settings:** turn on email notifications for new submissions. Thank-you page: "Thanks. I'll start within 2
business days and email you a summary when your applications are out."

1. **Full name**: Short answer, required
2. **Email**: Email, required
   - Help text: The email employers should use. Use the same one you paid with.
3. **Phone**: Phone number, required
4. **Resume**: File upload, required
   - Help text: PDF or Word. One file.
   - Allowed: PDF, DOC, DOCX. Max 1 file, 10 MB.
5. **Which plan did you pay for?**: Multiple choice, required
   - Options: 50 applications ($79) / 150 applications ($199)
6. **Roles you want**: Long answer, required
   - Help text: Job titles in your words, e.g. Data analyst, BI analyst, junior data engineer.
7. **Where do you want to work?**: Short answer, required
   - Help text: Cities or states, comma separated. Add Remote if you're open to it. e.g. New York, New Jersey, Remote
8. **Companies to skip**: Short answer, optional
   - Help text: Comma separated: your current employer, places you already applied, anywhere you won't work.
9. **City and state you live in**: Short answer, required
10. **Willing to relocate?**: Multiple choice, required
   - Options: Yes / No / Only to the places I listed
11. **Your work status in the US**: Dropdown, required
   - Options: US citizen / Green card holder / F-1 OPT / F-1 STEM OPT / H-1B / Other work permit (EAD) / Not authorized yet
12. **Will you now or in the future need visa sponsorship?**: Multiple choice, required
   - Options: Yes / No
13. **Minimum yearly salary you'd accept (USD)**: Number, required
   - Help text: Used when a form asks for salary expectations. Leave room to negotiate: this is your floor.
14. **Earliest start date**: Short answer, required
   - Help text: Immediately, two weeks' notice, or a date.
15. **Highest degree**: Dropdown, required
   - Options: High school / Associate's / Bachelor's / Master's / PhD / Bootcamp certificate
16. **School**: Short answer, required
17. **Major**: Short answer, required
18. **Graduation month and year**: Short answer, required
   - Help text: e.g. May 2026. Expected date if you haven't graduated.
19. **GPA**: Short answer, optional
   - Help text: Leave blank if you'd rather not share it. Forms that require it will be skipped.
20. **Years of full-time work experience**: Number, required
   - Help text: After school, not counting internships. 0 is fine.
21. **Companies you've worked for before, including internships**: Short answer, optional
   - Help text: Forms often ask 'Have you worked for us before?'
22. **LinkedIn URL**: Link, optional
23. **GitHub or portfolio URL**: Link, optional
24. **Are you 18 or older?**: Multiple choice, required
   - Options: Yes / No
25. **Would you agree to a background check if offered a job?**: Multiple choice, required
   - Options: Yes / No
26. **Do you hold an active US security clearance?**: Dropdown, required
   - Options: No / Public Trust / Secret / Top Secret / TS/SCI
27. **Gender (optional, voluntary)**: Dropdown, optional
   - Options: Male / Female / Non-binary / Decline to self-identify
28. **Race or ethnicity (optional, voluntary)**: Dropdown, optional
   - Options: Hispanic or Latino / White / Black or African American / Asian / Native Hawaiian or Other Pacific Islander / American Indian or Alaska Native / Two or more races / Decline to self-identify
29. **Veteran status (optional, voluntary)**: Dropdown, optional
   - Options: I am not a protected veteran / I am a protected veteran / Decline to self-identify
30. **Disability status (optional, voluntary)**: Dropdown, optional
   - Options: No, I don't have a disability / Yes, I have a disability / Decline to self-identify
31. **Anything else employers should know?**: Long answer, optional
   - Help text: e.g. 'I'll finish my degree in May', 'open to contract roles'. Only true things: it may go into forms.
32. **Authorization**: Checkbox, required
   - Checkbox label: "I authorize Sahl Apply to apply to jobs on my behalf using the information above and my resume, which may be tailored to each job without adding anything untrue. My answers are true. I understand applying does not guarantee interviews or offers, and that forms asking something I haven't answered will not be sent until I answer."

## Why each one is there

- Work status, sponsorship, salary, start date, relocation, 18+, background check and clearance are the screening
  questions most ATS forms (Greenhouse, Lever, Ashby) ask. With them on file the applier answers instead of stopping.
- Degree, school, major, graduation date and GPA: early-career forms ask these as separate fields even when the
  resume shows them.
- The four self-ID questions are voluntary under US law. Left blank, the applier picks the form's decline option.
- The authorization checkbox is your record that they asked you to apply for them. Keep the Tally export.

Not asked on purpose: passwords or logins (no account-based sites in the pilot), Social Security number, date of
birth, and criminal history. A form that needs one of those stops and is listed as not sent.
