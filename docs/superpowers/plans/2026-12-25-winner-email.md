# Email to winners (v0.7.0) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The app emails winners itself, over an ordinary SMTP account, and a drawing can close with prizes waiting for winners who were emailed.

**Architecture:** A `raffle/mail/` package (config, wording, SMTP client, queueing) beside `raffle/drip/`. Email is a new job kind in the existing outbox; the worker runs one pass per lane, Drip and mail. The drawing service learns to finish with emailed picks still pending and to mark them afterward.

**Tech Stack:** Django 6.1 (`MAILERS`), smtplib through Django's SMTP backend, PostgreSQL, pytest, Hypothesis, aiosmtpd and trustme (dev only), Playwright.

**Spec:** `docs/superpowers/specs/2026-12-25-winner-email-design.md`

## Global Constraints

- Branch `release/v0.7.0`. Tiny commits, one concern each, pushed after committing, each ending with:
  `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>` and
  `Claude-Session: https://claude.ai/code/session_017oeMyYSivFdLP3ckhVZgog`.
- Before each commit: `uv run ruff format`, `uv run ruff check`, `DJANGO_DEBUG=1 uv run mypy src tests`, the touched tests. Coverage 100%.
- Tests run only through `~/.local/bin/testslot` (`--light` for unit tests; at most 3 runs, one heavy). Never xdist. No test may reach a real mail host.
- Settings: `CD_MAIL_HOST`, `CD_MAIL_PORT` (587 for starttls, 465 for ssl), `CD_MAIL_USERNAME`, `CD_MAIL_PASSWORD`, `CD_MAIL_FROM`, `CD_MAIL_SECURITY` (`starttls` default, `ssl`; `none` only for a loopback host with DEBUG). 10 s per network step, 45 s per attempt.
- Never in a log, page, exception text shown to people, or job row: the password, an address, a name, a raw server reply.
- Migrations add columns with `db_default`; 0.6.14 must run on the result.
- People-facing words avoid "book" and "cover" (`tests/test_wording.py`). Attendee text is translated to Hebrew; admin and booth stay English. US English.

## Review Focus

1. A `{code}` or `{deadline}` typed as an entrant's name or prize title gets expanded → Task 3, `test_values_are_never_expanded`.
2. The mail server hangs forever or drips bytes → Task 4, `test_a_server_that_never_finishes_is_cut_off`.
3. Drip off, or Drip throttling, stops winner email → Task 5, `test_drip_off_leaves_mail_jobs_alone`, `test_a_throttled_drip_lane_does_not_delay_mail`.
4. A redraw in a closed drawing races a new drawing's Start → Task 7, `test_racing_redraw_and_start_never_picks_one_person_twice`.
5. The deadline crosses midnight or a clock change, or the phone is in another zone → Task 8, `test_deadline_is_read_in_the_conference_zone`, `test_deadline_after_midnight_names_the_day`.

---

### Task 1: Mail settings and checks

**Files:** Create `src/conference_drawing/raffle/mail/{__init__,config}.py`, `tests/test_mail_config.py`; modify `settings.py`, `raffle/apps.py` (import so the check registers).

**Interfaces:**
- Produces: `MailSettings(BaseModel)` with `host: str`, `port: int`, `username: str`, `password: SecretStr`, `from_address: str`, `security: Literal["starttls","ssl","none"]`; `mail_settings() -> MailSettings | None` (None when host or from address is missing); `check_mail_settings(**kwargs) -> list[CheckMessage]`, ids `conference_drawing.E003` (half set), `E004` (malformed). `settings.MAILERS = {"default": {...}}` with the SMTP backend and `timeout: 10` when configured; when not, the dummy backend.

- [ ] **Step 1: Failing tests:** default port per security; None when unset; half-set (host without from; username without password) gives E003 naming the variable; bad port, unknown security, `none` for a non-loopback host or without DEBUG, and a from address with a newline give E004; `"hunter2-secret"` as password appears in no message, `repr` or `str`.
- [ ] **Step 2: Run, expect FAIL** (`ModuleNotFoundError`): `~/.local/bin/testslot --light uv run pytest -q -p no:cacheprovider --no-cov tests/test_mail_config.py`
- [ ] **Step 3: Implement.** The from address may be `Name <address>`; validate the address part.
- [ ] **Step 4: Run, expect PASS**, plus `tests/test_settings.py`. **Step 5: Commit** (settings; check).

### Task 2: Columns and the choice of sender

**Files:** Modify `raffle/models.py`, `raffle/admin.py`; create migrations `0020_winner_email.py`, `0021_winner_email_nobody.py`; create `raffle/mail/sender.py`; tests `test_models.py`, `test_admin.py`, `test_migrations_sql.py`, `test_migrations_backfill.py`, new `test_mail_sender.py`.

**Interfaces:**
- `Conference.WinnerEmail(TextChoices)`: `APP="app"`, `DRIP="drip"`, `NOBODY="nobody"`. Fields on Conference: `winner_email` (`db_default="drip"`), `digital_subject`, `digital_body`, `booth_subject`, `booth_body` (blank, `db_default=""`).
- `Pick.come_by: DateTimeField(null)`; `OutboxJob.pick: FK(Pick, null, SET_NULL)`; `OutboxJob.Kind.MAIL="mail"`; `OutboxJob.Status.SKIPPED="skipped"`.
- `winner_sender(conference) -> Conference.WinnerEmail`: the chosen sender if it's configured (`mail_settings()`, or `drip_for`), else `NOBODY`.

- [ ] **Step 1: Failing tests:** `winner_sender` over the full table of choice × mail configured × Drip configured × `use_drip`; `clean()` refuses `DRIP` with `use_drip=False`; the admin add form starts at `app` with mail configured and `drip` without, and the change form never alters the stored value; the backfill turns `use_drip=False` rows, and only those, to `nobody`; an INSERT that omits the new columns (as 0.6 would) succeeds.
- [ ] **Step 2: Run, expect FAIL. Step 3: Implement**, renaming the admin section "Language, wording and email". **Step 4: PASS. Step 5: Commit** in seams: conference columns, pick and job columns, backfill, sender, admin.

### Task 3: Wording

**Files:** Create `raffle/mail/wording.py`, `tests/test_mail_wording.py`; modify `Conference.clean`, `locale/he`.

**Interfaces:**
- `PLACEHOLDERS = frozenset({"name","prize","code","link","conference","booth","deadline"})`.
- `fill(template: str, values: Mapping[str, str]) -> str`: one `re.sub` pass over `\{(name|…)\}`.
- `check_template(text: str, *, required: str) -> None`: `ValidationError` for an unknown `{word}` or a missing required one.
- `Rendered(NamedTuple)`: `subject: str`, `body: str`. `digital_email(pick) -> Rendered`, `booth_email(pick, come_by) -> Rendered`, `sample_email(conference, kind) -> Rendered`, each under the conference's language.
- `format_deadline(come_by, conference, *, now) -> str`: `16:00` today, `Sunday 27 December, 16:00` otherwise, in the conference zone and language.

- [ ] **Step 1: Failing tests:** known-answer built-in English and Hebrew emails, including the "If that wasn't you, ignore this email." ending; the ending is appended to owner-written bodies too; no greeting name when `safe_first_name` gives None; pooled and shared codes, and no link line without a link; `check_template` (digital needs `{code}`, booth needs `{deadline}`, `{cod}` refused by name, blank allowed). Properties: `test_values_are_never_expanded` (for any values, `fill` equals a split-and-join over the template), `fill` never raises, the subject never holds a line break or control character for any name or title.
- [ ] **Step 2: FAIL. Step 3: Implement. Step 4: PASS**, plus `test_translations.py`, `test_wording.py`. **Step 5: Commit** (fill and check; English; Hebrew; `clean`).

### Task 4: The SMTP client

**Files:** Create `raffle/mail/client.py`, `tests/smtp_server.py`, `tests/test_mail_client.py`; `uv add --dev aiosmtpd trustme`.

**Interfaces:**
- `Failure(TextChoices)`: `LOGIN`, `UNREACHABLE`, `CERTIFICATE`, `SENDER`, `REFUSED`, `BUSY`, each labeled with the plain explanation from the spec's test section (BUSY: "The mail server asked us to wait, or its daily limit is used up.").
- `MailError(Exception)`: `failure: Failure`, `retryable: bool`; its text is the failure's name only, raised `from None`.
- `send(to: str, email: Rendered, *, message_id: str, deadline: float = 45) -> None` through `mailers["default"]`.

- [ ] **Step 1: Failing tests** against a local aiosmtpd over real STARTTLS and SSL (trustme CA): delivered with the right recipient, subject and UTF-8 Hebrew body, and the given Message-ID; a rejected sign-in → LOGIN, retryable; a closed port → UNREACHABLE, retryable; an untrusted certificate → CERTIFICATE, retryable; 4xx → BUSY, retryable; `550 5.4.5` → BUSY, retryable; other 5xx on MAIL FROM → SENDER, on the recipient or data → REFUSED, both permanent; `test_a_server_that_never_finishes_is_cut_off` (one byte a second, deadline 1 s in the test → UNREACHABLE); no error's `str`, `repr` or `__cause__` holds the address or reply.
- [ ] **Step 2: FAIL. Step 3: Implement.** The overall deadline is a `threading.Timer` that shuts the connection's socket down, so a late send can't complete behind our back. **Step 4: PASS. Step 5: Commit** (test server; happy path; failures; deadline).

### Task 5: Two lanes in the outbox

**Files:** Modify `raffle/drip/outbox.py`, `management/commands/{drip_worker,outbox_status}.py`; create `raffle/mail/queue.py`, `tests/test_mail_queue.py`; tests `test_outbox.py`.

**Interfaces:**
- `claim_due(*, now, limit, kinds: Collection[OutboxJob.Kind]) -> list[int]`; `process_due` takes a `Lane(kinds, send)`; each lane retires its own switched-off jobs (`DripOff`; `MailOff` when `winner_sender(conference) != APP`).
- `queue.enqueue_digital(pick, *, now)`, `queue.enqueue_booth(pick, come_by, *, now)`, `queue.enqueue_test(conference, user, *, now) -> list[OutboxJob]`. Payload: `{"email": "digital"|"booth"|"test-digital"|"test-booth"}`, plus `"user": <id>` for a test. Addresses are looked up at sending. `MailOff` doesn't apply to tests unless mail is unconfigured.
- `queue.send_job(job) -> None`; raises `Skip(reason)` for `NoLongerNeeded` (void, Not here, claimed for a booth email, or the pick is gone) or `TooLate`, recorded as `SKIPPED` with that reason in `last_error_class`. A `MailError` records its failure name there.

- [ ] **Step 1: Failing tests:** `test_drip_off_leaves_mail_jobs_alone`; `test_a_throttled_drip_lane_does_not_delay_mail`; every skip reason; `MailOff` when the choice changes or settings go; the Message-ID is the same on a retry; payloads and logs hold no address or name; the worker runs with only mail, only Drip, both, or neither configured; one lane raising doesn't stop the other; the lease outlasts 45 s. All existing Drip tests still pass.
- [ ] **Step 2: FAIL. Step 3: Implement. Step 4: PASS. Step 5: Commit** (lanes refactor, tests unchanged; mail queue; worker; status command).

### Task 6: Digital winners

**Files:** Modify `raffle/views/booth.py`, `_pick_row.html`; tests `test_booth_views.py`, `test_outbox.py`.

**Interfaces:** `mail_state(pick, job) -> Literal["", "sending", "sent", "failed", "late"]` on `RowView.mail`. The booth's digital hand-off goes to `queue.enqueue_digital`, `enqueue_won_prize` or nothing, by `winner_sender`.

- [ ] **Step 1: Failing tests:** each sender queues exactly one job, or none, and never both kinds; a failing enqueue rolls back the pick; the code shows for `NOBODY` and for a failed app email, not while sending or after sent; the drawing page refreshes every 5 s while sending; the request opens no socket.
- [ ] **Step 2: FAIL. Step 3: Implement. Step 4: PASS. Step 5: Commit.**

### Task 7: Closing with prizes waiting

**Files:** Modify `raffle/draw.py`, `raffle/eligibility.py`; tests `test_draw.py`, `test_eligibility.py`.

**Interfaces:**
- `close_drawing` refuses only if a pending physical pick has `come_by` null: "Mark or email every winner first."
- `mark_claimed` and `mark_not_here` accept a pending pick in an OPEN or FINISHED drawing, lock the conference first, and recompute `awarded_count` when finished. `closed_at` doesn't change.
- `eligible_entrant_ids` also excludes a pending pick anywhere in the conference.
- `UndoRule`: in a drawing closed by the owner, a pick with `come_by` set may be undone without reopening it. Undoing Not here is refused when the replacement has `come_by` ("The replacement has already been emailed.") or the first winner holds a live pick elsewhere ("They have since won another prize.").

- [ ] **Step 1: Failing tests** for each rule above; that the display shows the next drawing while a prize waits; that wrap-up refuses; and `test_racing_redraw_and_start_never_picks_one_person_twice` with the file's `_race` helper. Extend `DrawProperty` with emailing, closing and late marking: no entrant ever holds two live picks, each slot has at most one, and `awarded_count` equals the winning picks.
- [ ] **Step 2: FAIL. Step 3: Implement. Step 4: PASS. Step 5: Commit** (eligibility; close; late marks; undo; property).

### Task 8: Email winner, and the waiting list

**Files:** Modify `raffle/draw.py`, `raffle/views/booth.py`, `urls.py`, `_pick_row.html`, `conference.html`; tests `test_booth_views.py`, `test_booth_access_crawler.py`, `test_draw.py`.

**Interfaces:**
- `draw.email_winner(pick, come_by, *, now, enqueue) -> bool`: under the pick's lock; False when an email is already queued or sent; `DrawingError` if not pending, not physical, `come_by <= now`, or the sender isn't APP. A failed or late email may be sent again.
- `timezones.default_deadline(now, zone) -> datetime` (an hour on, up to the next quarter) and `parse_deadline(value, zone)` for a `datetime-local` value.
- Route `booth/pick/<int:pk>/email/` named `booth-email-winner`, POST, owners and helpers.
- `conference_page` context `waiting`: pending picks with `come_by`, soonest first.

- [ ] **Step 1: Failing tests:** two taps queue one email; past, malformed and nonexistent local times are refused in words; `test_deadline_is_read_in_the_conference_zone`; `test_deadline_after_midnight_names_the_day`; the default at 14:00, 14:01 and 23:30; the row says "Emailed. Come by 16:00", then "Time's up"; the waiting list links to the drawing; a foreign conference's helper gets 404; no button unless the sender is APP.
- [ ] **Step 2: FAIL. Step 3: Implement. Step 4: PASS. Step 5: Commit** (service; time helpers; view; list).

### Task 9: Send me a test

**Files:** Modify `raffle/views/booth.py`, `urls.py`, `conference.html`; tests `test_booth_views.py`, crawler.

**Interfaces:** Route `booth/<slug>/test-email/` named `booth-test-email`, POST, owner only. The page shows the two latest test jobs' results using `Failure` labels.

- [ ] **Step 1: Failing tests:** goes only to the signed-in owner's address; an owner with no address is told to add one; pressing again while one is pending queues nothing; every `Failure` shows its label and never the address; it doesn't count toward winners' failed emails; a helper gets 404; the page refreshes while pending.
- [ ] **Step 2: FAIL. Step 3: Implement. Step 4: PASS. Step 5: Commit.**

### Task 10: What entrants are told, and deletion

**Files:** Modify `raffle/forms.py`, `entry.html`, `privacy.html`, `locale/he`, `raffle/deletion.py`, booth and wrap-up wording that says "Drip" for both kinds; tests `test_forms.py`, `test_hebrew_wording.py`, `test_deletion.py`, `test_wrapup.py`.

- [ ] **Step 1: Failing tests:** "If you win, we'll email you about your prize." follows the owner's text on the form, in the page's language, when `winner_sender` isn't NOBODY, and is absent otherwise; `followup_ack_text` records both sentences as shown; deletion waits for pending mail, removes failed jobs and leaves no `pick` link; wrap-up works with mail alone and sends nobody anything through it.
- [ ] **Step 2: FAIL. Step 3: Implement. Step 4: PASS. Step 5: Commit** (form; Hebrew; deletion).

### Task 11: Deploy and docs

**Files:** Modify `deploy/up.sh`, `deploy/remote/{install,stop}.sh`, the worker unit's comments; `docs/{admin-guide,booth-staff-guide,drip-setup,server-setup}.md`, README; create `docs/email-setup.md`; tests `tests/deploy/*`.

- [ ] **Step 1: Failing tests:** each `CD_MAIL_*` key travels as the Drip keys do: only through stdin, never in an argument or output, replaced when changed, kept when absent; a password with `#`, `$`, quotes and spaces survives the round trip into Django's settings; `stop.sh`'s message fits both kinds.
- [ ] **Step 2: FAIL. Step 3: Implement. Step 4: PASS. Step 5: Write the docs**, with "sent means the mail server took it", app passwords, daily limits and blocked ports. Check each provider fact against its current documentation. **Step 6: Commit.**

### Task 12: End to end, mutation, release candidate

- [ ] **Step 1: e2e** (`tests/e2e/test_winner_email.py`, heavy slot): English and Hebrew runs with the local SMTP server and the real worker: enter, draw, email an absent winner, close, start the next drawing, redraw, and read the messages received. Phone and desktop widths.
- [ ] **Step 2: Mutation:** add `*/raffle/mail/{config,sender,wording,queue}.py` to `only_mutate`; run `mutmut` on them, `draw.py` and `eligibility.py` with `--max-children 2`; close real gaps.
- [ ] **Step 3:** Bump to 0.7.0, `uv lock`, push, run CI on the branch, read it job by job.
- [ ] **Step 4:** Whole-branch review by a fresh reviewer; fix Critical and Important findings.
- [ ] **Step 5: Stop.** Merging, tagging, deploying and the one real test email from haifa each need Reuven's go-ahead, and the mail account's settings in `.env`.
