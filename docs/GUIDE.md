# How to use sahl-apply

Plain steps, in order. Part 1 takes about 30 minutes and ends with the whole thing running on your PC in test mode,
sending no real email. Part 2 makes it live. Part 3 is the daily routine.

## Part 1: run it on your PC in test mode

**1. Get the code.** Use a folder outside OneDrive (client resumes shouldn't sync to the cloud). In PowerShell:

```powershell
cd C:\Users\Radic
mkdir projects-local; cd projects-local
git clone https://github.com/abdelrahmanebensahla/sahl-apply
cd sahl-apply
```

**2. Install it.** You need Python 3.11 or newer (`python --version` shows yours).

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e .[dev]
pytest
```

`pytest` should say `11 passed`. From now on, run `.venv\Scripts\Activate.ps1` each time you open a new PowerShell
window in this folder.

**3. Make your settings file.**

```powershell
copy .env.example .env
notepad .env
```

For now, fill in only these and leave the rest blank:

- `BRAND_NAME`: the name clients see.
- `BUSINESS_ADDRESS`: a real postal address. US law requires one in marketing emails, and the code won't send them without it.
- `ADMIN_TOKEN`: any long random string. Make one with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

Leaving `RESEND_API_KEY` blank is what keeps you in test mode: every email is saved as a file in `data\outbox\`
instead of being sent.

**4. Start the site and try it.**

```powershell
uvicorn seller.web:app --port 8000
```

Open http://localhost:8000, send your own resume through the form and tick the follow-up box. Then, in a second
PowerShell window (activate the venv first):

```powershell
seller leads waiting      # you should be listed
dir data\outbox           # the "got your resume" email, as a file you can open in a browser
seller stats
```

The site is working.

## Part 2: go live

You need four things: a web address, an email sender, payment links and a schedule.

**1. A web address.** Forms and Stripe need to reach the site. For the pilot, run it on your PC and use a free
Cloudflare Tunnel to point `apply.sahlagency.com` at it. Your PC has to be on for the site to work. Move it to a
small server once you have paying clients.

1. Install `cloudflared` (`winget install Cloudflare.cloudflared`).
2. `cloudflared tunnel login`, then `cloudflared tunnel create sahl-apply`.
3. `cloudflared tunnel route dns sahl-apply apply.sahlagency.com`. This needs sahlagency.com's DNS on Cloudflare. If it's somewhere else, use a subdomain of a domain that is.
4. `cloudflared tunnel run --url http://localhost:8000 sahl-apply`.
5. Set `PUBLIC_URL=https://apply.sahlagency.com` in `.env` and restart `uvicorn`.

**2. Email (Resend).** At resend.com, add the domain `apply.sahlagency.com` and add the DNS records it shows you
(SPF and DKIM). Then create an API key and put it in `.env`:

```
RESEND_API_KEY=re_...
FROM_EMAIL=Your Brand <hello@apply.sahlagency.com>
REPLY_TO=your real inbox
```

Restart `uvicorn`. Emails now go out for real.

**3. Payments (Stripe).** In the Stripe dashboard:

1. Create three Payment Links at exactly **$79**, **$199** and **$69**. The amount is how the system knows which package was bought, so don't add tax or fees to the price.
2. Put the links in `.env` as `STRIPE_LINK_PILOT`, `STRIPE_LINK_STANDARD` and `STRIPE_LINK_TOPUP`.
3. Go to Developers, then Webhooks, and add an endpoint at `https://apply.sahlagency.com/stripe/webhook` for the event `checkout.session.completed`.
4. Copy its signing secret into `STRIPE_WEBHOOK_SECRET`, then restart `uvicorn`.
5. Test it: buy the $69 link with Stripe's test card (in test mode), then run `seller client list`.

**4. The schedule.** Run these once in PowerShell, replacing the path with yours. They create Windows scheduled tasks:

```powershell
$s = "C:\Users\Radic\projects-local\sahl-apply\.venv\Scripts\seller.exe"
schtasks /Create /TN "sahl tick"   /SC MINUTE /MO 15 /TR "`"$s`" tick"
schtasks /Create /TN "sahl sync"   /SC DAILY /ST 09:00 /TR "`"$s`" client sync"
schtasks /Create /TN "sahl weekly" /SC WEEKLY /D MON /ST 09:30 /TR "`"$s`" client weekly"
schtasks /Create /TN "sahl posts"  /SC WEEKLY /D FRI /ST 10:00 /TR "`"$s`" content"
```

`tick` sends whatever email is due, every 15 minutes. You can check the tasks in the Task Scheduler app.

## Part 3: your routine

### Every morning (about 20 minutes, plus 1 minute per form you review)

1. **Free reports.** `seller leads waiting` lists who sent a resume. For each one:
   1. Run the applier with their resume in a folder just for them, for example `D:\clients\ana-lopez`. Set the goal to the role they typed, then let it search and score.
   2. `seller leads report ana@example.com D:\clients\ana-lopez\.aihawk --no-send` builds the report without sending it. Open the file it prints and check it looks right.
   3. Run the same command without `--no-send` to email it. Their follow-up emails start on their own.
2. **Clients.** For each client with sends left, open the applier in their folder, approve their shortlist, and review each form before it sends. The daily sync picks up their confirmed sends at 9:00. Run `seller client sync` to do it sooner.
3. **LinkedIn, Reddit and Discord, by hand (15 minutes).** Comment and answer questions, and link the free report where the rules allow. Never use a bot here.

### When something happens

| It happens | You type |
| --- | --- |
| Someone pays | Nothing. The welcome email and form reminders go out on their own. Then run `seller client home their@email D:\clients\their-folder\.aihawk` once. |
| A client says they got an interview | `seller client interview their@email "Company"`. This also starts their referral email. |
| A make-good or goodwill credit | `seller client credit their@email 50 "make-good"` |
| You meet a student-org officer or career coach | `seller partner add them@club.org "First Last" --org "UCLA Data Club"`. The intro and one follow-up go on their own. |
| You want the numbers | `seller stats`, or `seller client list` for balances and missing forms |

### Every Friday (10 minutes)

The scheduled task writes next week's post drafts to `data\content\`. Read them, edit anything you like, then queue
them in Buffer. Or send the file to Claude in this project and ask for it to be queued.

## What runs on its own vs what you do

| Runs on its own | You do |
| --- | --- |
| Confirmation email when a resume comes in | Run the applier search for each lead, then one command to send the report |
| 4 follow-up emails over 14 days to leads who opted in | Comment and reply on LinkedIn, Reddit and Discord |
| Package credit, welcome email, form reminders after a payment | Approve shortlists and review each form before it sends |
| Daily billing count, low-balance email, win-back emails | Record interviews clients tell you about |
| Monday client reports | Read the Friday post drafts and queue them |
| Referral codes and credits | Add partner contacts you find |
| Partner follow-ups, unsubscribes | Watch ad spend (stop any ad costing over $8 per report request) |

## One gap to know about

The applier always uses `~\.aihawk` as its folder, so it can't yet keep one folder per client. As a stopgap, set
`$env:USERPROFILE="D:\clients\ana-lopez"` in that PowerShell window before starting it. The proper fix is
change 1 in the plan doc: an `AIHAWK_HOME` setting in the applier.
