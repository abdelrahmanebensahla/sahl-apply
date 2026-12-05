# sahl-apply

The seller side of the done-for-you job application service: the landing page, the free job report, the automated
emails, client payments and balances, and weekly social post drafts. It never applies to a job. The applier
(`auto_applier`) does that in its own folder, and this project only reads that folder (`src/seller/aihawk_bridge.py`).

## Start with the pilot

`PILOT_MODE=1` turns this into an email-only service: HN prospects get one email from a Gmail, you send the form and
Stripe link when they reply, `seller pilot apply` applies for a paid client and emails the summary. No site needed.
Setup is the first part of [docs/GUIDE.md](docs/GUIDE.md).

## What runs by itself (full pipeline)

Everything from a resume arriving to an application being sent and billed, apart from the steps that a platform's rules or
money decisions keep with a person. [docs/GUIDE.md](docs/GUIDE.md) has the full table, the setup and your weekly routine,
which takes about 2 to 3 hours.

The worker (`seller worker`, every 15 minutes) drives the applier through its headless command (`aihawk-batch`), with
one folder per person: it builds free reports, sets up client folders from the intake, sends weekly shortlists for
approval (48 hours without an answer counts as approved), sends approved applications within the balance, and turns
forms that need a missing answer into one email of questions.

## Setup

```bash
python -m venv .venv && .venv\Scripts\activate      # Windows (source .venv/bin/activate elsewhere)
pip install -e .[dev]
copy .env.example .env                                # then fill it in
uvicorn seller.web:app --port 8000                    # the site
pytest                                                # 18 tests
```

With `RESEND_API_KEY` empty, every email is written to `data/outbox/` instead of sent. Use that to read them all first.

**Windows Task Scheduler** (run from the project folder, with the venv's `seller.exe`):

```
seller tick                  every 15 minutes
seller client sync           daily, 9:00
seller client weekly         Mondays, 9:30
seller content --offset N    Fridays (N goes up by 2 each week)
```

**Stripe:** create three Payment Links at exactly $79, $199 and $69 (the amount is how the package is matched), put
them in `.env`, and add a webhook for `checkout.session.completed` pointing to `<PUBLIC_URL>/stripe/webhook`.

**Resend:** verify the sending domain (SPF and DKIM), then set `RESEND_API_KEY` and `FROM_EMAIL`. `BUSINESS_ADDRESS`
must be a real postal address: CAN-SPAM requires one in every marketing email, and the code refuses to send marketing
mail without it.

## Day-to-day

```bash
seller leads waiting                                  # reports to make, oldest first
# run the applier's search for that lead's CV in its own folder, e.g. D:\clients\ana
seller leads report ana@example.com D:\clients\ana     # builds the top-25 report and emails it
seller client home ana@example.com D:\clients\ana      # once they pay, the folder their sends come from
seller client list                                     # balances and missing intakes
seller client credit ana@example.com 50 "make-good"
seller stats
```

Keep client folders and `SELLER_DATA` on an encrypted drive, not under OneDrive.

## Rules built into the code

- Marketing email needs the person's consent, a postal address and a one-click unsubscribe. Unsubscribing is honoured at once and permanently.
- Cold email (prospects who posted their email publicly, partners reached for their role) never goes through Resend, is capped per day (`COLD_DAILY_CAP`), skips non-US prospects, and says why the person got it.
- Nothing posts to a forum or social network on its own: drafted replies are emailed to you.
- Only sends the applier marked "sent and confirmed" are billed.
- No social post contains a number the database doesn't hold.
- Nothing here touches LinkedIn: no DMs, connection requests or scraping. LinkedIn's User Agreement §8.2 bans automating them, and your account is the main sales channel.

Start with [docs/GUIDE.md](docs/GUIDE.md) for setup and the daily routine. See [docs/outreach.md](docs/outreach.md) for the outreach plan.
