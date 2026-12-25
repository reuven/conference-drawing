# TODO

Plan: `docs/superpowers/plans/2026-11-22-conference-drawing.md`
Spec: `docs/superpowers/specs/2026-11-22-conference-raffle-design.md`

- [x] Design doc approved
- [x] Implementation plan written
- [x] 1. Project scaffold, settings, ops endpoints, test harness, CI
- [x] 2. Data model
- [x] 3. Eligibility
- [x] 4. Drawing service (start, claim, not-here redraw, undo, close)
- [x] 5. Coupon codes and prize URLs
- [x] 6. Public entry flow
- [x] 7. Booth drawing screen (phone-first, HTMX)
- [x] 8. Display view
- [x] 9. Flyer
- [x] 10. Admin setup screens
- [x] 11. CSV export
- [x] 12. Drip client, payloads, outbox, worker
- [x] 13. Wrap-up
- [x] 14. Deleting a conference's entrants
- [x] 15. `init` command
- [x] 16. Deploy, backup and teardown scripts (wp2 / any systemd+Caddy host)
- [x] 16b. Switch from SQLite to PostgreSQL (Reuven's decision, 2026-11-22)
- [x] 17. End-to-end browser tests
- [x] 18. Docs and release readiness (v0.1.0)

## v0.2.0 — between conferences

Plan: `docs/superpowers/plans/2026-11-23-between-conferences.md`
Spec: `docs/superpowers/specs/2026-11-23-between-conferences-design.md`

- [x] Design doc approved (2026-11-23)
- [x] Implementation plan written
- [x] 1. Safe Markdown renderer
- [x] 2. After-conference fields, validation, migration, resolver
- [x] 3. Pages: wrapped-up entry URL and `/`
- [x] 4. Admin and logo file lifecycle
- [x] 5. Log in with email or username
- [x] 6. Deploy: logos folder, `owner-password.sh`
- [x] 7. Docs, privacy line, e2e, version 0.2.0
- [x] Release v0.2.0 (mutmut, CI gate, tag v0.2.0 on 4d85e3d)
- [x] Upgrade wp2 to v0.2.0 (2026-11-23; checked against baseline)

## v0.2.1 — default home page, local hosts

Approved by Reuven, 2026-11-26.

- [x] 1. `/` shows a built-in default page when nothing is configured (was 404)
- [x] 2. Debug mode always accepts localhost, 127.0.0.1 and [::1]
- [x] 3. e2e: the default home page
- [x] 4. README and v0.2 spec: no more "404 when nothing configured"
- [x] 6. Conference time zone: a dropdown grouped by region, labeled by city
- [x] 7. Admin forms warn before leaving with unsaved changes
- [x] 8. After a failed save, jump to the first field with an error
- [x] 9. Say that a chosen logo/cover must be picked again after a failed save
- [x] 10. Admin links to the booth: conference page (booth, flyer, entry page) and a Booth link in the header
- [x] 5. Release v0.2.1 (CI gate on the branch, mutmut on timezones.py, tag v0.2.1 on 9e7536e)
- [x] 11. Upgrade wp2 (skipped 0.2.1; went straight to 0.3.0 on 2026-11-26)

## Docs split into four guides (no release)

Approved by Reuven, 2026-11-26.

- [x] 1. `docs/development.md` (Reuven's laptop, checks, releases, layout); CONTRIBUTING.md points to it
- [x] 2. `docs/server-setup.md` (fresh server to running site, Drip, upgrades, backups, rollback, retiring)
- [x] 3. `docs/admin-guide.md` (running conferences in the admin and at the booth, in order)
- [x] 4. `docs/booth-staff-guide.md` (non-technical: what attendees scan, what to tell them, FAQs)
- [x] 5. README.md cut to an overview linking the four; check nothing was lost

## v0.3.0 — conference helpers, owner-neutral defaults

Spec: `docs/superpowers/specs/2026-11-26-helpers-and-generic-defaults-design.md` (approved 2026-11-26)
Plan: `docs/superpowers/plans/2026-11-26-helpers-and-generic-defaults.md`

- [x] Design doc approved
- [x] Implementation plan written
- [x] 1. Access rule (owner / helper / none) and `Conference.helpers`
- [x] 2. Booth, flyer and export views enforce it; helpers don't see owner controls
- [x] 3. Route crawler over every booth URL and role
- [x] 4. `/booth/login/` and sign-out; reserved slugs
- [x] 5. Helpers picker in the conference admin
- [x] 6. Newsletter names, hidden-when-empty checkbox, neutral defaults, no default questions
- [x] 7. e2e helper flow, docs, mutmut on access.py, version 0.3.0
- [x] Release v0.3.0 (CI gate on the branch, tag)
- [x] Upgrade wp2 (0.3.0 on 2026-11-26; 0.4.0 on 2026-11-29)

## v0.4.0 — security hardening before the public announcement

Plan: `docs/superpowers/plans/2026-11-26-security-hardening.md`
Spec: `docs/superpowers/specs/2026-11-26-security-hardening-design.md`

- [x] Security review of 0.3.0 (three reviewers; 0 Critical, 0 High, 4 Medium)
- [x] Design doc approved (Reuven, 2026-11-26)
- [x] Implementation plan written
- [x] 1. Rerolls cost a person (a slot never redraws someone voided for it)
- [x] 2. The owner sees the history (Audit events admin, undo/void counts)
- [x] 3. One person per mailbox (`+tag` and IDNA email key)
- [x] 4. Entry window (conference dates only) and per-network entry cap
- [x] 5. Password rules and per-account login limit
- [x] 6. No early starts for helpers (15 minutes; owner confirms)
- [x] 7. App-side smaller fixes (debug key, X-Forwarded-For, CSV, images, logging, admin action)
- [x] 8. Drip fixes (lease timing, 429 backoff, deadline, first name)
- [x] 9. Deploy fixes (snapshot age, key rotation, PostgreSQL log, systemd)
- [x] 10. Docs, privacy text, probe re-run, mutation testing, e2e, version 0.4.0
- [x] Release v0.4.0 (CI gate on the branch, tag) and deploy to wp2

## v0.5.0 — prizes, not books

Plan: `docs/superpowers/plans/2026-11-29-generic-prizes.md`
Spec: `docs/superpowers/specs/2026-11-29-generic-prizes-design.md`

- [x] Design doc approved (Reuven, 2026-11-29)
- [x] Implementation plan written
- [x] 1. `Book` → `Prize` in the code; table and columns keep 0.4 names (state-only migration)
- [x] 2. Drip events carry `prize_title`, keep `book_title`
- [x] 3. Pages, flyer, admin and comments say prize; pin test
- [x] 4. Guides, README, package description; 0.5 upgrade notes
- [x] 5. Version 0.5.0, mutmut on changed modules
- [x] Release v0.5.0 (CI gate on the branch, tag)
- [x] Upgrade wp2 when Reuven is ready

## v0.5.1 — small fixes before the announcement

- [x] Deploy waits out the app's cold start instead of timing out (up.sh /health)
- [x] Wording pin test also catches a lone "printed" (meaning a kind of prize)
- [x] Test: the migrations match the models (`makemigrations --check`)
- [x] Test: the admin labels a prize's image "Picture"
- [x] Upgrade notes: after a rollback to 0.4, `remove_stale_contenttypes` tidies the leftover entry
- [x] Version 0.5.1, CI gate on the branch, tag
- [x] Upgrade wp2 (with Reuven's go-ahead)

## v0.5.2 — security upgrade before the HR conference (Thursday 2026-12-24)

- [x] Django 6.1.4: fixes 7 Dependabot alerts (1 critical: SQL injection via `__in`/`__range`)
- [x] Apply Dependabot's other PRs: httpx 0.29, hypothesis, mutmut, pytest-testmon, setup-uv
- [x] Version 0.5.2, CI gate (unit + e2e) on the branch, merge, tag; 0 open alerts
- [x] Upgrade wp2 (Reuven's go-ahead: 2026-12-22)
- [ ] Pillow alert #8 (ImageMath crash, no fix released yet): upgrade when one ships.
  Ruling 2026-12-22: not reachable. The app imports only Image, ImageOps and
  ImageSequence (validators.py), never ImageMath; ships no release on its own
- [x] Dependabot PRs #6 and #8: hypothesis 6.177.1, pytest-testmon 2.4.2 (dev only)
- [ ] Dependabot alert #8, Pillow ImageMath (moderate): no fixed release yet, and
      not reachable, since the app never uses ImageMath. Upgrade when one is out.
- ~~Reuven: UptimeRobot check~~ Declined 2026-12-22: the conference runs a few hours
  and Reuven watches the site himself; an alert wouldn't change what he can do

## v0.6.0 — Hebrew, per-conference texts, booth fixes (for hrus-2026, Thu 2026-12-24)

Found in the 2026-12-22 evening test. Decisions (Reuven, 2026-12-22): each conference
picks its language, English is the default, every attendee page has an
English / עברית switch; hrus-2026 is Hebrew, physical prizes only, no newsletter.

- [x] Each conference: language (English default, or Hebrew), its own follow-up
      checkbox text, newsletter checkbox (site-wide text / none / its own text),
      and "Use Drip" (on by default; off = nothing sent, codes shown at the booth)
- [x] Attendee pages in the conference's language, with a switch: entry, thanks,
      not open, closed, rate limits, privacy; the flyer and booth display follow
      the conference's language; Hebrew pages right to left. Booth and admin stay English
- [x] Hebrew translations (Claude drafts; Reuven reviews before the dry run)
- [x] Privacy page in plain words, no placeholder when there is no note; the
      owner's note gets an optional Hebrew version. Draft notes for Reuven
- [x] A drawing's cutoff is the moment Start is tapped (was: the earlier of
      the scheduled time and Start, which left out late-starting drawings' crowd)
- [x] Plain wording when nobody is left to draw
- [x] Booth page refreshes itself and says so while Drip jobs are pending
- [x] A site icon (stops the favicon.ico 404s)
- [x] Version 0.6.0, CI gate (unit + e2e), mutmut on changed modules, tag
- [x] Upgrade wp2 before the Wednesday-morning dry run
- [ ] Reuven: accept or reject Fable's Hebrew suggestions (one real error: the
      maqaf in "%(rest)s ו־%(last)s"), then Claude updates the catalog
- [ ] Reuven: Wednesday dry run, then set up hrus-2026

### Reuven, on the live server, before the next conference

- [ ] A test drawing, start to wrap-up
- [ ] A Drip test send: win a digital prize in that drawing with your own email
- [ ] Optional: switch Drip winner emails from `book_title` to `prize_title`

## v0.6.1 — fixes from the hrus-2026 dry run (Wed 2026-12-23)

- [x] Hebrew lists: "ויום חמישי", not "ו־יום חמישי"
- [x] One drawing reads in the singular (schedule line, prizes heading, flyer)
- [x] Catalog tests catch fuzzy entries and check plural forms
- [x] Flyer QR code scales to its box instead of being cropped (phones couldn't scan it)
- [x] Hebrew wording Reuven chose: flyer lead, opens-on page, presence line, times
- [x] Released and deployed (2026-12-23, commit 4f6d64a)

## v0.6.2 — flyer wording for one physical prize (Wed 2026-12-23)

- [x] One prize title reads in the singular, however many copies
- [x] Presence line says "physical" only when some prizes are digital
- [x] Released and deployed (2026-12-23, commit 2da0822)

## Booth fixes from the hrus-2026 dry run (Wed 2026-12-23)

- [x] An incomplete entry gets a clear answer instead of a dead button
- [x] Booth page: a scheduled drawing says what tapping it does ("Open to
      start"); Reuven looked for "Start drawing" and saw only a date and time
- [x] Booth page on a computer: a QR code that opens the same page on the
      manager's phone (sign-in still required)
- [x] Booth display: countdown to the next drawing; day and time on one line
- [x] Booth display: "Winner" for one name; ten names fit on the screen; logo
- [x] Released and deployed as v0.6.3 (2026-12-23, commit 065792f)
- [x] Booth display: a QR code for the entry page, between drawings
- [x] Released and deployed as v0.6.4 (2026-12-23, commit 0a58238)
- [x] Booth display fits any screen shape (the QR code fell off a 16:10 window)
- [x] Flyer: the logo, and A4 or US Letter as the printer has it
- [x] Released and deployed as v0.6.5 (2026-12-23, commit 7426a8b)
- [x] Fable audit: the display recovers from a swallowed request; a double tap
      on Claimed or Not here counts once
- [x] Released and deployed as v0.6.6 (2026-12-23, commit 44c577b)

### v0.6.7: Hebrew wording

- [x] Shorter presence rule, "סרקו והיכנסו להגרלה" on signs, "היכנסו להגרלה" on the button
- [x] Browser test that Hebrew times read right to left (they already did)
- [x] Released and deployed as v0.6.7 (2026-12-23, commit fc78790)

### v0.6.8: the entry button

- [x] The button works only with a name, a valid email address and a tick
- [x] Released and deployed as v0.6.8 (2026-12-23, commit 43b453d)
- [x] v0.6.9: the hint and error say what people agree to (2026-12-23, commit e8c74b2)
- [x] v0.6.10: the display shows the entry count from 20 (2026-12-24, commit 7f9270c)
- [x] v0.6.11: the display shows only the hour on the day (2026-12-24, commit 57223ce)
- [x] v0.6.12: the prize's picture on the display, and the entry count on the
      booth page (2026-12-24, commit 03eb8f3)
- [x] v0.6.13: display without the conference's name; code, time, picture from
      left to right in Hebrew (2026-12-24, commit 1bcd35a)

### After the conference (Fable audit, 2026-12-23): done in v0.6.14

- [x] By 2027-01-06: the privacy page says web server logs are kept 14 days,
      but Caddy rotates by size only, so they stay far longer. Rotate daily or
      stop logging visitor addresses.
- [x] Caddy: buffer whole request bodies (1 MB cap outside the admin), so a
      slow upload can't hold a worker.
- [x] Install with compiled bytecode, to shorten each restart.
- [x] Failed sign-ins: count per account and network, so a stranger can't lock
      the owner out with ten wrong passwords.
- [x] Thanks page after the last drawing has started: say the entry was too
      late for it, instead of naming a drawing they can't win.
- [x] Starting twice says "already started" in red; make it harmless.
- [x] A friendly, translated page when a phone blocks cookies (403 today).
- [x] Drop invisible direction marks from names instead of refusing them.
- [x] gunicorn's own error log bypasses the redaction filter.

## Later — setup page for people who install their own copy

- [ ] Brainstorm and design a setup page in the app's own style, outside the
      Django admin, for people who install their own copy: first-time install
      settings, then prize, conference and drawing in one guided path.
      Reuven (2026-12-23): "we *must* have a nicer, easier-to-use setup page."
      Prompted by hrus-2026 setup needing a screen-by-screen guide to four
      admin screens. The admin stays for users, audit events and the outbox.
- [ ] Email settings on the setup page, for each installation: mail server,
      security, username, password, From name and address, and a test button.
      Today they are per installation too, but only through `.env` and
      `up.sh` (Reuven, 2026-12-25). Decide in the design how a password typed
      in the browser is stored; it must never be shown again or logged.
- [ ] Time zone defaults to the person's own (the browser's), not empty:
      saving hrus-2026-test failed because none was chosen (Reuven, 2026-12-23).
- [ ] Every drawing time shows its time zone, and "Now" gives the time in the
      conference's zone: in the Drawing admin, "Now" filled in 10:44 (the
      server's UTC) when it was 12:44 in Jerusalem (Reuven, 2026-12-23).
- [ ] Archive a conference: hide it from the booth list and keep its history.
      Today a wrapped-up conference stays listed, and the admin won't delete
      one whose drawing has run (Reuven, 2026-12-23, about hrus-2026-test).
- [ ] Logo upload: preview the chosen image before saving, on white and on
      black, with its size and a warning when it is too small for the big
      screen; show the saved logo too, not just its file name (Reuven,
      2026-12-23: the first upload was 100 x 46 pixels and nothing said so).
- [ ] After a conference: warn when a redirect URL is filled in but the mode
      won't use it ("Show a page", or inheriting a site mode that shows one)
      (Reuven, 2026-12-23: hrus-2026 had the URL saved and no redirect).

## v0.6.14 — audit fixes after the HR conference

- [x] Site icon: a simpler, tilted ticket (Reuven chose it, 2026-12-24)
- [x] The "After the conference" audit list above
- [x] Released and deployed (2026-12-24, commit f954b92)

## Ideas from the HR conference booth (Reuven, Thu 2026-12-24)

To consider, not agreed: each needs a design conversation before any code.

- [x] **Email winners who aren't at the booth, with a time to come by.** Built
      in v0.7.0; when the time passes, the organizer decides.
      Reuven ran the drawing early and few people were there. An option to
      email the physical winners: "you won; come to the booth before 16:00".
      To settle:
      - what happens at the deadline: a redraw, or the organizer decides
      - who sends it: settled (Reuven, 2026-12-25), the app itself, through an
        ordinary email account; see "The app's own email" below
      - the entry form's wording: it promises one email after the conference,
        and the signs say winners must be at the booth
- [ ] **Instant win: everyone who comes to the booth leaves with a prize.**
      The more important of the two; seen at another booth. People scan a QR
      code, give their details, watch a wheel spin on their phone and learn at
      once what they won. Prizes, physical or digital, come out of a limited
      stock that runs down during the day: mostly hats and T-shirts, a few
      expensive ones. The organizer gets the lead and a record of who won what,
      and nobody has to come back for a drawing.
      Could reuse: conferences, entry form, prizes with quantities, code
      pools, export, wrap-up. New: a prize drawn per person at entry, not for
      everyone at a set time. To settle:
      - odds: by remaining stock, or big prizes spread over the day so they
        don't all go in the first hour
      - what people get when the stock runs out
      - one spin each: a made-up email address must not buy another, which
        matters far more when the prize is immediate
      - handing over a physical prize: the phone shows what was won, staff
        mark it given, and a screenshot can't collect it twice. Both sides see
        it (Reuven, 2026-12-25): the winner's phone shows the prize and a short
        code, then "Collected"; the operator's control panel lists prizes to
        hand over, with the same codes
      - two phones at once must never win the same last item; the server picks
        and the wheel only shows it
      - the rules for games of chance where it's used, before an expensive prize
      Suggested design (Claude, 2026-12-24; Reuven is thinking it over):
      - everyone wins something at once, from a base prize that can't run out
        (Reuven, 2026-12-25: for their booths, a discount on the first n months
        of LernerPython, n set per conference; existing subscribers choose a
        free ebook instead)
      - mid-size prizes released at secret moments spread over the day, each
        won by the next person to spin; no guessing attendance to set odds
      - every spin also enters an end-of-day drawing for the grand prize, whose
        winner is emailed, so it stays winnable until closing
      Grand prize: the organizer picks one of two ways (Reuven, 2026-12-24,
      leaning strongly toward b):
      - (a) an instant win at a random moment in a set window, say 10:00 to
        15:00. To settle: if nobody spins between that moment and the end of
        the window, the prize could fall back to (b)
      - (b) a separate, follow-up drawing among the people who already won
        something. Suggested default, and first to build: close to today's
        drawing, but `eligible_entrant_ids` leaves out earlier winners, so this
        drawing must let them in. The winner is told by email and has a set
        time to accept, in days and hours, chosen by the organizer; after that
        the app tells the organizer, who draws the next winner; it never
        redraws by itself (Reuven, 2026-12-25)
      Reuven's possible prizes; the point is a variety:
      - digital: ebook coupons; Bamboo Weekly or LernerPython subscriptions of
        different lengths
      - physical: copies of the books, T-shirts, hats, bags, water bottles,
        USB cables
      - grand prize: a day-long course of the winner's choice for their company
        (suggested: a winner whose employer can't accept it may swap it for
        something personal)
- [ ] **v0.7.0: the app's own email, through an ordinary account (SMTP).**
      Design approved 2026-12-25; plan: docs/superpowers/plans/2026-12-25-winner-email.md.
      Agreed with Reuven, 2026-12-25; Drip becomes optional.
      - [x] Built on `release/v0.7.0`, with docs/email-setup.md
      - [x] The mail account is in `.env` (`CD_MAIL_*`) and on the server, 2026-12-25
      - [x] Merged, tagged and deployed 2026-12-25
      - [x] Test from the live site, 2026-12-25: the booth email arrived; the
            digital one was refused as phishing (550 5.7.1)
- [ ] **v0.7.1: emails that don't look like a scam.** Agreed with Reuven,
      2026-12-25.
      - [x] New built-in wording in both languages, signed with the owner's name
      - [x] The mail server's error code on the booth page and in the log
      - [ ] Reuven approves the wording
      - [ ] Reuven picks a sending service; don't test through the Rackspace
            mailbox again
      - [ ] Merge, tag, deploy, and test through the new service

## Open-source release

Before the public announcement (agreed with Reuven, 2026-12-23). The repository
itself is already public (checked 2026-12-25); a first search of its history
found no API keys, private keys or passwords.

- [ ] Scan the whole Git history, every branch and tag, for secrets and
      personal details; publishing exposes old commits too. Decide with Reuven
      what to do about anything found (rewriting history needs their OK).
- [ ] Review TODO.md, docs/ (specs and plans included), deploy/ and tests for
      Reuven's server, conferences and conversations; move or generalize them.
- [x] License: AGPL-3.0-or-later from v0.7.0 (Reuven, 2026-12-25); htmx (0BSD)
      and the direct dependencies are compatible. Earlier versions stay MIT.
- [ ] README for strangers: what it does, who it's for, screenshots, quick
      start, and where to report bugs and security problems.
- [ ] Install on a fresh server by following only the written instructions,
      done by someone other than Reuven.
- [ ] The setup page is finished, and no security alert is open.

Paid hosting (Reuven, 2026-12-25): the app stays open source with every
feature. The paid plan is the same app, hosted, for a monthly or annual fee.

After the launch, or whenever ready:

- [ ] Email systems besides Drip (Reuven, 2026-12-23). Design first: one
      small provider interface behind the existing outbox (who entered, who
      won, newsletter consent), with Drip as its first user. Then:
      - Kit (formerly ConvertKit): Reuven's first choice
      - Mailchimp: suggested, the one most organizers will already have
      - a signed webhook: suggested, reaches Zapier, Make, n8n and home-grown
        systems without an integration for each
      - later, on request: MailerLite, Brevo, Buttondown, ActiveCampaign
      Check each one's current API, consent rules and tag support when
      designing. CSV export stays the route for everyone else.
- [ ] Translations into Spanish, French and German, alongside English and
      Hebrew (Reuven, 2026-12-23). Each needs a full catalog (singular and
      plural forms included), a switch entry, and a native speaker's review:
      the Hebrew first draft read stiffly until Reuven reworded it.

## Move from wp2 to haifa (Reuven, 2026-12-25)

- [x] Remove the test conference; update and restart wp2
- [x] haifa runs Caddy instead of Apache, with every existing address checked
- [x] v0.6.14 installed on haifa from a fresh backup; rows, pictures and pages
      match wp2's
- [x] DNS: `drawing.lernerpython.com` to 192.34.57.12 (Reuven, in Hover)
- [x] Afterward: check wp2's copy got no new rows, stop it, check the live site
- [ ] Update the tests' and docs' mentions of wp2 where they mean the server
- [ ] Delete wp2 one or two weeks later, once nothing points at it (Reuven)
