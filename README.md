# sahl-apply

The seller side of the done-for-you job application service: the landing page, the free job report, the automated
emails, client payments and balances, and weekly social post drafts. It never applies to a job. The applier
(`auto_applier`) does that in its own folder, and this project only reads that folder (`src/seller/aihawk_bridge.py`).

## What runs by itself

| Piece | Trigger | What happens |
| --- | --- | --- |
| Landing page `/` | A visitor sends a resume | Lead saved, resume stored, confirmation email sent. Follow-ups only if they ticked the consent box. |
| Lead nurture | Free report emailed | 4 emails over 14 days: how it works, the $79 pilot, what you approve, a last note. Stops if they buy or unsubscribe. |
| Stripe webhook `/stripe/webhook` | A paid checkout | Package credited by amount ($79 / $199 / $69), referral credits for both sides, welcome email with the intake link, reminders at 48h and 120h until the intake is done. |
| Intake `/intake/<token>` | A client fills it | Answers saved with the exact authorization text and the time they agreed. EEO defaults to "decline to self-identify". |
| `seller client sync` | Daily | Confirmed sends copied from each client's `applied.csv` (only "sent and confirmed" counts). Low-balance email at 80% used, win-back sequence when it runs out. |
| `seller client weekly` | Mondays | Weekly report email per client |
| `seller client interview` | A client reports one | The first one starts the referral ask |
| Partner outreach | `seller partner add` | Intro email to a student org, coach or bootcamp contact, one follow-up 5 days later, then stops |
| `seller content` | Weekly | Next week's LinkedIn and X posts as a CSV to review and queue in Buffer. Pilot numbers appear only once there are 300+ real sends. |
| `seller tick` | Every 15 minutes | Sends every sequence email that's due |

Your manual steps: run the applier's search on a lead's CV (in a folder for that lead) and then `seller leads report`, review
each form before it sends, and post the content drafts after reading them.

## Setup

```bash
python -m venv .venv && .venv\Scripts\activate      # Windows (source .venv/bin/activate elsewhere)
pip install -e .[dev]
copy .env.example .env                                # then fill it in
uvicorn seller.web:app --port 8000                    # the site
pytest                                                # 11 tests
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
- Only sends the applier marked "sent and confirmed" are billed.
- No social post contains a number the database doesn't hold.
- Nothing here touches LinkedIn: no DMs, connection requests or scraping. LinkedIn's User Agreement §8.2 bans automating them, and your account is the main sales channel.

Start with [docs/GUIDE.md](docs/GUIDE.md) for setup and the daily routine. See [docs/outreach.md](docs/outreach.md) for the outreach plan.
