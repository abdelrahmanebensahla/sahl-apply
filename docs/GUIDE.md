# How to use sahl-apply

Start with the pilot below. It is email only: no website, no tunnel, no Resend, no scheduled sequences. The full
pipeline further down is for later, once the pilot has paying clients.

# The pilot (about 45 minutes to set up)

```
HN prospect  ->  one email from your Gmail  ->  they reply  ->  you send the form + Stripe link
             ->  they pay and fill the form  ->  one command applies for them  ->  summary emailed back
```

## Setup

**1. A new Gmail for this.** Not your personal one. Turn on 2-Step Verification, then create an app password
(Google Account, Security, App passwords). Gmail's own policy says not to use it for "unsolicited commercial mail", so
this account can be suspended; that's why it's a separate one. Ten personal emails a day keeps the risk low.

**2. The form.** Build it in [Tally](https://tally.so) (free, takes resume uploads without a sign-in) exactly as
[tally-form.md](tally-form.md) lists it: 31 questions, about 20 minutes to build. Keep the question titles as written:
the command that applies reads Tally's CSV export by title. Turn on email notifications for new submissions.

**3. Two Stripe Payment Links.** In the Stripe dashboard: one at $79 ("50 applications"), one at $199 ("150
applications"). Stripe emails you each payment.

**4. A postal address.** Required by law (CAN-SPAM) in every email that advertises. A PO box or a virtual mailbox
works; your home address works too but is printed in every email.

**5. Install.** In PowerShell, in a folder outside OneDrive:

```powershell
uv tool install --force git+https://github.com/abdelrahmanebensahla/Jobs_Applier_AI_Agent   # the applier, once PR 27 is merged
git clone https://github.com/abdelrahmanebensahla/sahl-apply
cd sahl-apply
python -m venv .venv; .venv\Scripts\Activate.ps1
pip install -e .
copy .env.example .env; notepad .env
```

**6. Fill in only the pilot part of `.env`:**

```
PILOT_MODE=1
GMAIL_ADDRESS=yourname.apply@gmail.com
GMAIL_APP_PASSWORD=abcd efgh ijkl mnop
SENDER_NAME=Abdel
BUSINESS_ADDRESS=PO Box 123, Newark NJ 07101
FORM_URL=https://tally.so/r/xxxx
STRIPE_LINK_PILOT=https://buy.stripe.com/...
STRIPE_LINK_STANDARD=https://buy.stripe.com/...
ANTHROPIC_API_KEY=sk-ant-...        # the applier uses it to score and fill forms
CLIENTS_DIR=D:\clients              # one folder per client, not on OneDrive
```

**7. Try it without sending.** Leave `GMAIL_ADDRESS` empty and run `seller pilot daily`. The emails land in
`data\outbox\` as files. Read two or three. Then fill in `GMAIL_ADDRESS` and schedule it once a day:

```powershell
schtasks /Create /TN "sahl pilot" /SC DAILY /ST 09:00 /TR "`"C:\path\to\sahl-apply\.venv\Scripts\seller.exe`" pilot daily"
```

## Your day (about 15 minutes, plus waiting)

| When | What you do | Command |
| --- | --- | --- |
| On its own, 9:00 | New prospects from HN's monthly "Who wants to be hired?" thread get one email each, at most 10 a day, no follow-ups | `seller pilot daily` |
| Someone replies yes | Send the form and payment links | `seller pilot offer their@email.com` |
| Someone replies "unsubscribe" | Never email them again | `seller pilot unsubscribe their@email.com` |
| Stripe and Tally both emailed you | Save their resume, then apply for them. It takes a few hours and emails them the summary at the end. | see below |
| Later, to send an update | Email the summary again | `seller pilot summary their@email.com D:\clients\00012-ana\.aihawk --bought 50` |
| Any time | See where everyone stands | `seller pilot list` |

Applying for a client: in Tally, open Submissions and export CSV. Then:

```powershell
seller pilot apply ana@gmail.com --tally $HOME\Downloads\submissions.csv
```

It reads their plan, roles, places, companies to skip and every answer from their row. If Tally asks for a login to
download the resume, download it from the submission yourself and add the path:
`seller pilot apply ana@gmail.com D:\clients\resumes\ana.pdf --tally $HOME\Downloads\submissions.csv`.

It picks the best-fitting jobs (4 or 5 out of 5, one per company, nothing with a hard blocker), tailors the resume for
each and sends them. Nothing is guessed: a form asking something the client didn't answer is not sent and is listed
as "not sent" with the question. Email the client, add their answer with `--answer "name=value"`, and run the
same command again later. It skips what was already sent and tops up to `--count`.

## What the pilot leaves out on purpose

The website, the free report, Resend, Stripe webhooks, follow-up emails, forum drafts, partner outreach and the
scheduled worker are all still in the code. In pilot mode `seller worker`, `seller tick` and `seller outreach` refuse to
run, so nothing goes out that you didn't plan. Turn `PILOT_MODE` off once you want them.

# The full pipeline (later)

Once it's set up, the pipeline runs itself. You spend about 2 to 3 hours a week on it: replies, posting the drafted
forum answers it emails you, and a 10-minute digest. Part 1 is a one-time setup of about 2 hours. Part 2 is your week.

## What runs on its own

| Step | How it runs |
| --- | --- |
| Lead sends a resume on the site | Saved, confirmation email sent |
| Free report | The worker creates the lead's own applier folder, searches and scores, builds the top-25 report and emails it (within 15 minutes to an hour) |
| Follow-ups | 4 emails over 14 days to leads who opted in. They stop when the lead buys or unsubscribes. |
| Payment | Stripe credits the package and emails the intake link, with reminders at 48 and 120 hours |
| Intake | The client's answers and resume go into their folder, set to guess nothing, use no site accounts and show no window |
| Weekly shortlist | The best 4-5/5 jobs not offered before, at most 2 per company a month, skipping companies the client excluded. Emailed with an approval page. |
| Approval | The client unticks what they don't want. No answer in 48 hours counts as approved, and the email says so. |
| Sending | Tailored resume per job, form filled and sent, only up to the client's balance |
| Missing answers | A form that asks something the client never told us stops. The client gets one email of questions, their answers are saved for all later forms, and those jobs are retried. |
| Billing | Only "sent and confirmed" counts. Low-balance email at 80%, win-back emails when it runs out. |
| Weekly client report | Every Monday, with a link to report an interview |
| Interview reported | Counted, and the referral ask goes out |
| Prospects | Daily, `seller outreach` reads HN's monthly "Who wants to be hired?" thread and keeps early-career, US-based posters who left an email |
| Cold email | Intro plus one follow-up 4 days later to each prospect and partner, from a separate mailbox, at most `COLD_DAILY_CAP` (20) a day. Stops when they unsubscribe or ask for the report. |
| Threads to answer | Daily, HN comments about the new-grad job search are scored, Claude drafts a reply for the best 8, and you get one email to post them by hand |
| Partner emails | Import a CSV once; a few contacts start each day, intro plus one follow-up |
| Social posts | Drafted every Friday to a CSV (Buffer queueing is off; `seller content --queue` turns it back on) |
| Your digest | Every Monday: leads, sales, sends, failures, anyone stuck, and 5 random sends to spot-check |

## Part 1: one-time setup (about 2 hours)

**1. The applier, with the new headless command.** This needs the `claude/headless-multi-client` branch of
Jobs_Applier_AI_Agent, merged (see the pull request). Then in PowerShell:

```powershell
uv tool install --force git+https://github.com/abdelrahmanebensahla/Jobs_Applier_AI_Agent
aihawk-batch --help
```

**2. The seller.** Use a folder outside OneDrive:

```powershell
cd C:\Users\Radic\projects-local
git clone https://github.com/abdelrahmanebensahla/sahl-apply
cd sahl-apply
python -m venv .venv; .venv\Scripts\Activate.ps1
pip install -e .[dev]
pytest                      # 36 passed
copy .env.example .env; notepad .env
```

**3. Fill in `.env`.** Every line is explained in the file. These are the ones that matter:

- `BRAND_NAME`, `BUSINESS_ADDRESS` (a real postal address, required by law in marketing email), `OPERATOR_EMAIL` (your inbox, for the digest), `ADMIN_TOKEN` (any long random string).
- `CLIENTS_DIR=D:\clients` and `AIHAWK_LIBRARY=D:\clients\_library`, on an encrypted drive (BitLocker).
- `ANTHROPIC_API_KEY`: the key the applier uses for scoring and forms.
- `RESEND_API_KEY` and `FROM_EMAIL`: leave the key blank for a first dry run, and emails go to `data\outbox\` as files.
- `STRIPE_LINK_*` and `STRIPE_WEBHOOK_SECRET`: see step 5.
- `COLD_SMTP_HOST`, `COLD_SMTP_USER`, `COLD_SMTP_PASSWORD`, `COLD_FROM_EMAIL`: the cold-email mailbox (step 5). Leave the host empty and cold mail goes to `data\outbox\` for you to read first.
- `ANTHROPIC_API_KEY` also drafts the forum replies. Without it you still get the list of threads, with no drafts.

**4. A web address.** Install Cloudflare Tunnel (`winget install Cloudflare.cloudflared`), then:

```powershell
cloudflared tunnel login
cloudflared tunnel create sahl-apply
cloudflared tunnel route dns sahl-apply apply.sahlagency.com
cloudflared service install          # runs the tunnel at startup
```

Point the tunnel at `http://localhost:8000` in its config, set `PUBLIC_URL=https://apply.sahlagency.com`, and run the
site at startup with a scheduled task: `uvicorn seller.web:app --port 8000`.

**5. Email and payments.**

- **Resend:** add `apply.sahlagency.com` as a domain and add the DNS records it shows. Resend carries only mail people asked for: its acceptable use policy bans cold outreach and closes accounts that break it, which would also stop receipts and reports.
- **Cold mailbox:** buy a second domain (for example `sahlapply-mail.com`, about $12 a year), point it at `apply.sahlagency.com` with a redirect, and create one mailbox on it with a provider that allows cold outreach. Set up SPF, DKIM and DMARC, warm it up for 2 to 3 weeks at 5 to 10 emails a day (`COLD_DAILY_CAP=8`), then raise the cap to 20. If this domain gets a bad reputation, the main one is untouched.
- **Stripe:** create Payment Links at exactly $79, $199 and $69. Add a webhook to `https://apply.sahlagency.com/stripe/webhook` for `checkout.session.completed`.

**6. The schedule.** One PowerShell block creates every task:

```powershell
$s = "C:\Users\Radic\projects-local\sahl-apply\.venv\Scripts\seller.exe"
schtasks /Create /TN "sahl tick"    /SC MINUTE /MO 15 /TR "`"$s`" tick"
schtasks /Create /TN "sahl worker"  /SC MINUTE /MO 15 /TR "`"$s`" worker"
schtasks /Create /TN "sahl weekly"  /SC WEEKLY /D MON /ST 09:30 /TR "`"$s`" client weekly"
schtasks /Create /TN "sahl digest"  /SC WEEKLY /D MON /ST 08:00 /TR "`"$s`" digest"
schtasks /Create /TN "sahl outreach" /SC DAILY /ST 07:30 /TR "`"$s`" outreach"
```

If you created "sahl posts" before, it now only drafts a CSV. Remove it with `schtasks /Delete /TN "sahl posts"` if you
don't want the drafts.

Keep the PC on and set it not to sleep. The site, the worker and the browser that fills the forms all run on it.

**7. Dry run before going live.** With `RESEND_API_KEY` empty, send your own resume through the site, then run
`seller worker` by hand. Open the report in `data\outbox\` and check it. Then set the Resend key.

## Part 2: your week (2 to 3 hours)

| When | What | Time |
| --- | --- | --- |
| Monday | Read the digest. Open the 5 spot-check screenshots. For anyone listed as stuck, fix the cause (usually a key or a broken resume file) and run `seller person reset EMAIL`. | 15 min |
| Daily | Open the "threads to answer" email. Edit each draft into your own words and post the ones that fit. | 15 min |
| Daily | LinkedIn by hand: comment on new-grad posts, answer DMs | 10 min |
| As they come | Replies to cold emails land in the cold mailbox. Answer them there. | 10 min |
| As they come | Replies to your inbox: refunds, unusual questions, complaints | 30 min a week |
| Monthly | Add partner contacts you found on public staff and club pages to a CSV (email,name,org) and run `seller partner import partners.csv` | 30 min |
| Weekly | Check ad spend. Pause any ad costing more than $8 per report request. | 10 min |

## What stays manual, and why

- **LinkedIn DMs, connection requests and scraping.** LinkedIn's User Agreement §8.2 bans automating them, and that account is your best sales channel.
- **Posting the forum replies.** Drafting is automated, posting is not. HN and most career subreddits ban promotional or automated posting, and Reddit's Data API now needs approval and a contract for commercial use. A person posting edited, helpful answers is what keeps the accounts alive.
- **Reddit monitoring.** Off by default for the same API reason. docs/outreach.md says how to add a subreddit feed if you accept that risk.
- **Discord.** Self-bots break Discord's terms. Answer in servers by hand.
- **Finding partner contacts.** Scraping emails is a legal and deliverability risk. A CSV you build by hand keeps the cold domain clean.
- **Captchas and Workday or iCIMS jobs.** These need the client's own accounts or a person to solve. They're skipped and never billed.
- **Refunds and disputes.** Money and judgment calls stay with you.
- **The spot-check.** Forms are sent without a person reading each one. That's safe only because nothing is guessed and the client approves the list. Five screenshots a week is how you'd catch a site that started misbehaving.

## Commands you might need

```powershell
seller stats                                   # the numbers
seller client list                             # balances and missing intakes
seller client credit EMAIL 50 "make-good"      # free sends
seller person reset EMAIL                      # retry someone stopped after 3 failures
seller worker                                  # run the pipeline now instead of waiting 15 minutes
seller outreach --no-digest                    # find prospects and threads now, without the email
seller prospects list                          # who was found on HN and where their emails stand
```
