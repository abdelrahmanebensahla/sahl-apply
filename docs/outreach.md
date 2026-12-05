# Outreach: what's automated and why

Most outreach runs without you: finding prospects, cold email with follow-ups, finding threads worth answering and
drafting the answers, partner email, and every lifecycle email. What stays manual is posting under your own name and
anything on LinkedIn, because that is where automation gets accounts banned.

## Automated

1. **Prospects from Hacker News.** Every month HN runs "Ask HN: Who wants to be hired?", where people post their own
   location, skills and email so they can be contacted. `seller outreach` reads it daily through hnrss.org and keeps a
   post only if it has an email (spelled-out ones like `ana [at] gmail [dot] com` count), reads as early-career (new grad,
   class of 2026, junior, bootcamp...), and gives a US location. EU and Canadian posters are skipped: their laws want
   consent before a cold email. Anyone already in the database is never added again, so an unsubscribe is permanent.
   Expect tens of prospects a month, not hundreds: the thread is mostly experienced engineers. That is a guess until the
   first month's `seller prospects list` shows the real number.
2. **Cold email.** Prospects and partners get two emails: an intro offering the free report, and one follow-up 4 days
   later. The footer says it is an advertisement, why they got it, the postal address, and a one-click unsubscribe
   (CAN-SPAM). It stops when they unsubscribe or ask for the report. It goes out through a separate mailbox on a
   separate domain (`COLD_SMTP_*`), never through Resend, whose acceptable use policy bans "cold outreach, purchased
   lists, or scraped contact data" and sets a 0.08% complaint limit. `COLD_DAILY_CAP` (default 20) limits all cold mail
   a day; new prospects take at most half of it and new partners a quarter, so follow-ups always fit.
3. **Threads to answer.** `seller outreach` reads HN comment searches (new grad, entry level, job applications, job
   search), scores each for signs of a struggling early-career job seeker, and has Claude (Opus 5.5) draft a reply for
   the best 8 a day. The drafts give advice first and mention the service only when someone asks for tools or services,
   with a plain "this is mine". You get one email a day with each thread, the post and the draft. You edit and post.
   Claude runs with Anthropic's server-side refusal fallback on; a refused or failed draft is listed with no text,
   never guessed.
4. **Partner outreach.** Build a CSV (email,name,org) of career-center staff, club officers, coaches and bootcamp
   contacts from their public pages, then `seller partner import partners.csv`. A few start each day through the cold
   mailbox.
5. **Referral loop and lifecycle email.** Unchanged: referral codes, the referral ask after a first interview,
   welcome, intake reminders, low balance, weekly report and win-back.
6. **Paid ads.** Once a campaign is set up, delivery is automated. Point every ad at `/` with `?utm_source=`. Start at
   $10 a day per platform and stop any ad whose cost per report request passes $8 after $50 spent.
7. **Post drafts.** `seller content` still drafts a week of posts to a CSV. Buffer queueing is off; `--queue` turns it on.

## Adding Reddit (optional, your call)

Reddit's Data API needs approval for new apps since November 2025 and a contract for commercial use. Reading a
subreddit's public RSS feed (`https://www.reddit.com/r/cscareerquestions/new/.rss`) is lower-volume, but it is still
automated access by a business, and Reddit can block it. If you accept that, add feeds to `MONITOR_FEEDS` (comma
separated, keep the HN ones). The drafts land in the same daily email. Never let anything post to Reddit for you.

## By hand (about 25 minutes a day)

- **Post the drafted replies** you agree with, in your own words.
- **LinkedIn:** comment on new-grad posts and answer DMs yourself. Automated DMs, connection requests or scraping
  break the User Agreement §8.2 and risk the account you sell from.
- **Answer replies** to cold email in the cold mailbox.
- **Partner talks:** give the 30-minute "how screening works" talk the partner emails offer.

## What not to buy or build

LinkedIn DM bots, bought email lists, Reddit or Discord auto-posters, and Discord self-bots. Each is banned by the
platform, illegal to email without a lawful basis, or quick to get a domain blacklisted.
