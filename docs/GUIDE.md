# How to use sahl-apply

Once it's set up, the pipeline runs itself. You spend about 2 to 3 hours a week on it: replies, social posts by
hand, and a 10-minute digest. Part 1 is a one-time setup of about 2 hours. Part 2 is your week.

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
| Social posts | Drafted every Friday and queued in Buffer for Tuesday and Thursday |
| Partner emails | Intro plus one follow-up to each contact you add |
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
pytest                      # 18 passed
copy .env.example .env; notepad .env
```

**3. Fill in `.env`.** Every line is explained in the file. These are the ones that matter:

- `BRAND_NAME`, `BUSINESS_ADDRESS` (a real postal address, required by law in marketing email), `OPERATOR_EMAIL` (your inbox, for the digest), `ADMIN_TOKEN` (any long random string).
- `CLIENTS_DIR=D:\clients` and `AIHAWK_LIBRARY=D:\clients\_library`, on an encrypted drive (BitLocker).
- `ANTHROPIC_API_KEY`: the key the applier uses for scoring and forms.
- `RESEND_API_KEY` and `FROM_EMAIL`: leave the key blank for a first dry run, and emails go to `data\outbox\` as files.
- `STRIPE_LINK_*` and `STRIPE_WEBHOOK_SECRET`: see step 5.
- `BUFFER_API_KEY` (Buffer, then Settings, then API) and `BUFFER_CHANNEL_IDS` (your LinkedIn and X channel ids). Claude can look these up for you through Buffer.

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

- **Resend:** add `apply.sahlagency.com` as a domain and add the DNS records it shows.
- **Stripe:** create Payment Links at exactly $79, $199 and $69. Add a webhook to `https://apply.sahlagency.com/stripe/webhook` for `checkout.session.completed`.

**6. The schedule.** One PowerShell block creates every task:

```powershell
$s = "C:\Users\Radic\projects-local\sahl-apply\.venv\Scripts\seller.exe"
schtasks /Create /TN "sahl tick"    /SC MINUTE /MO 15 /TR "`"$s`" tick"
schtasks /Create /TN "sahl worker"  /SC MINUTE /MO 15 /TR "`"$s`" worker"
schtasks /Create /TN "sahl weekly"  /SC WEEKLY /D MON /ST 09:30 /TR "`"$s`" client weekly"
schtasks /Create /TN "sahl digest"  /SC WEEKLY /D MON /ST 08:00 /TR "`"$s`" digest"
schtasks /Create /TN "sahl posts"   /SC WEEKLY /D FRI /ST 10:00 /TR "`"$s`" content"
```

Keep the PC on and set it not to sleep. The site, the worker and the browser that fills the forms all run on it.

**7. Dry run before going live.** With `RESEND_API_KEY` empty, send your own resume through the site, then run
`seller worker` by hand. Open the report in `data\outbox\` and check it. Then set the Resend key.

## Part 2: your week (2 to 3 hours)

| When | What | Time |
| --- | --- | --- |
| Monday | Read the digest. Open the 5 spot-check screenshots. For anyone listed as stuck, fix the cause (usually a key or a broken resume file) and run `seller person reset EMAIL`. | 15 min |
| Daily | LinkedIn, Reddit and Discord by hand: comment, answer questions, share the free report link where allowed | 15 min |
| As they come | Replies to your inbox: refunds, unusual questions, complaints | 30 min a week |
| Weekly | Add about 10 partner contacts you found yourself: `seller partner add EMAIL "Name" --org "Club"` | 10 min |
| Weekly | Check ad spend. Pause any ad costing more than $8 per report request. | 10 min |

## What stays manual, and why

- **LinkedIn DMs, connection requests and scraping.** LinkedIn's User Agreement §8.2 bans automating them, and that account is your best sales channel.
- **Reddit and Discord posting.** Most career communities ban self-promotion and auto-posting gets accounts banned. A few genuine answers a week work better.
- **Finding partner contacts.** Scraping student emails is a legal and deliverability risk. Adding 10 a week by hand keeps the domain's reputation clean.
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
```
