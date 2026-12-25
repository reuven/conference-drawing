# Email to winners, sent by the app (v0.7.0): design

Status: draft for Reuven's approval, 2026-12-25. Reuven chose the approach (a
second kind of job in the existing outbox). Items marked *(call)* are Claude's
proposals. Earlier specs stay the authority for everything not changed here.

## Why

Without Drip the app can't tell a winner anything: digital codes only appear on
the booth page, and a physical winner who has walked away is simply "Not here".
Reuven ran a drawing with few people present and wanted to write to the
winners. Instant prizes and the grand prize, planned next, both depend on
email. An open-source user can't be expected to have Drip, but has an email
account.

**Success:** someone with only an ordinary email account can run a drawing in
which every winner hears from the app, and can see that each email went out.

## Goals

1. Digital winners get their code by email, sent by the app.
2. The operator can email a physical winner who isn't at the booth: come by a
   given time.
3. A test button that says in plain words what is wrong.
4. A mail failure never slows or breaks a drawing, and is never silent.

**Not in this release:** newsletters or email to people who didn't win; the
wheel; the accept button and automatic deadlines of the grand prize; HTML
email; reading bounces or replies; per-conference accounts; other providers.

**It would be a failure if** a winner got two emails about one prize, a
password showed up in a log or page, or the booth waited on a mail server.

## Approaches considered

1. **A second kind of job in the outbox (chosen).** Queueing in the draw's
   transaction, leases, retries and the retry button already exist.
2. **A general provider plug-in system first.** Better for many services, but
   designed before the second one has been tried. Not ruled out by 1.
3. **Send during the request.** Least code, but a slow server freezes the booth
   and a failure loses the email. Also impossible as deployed: the web service
   may open no internet connections (`RestrictAddressFamilies=AF_UNIX`).

## Settings

In `.env`, never in the database or admin: `CD_MAIL_HOST`, `CD_MAIL_PORT`,
`CD_MAIL_USERNAME`, `CD_MAIL_PASSWORD`, `CD_MAIL_FROM`, `CD_MAIL_SECURITY`
(`starttls`, the default, or `ssl`). The port defaults to 587 or 465.

- Django 6.1's `MAILERS` setting, not the deprecated `EMAIL_*` ones. Timeout
  10 seconds per network step.
- Email is on when host and from address are set. `manage.py check` refuses a
  half-set or malformed configuration, naming the variable, never its value.
- There is no unencrypted option, except to a loopback host in debug *(call)*.
- `deploy/up.sh` and `install.sh` carry these to the server as they do the Drip
  keys. New page `docs/email-setup.md`, including app passwords and daily
  sending limits.

## Who emails the winners

`Conference.winner_email`: **This app**, **Drip**, or **Nobody**.

- Existing conferences get Drip, or Nobody where Use Drip is off, so nothing
  changes for them. The admin form offers "This app" for a new conference when email is configured, else Drip.
- One function decides the sender for a conference, as `drip_for` does for
  Drip. If the chosen sender isn't configured, codes show at the booth.
- **Use Drip** still governs wrap-up (newsletter and tags). With it off,
  choosing Drip for winners is refused when saving.
- With "This app", no `Won raffle prize` event goes to Drip. Wrap-up is
  unchanged.
- Changing the choice never re-sends anything. App emails still queued when
  the conference stops using the app, or the mail settings are removed, are
  retired as failed (`MailOff`), so they can't block deleting entrants. Drip
  events already queued still go out: each is that winner's only email.

## The emails

Plain text, one recipient each, in the conference's language. The recorded
entry doesn't hold the language the person read, so it can't be used.

| Email | When | Built-in text says |
|---|---|---|
| Digital prize | queued in the draw's transaction | what they won, the code, the link, the conference |
| Come to the booth | the operator taps the button | what they won, come by {deadline}, where the booth is |

Both end: "You're getting this because this address was entered in the drawing
at {conference}. If that wasn't you, ignore this email."

- The owner can replace each subject and body, per conference; blank uses the
  built-in text. Placeholders: `{name}`, `{prize}`, `{code}`, `{link}`,
  `{conference}`, `{booth}`, `{deadline}`. Saving refuses an unknown one, a
  digital text without `{code}` (`{link}` is optional), and a booth text
  without `{deadline}`. Substitution is literal, one pass: a name containing `{code}`
  stays as typed. No `str.format`.
- `{name}` goes through the existing `safe_first_name`; with no usable name the
  greeting has none. Subjects are one line.
- The job stores the pick's id and the deadline, not the address or text. The
  worker builds the email when it sends, so the outbox gains no personal data.
- If, by then, the pick is void, marked Not here, or (for a booth email)
  claimed, the job is retired unsent as `NoLongerNeeded` and isn't counted as a
  failure.
- A booth email still unsent at its deadline is retired as `TooLate`: nobody
  is told at 18:00 to come by 16:00.

## At the booth

- **Email winner** on each pending physical pick, for owners and helpers. It
  asks for a time, defaulting to an hour from now rounded up to the next
  quarter hour *(call)*, in the conference's time zone. A past time is refused.
- The pick stays pending and shows "Emailed. Come by 16:00". After the time it
  shows "Time's up", and the operator taps **Not here** to redraw. Nothing
  redraws by itself. Claimed works before and after the deadline.
- One sent email per pick *(call)*: a second tap, or a second phone, changes
  nothing. If the email failed or was too late, the operator can send again
  with a new time.
- **Waiting must not block the next drawing.** Two drawings are never open at
  once; that database rule stays. Instead, **Close** now works when every
  pending pick has been emailed. The drawing is then finished with prizes
  waiting: the display moves on, and the next drawing can start.
- Pending picks in a finished drawing can still be marked, there or from a
  "Prizes waiting" list on the conference page. Not here redraws from that
  drawing's original entrants; the new winner can be emailed or marked too.
  The awarded count is kept up to date. Wrap-up still refuses while any prize
  is waiting.
- **Nobody wins twice.** Someone with a waiting prize can't be drawn in another
  drawing; after Not here they can, as today. A redraw takes the conference
  lock, as starting does.
- **Undo** on such a pick returns it to waiting without reopening the drawing.
  Undoing Not here is refused once the replacement has been emailed, or if the
  first winner has since been drawn elsewhere. Other undo rules are unchanged.
- Every pick with an email shows Sending, Sent or Failed. On Failed, the booth
  shows a digital code as it does without Drip. "Sent" means the mail server
  took it, and the docs say so.

## The test

**Send me a test**, owner only, on the conference page. It queues both emails
with sample values to the signed-in owner's own address. The page refreshes
until each result is in, then shows one of: sent; wrong username or password;
can't reach the server (the host may block email ports); the certificate
doesn't match; the server refused the from address; the server refused the
message. Raw server replies are never shown or logged, since they can contain
addresses.

## The worker

The same worker and systemd unit, still called `drip_worker` so that upgrades
need no unit change *(call)*. It handles two independent lanes, Drip and email.

- Each lane claims only its own jobs and waits out its own throttling, so
  trouble in one doesn't hold up the other. Either may be unconfigured.
- `DripOff` retires only Drip jobs. Today's rule would wrongly retire email.
- Retried: network errors, 4xx replies, a rejected sign-in, and known
  over-the-daily-limit replies (such as 550 5.4.5). Permanent: other 5xx.
  Backoff and the attempt limit are as for Drip.
- Delivery is at least once. The Message-ID is fixed per job, so mail programs
  can drop a rare duplicate.
- An attempt must finish within the 2-minute lease: a total limit of 45 seconds
  *(call)*, which also fits the unit's 60-second stop limit.
- Logs: job ids, counts and error classes only.

## What entrants are told

When winners are emailed, by the app or Drip, the form adds after the owner's
own text: "If you win, we'll email you about your prize." It is recorded with
the wording the person agreed to. The privacy page and admin guide say the same.

## Data

Migrations only add columns, with database defaults: `winner_email`, the four
text fields, a nullable link from job to pick, and the pick's "come by" time;
plus the outbox's new kind and one data step (Nobody where Use Drip is off).
Version 0.6 runs on the new schema, so a rollback needs no database step. After
one, email jobs still queued would fail, visibly, and 0.6 can't mark a prize
waiting in a finished drawing.

Deleting entrants still waits for pending jobs of both kinds, and removes the
links and "come by" times with the picks. The export gains no column.

## Testing

The usual battery: tests first, 100% coverage, properties, mutation tests on
the changed modules. In particular:

- a real local SMTP server in tests, with TLS, including a rejected sign-in, a
  hang and a refused recipient; never a real host
- properties: substitution never raises and never expands inserted values; no
  typed name or prize title adds a header or a line to the subject
- a redraw in a closed drawing while another starts, over two real connections:
  no double winner
- an end-to-end run at the booth, in both languages
- before release: one real test email from haifa, sent by Reuven

## Release

0.7.0, with this alone. The setup page, until now called v0.7, follows the
instant prizes and grand prize and gets a later number.
