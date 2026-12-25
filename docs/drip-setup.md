# Setting up Drip

The app can hand its entrants to Drip, a marketing-email service. It records events and tags in your
[Drip](https://www.drip.com/) account, and two workflows that you build in
Drip send the messages. (To email winners without Drip, see
[Setting up email](email-setup.md); the two also work together.) This page lists exactly what the app sends, then the
two workflows.

The app only ever adds tags in the scheme below. It never removes or renames
a tag, never sends a subscriber status (so it cannot resubscribe someone who
unsubscribed), and never adds anyone to a Drip campaign or to your
newsletter itself.

## Two cautions

- **Not everyone opted in.** Entrants who did not tick the newsletter box are
  still Drip subscribers (the app sends no status). Never send an
  account-wide broadcast to every subscriber. Send to a tag, such as
  `<slug>-newsletter-optin`.
- **Anyone can enter, and opt in, someone else's address.** The entry form
  cannot prove who typed an email address. That is why the follow-up email is
  a single message, and why the newsletter branch below starts with a notice
  for people who did not tick the box.

## Before you start

1. Put your Drip account id (digits only) and API key in the `.env` of the
   checkout you deploy from, as `DRIP_ACCOUNT_ID` and `DRIP_API_KEY`. `up.sh`
   copies them to the server. Set both, or neither.
   If you rotate the key in the `.env` on your laptop, the next `up.sh`
   copies the new key to the server, replacing the old one.
2. Drip jobs are queued in the app's database and sent by a background
   worker, so Drip being slow or down never delays a drawing. The conference
   page at `/booth/<slug>/` shows how many are pending or failed and has a
   "Retry failed" button.
3. Drip is used per conference. Each conference has a **Use Drip** box in
   the admin, ticked by default. Untick it and the app sends nothing to Drip
   for that conference: no `Won raffle prize` events, nothing at wrap-up.
   Jobs
   queued before you unticked it are not sent; they show as failed
   ("DripOff"). See the
   [admin guide](admin-guide.md#language-wording-and-email).
4. **Who emails the winners**, on the conference, must be **Drip** for the
   `Won raffle prize` event below to be sent. With **This app** the app emails
   winners itself and that event is not sent; wrap-up is the same either way.

## What the app sends

### Event: `Won raffle prize`

Recorded when a **digital** prize is drawn and Drip emails the winners, for the winner's email, at the
time of the pick. Its properties:

| Property | Value |
|---|---|
| `prize_title` | The prize's title. |
| `book_title` | The same title, kept for emails written before 0.5; use `prize_title` in new ones. |
| `coupon_code` | The winner's code from the pool, or the line's shared code; empty if the line has none. |
| `prize_url` | The prize URL with `{code}` replaced by the (percent-encoded) code. |
| `conference` | The conference's name. |

In a Drip email or workflow, read them as `{{ event.prize_title }}`,
`{{ event.coupon_code }}`, `{{ event.prize_url }}`, and
`{{ event.conference }}`. See Drip's help article
[Call Event Properties with Liquid](https://help.drip.com/hc/en-us/articles/4424710466957-Call-Event-Properties-with-Liquid).
Event properties are only available in a workflow that an event started, so
use the event as the trigger (workflow A below). Physical prizes send nothing.

### Wrap-up: subscribers, tags, and an event

When you tap "Wrap up" on a conference that uses Drip, every entrant
**except those on the conference's exclusion list** is created or updated as
a subscriber (email and first name, no status), in batches of up to 1000.
Each gets these tags, where `<slug>` is the conference's slug (for example
`pycon-us-2027`):

| Tag | Applied to |
|---|---|
| `<slug>-raffle` | every entrant sent |
| `<slug>-raffle-winner` | winners: a Claimed physical pick, or any digital pick |
| `<slug>-raffle-nonwinner` | everyone else |
| `<slug>-newsletter-optin` | entrants who ticked the newsletter checkbox |

Before version 0.3 this tag was `<slug>-bd-optin`. Conferences wrapped up
earlier keep that tag in Drip, and a workflow that branches on it needs the
new name for conferences from 0.3 on.

The newsletter checkbox's wording is the conference's own text, or the one
in Install settings. A conference can also have no newsletter checkbox at
all. Then nobody gets `<slug>-newsletter-optin`, and in workflow B everyone
takes the "does not have the tag" branch, so leave that branch out of such a
conference's workflow if you don't mean to add its entrants to your
newsletter.

Only people who ticked that box also carry an EU consent grant, with the
wording they saw. Everyone else carries no consent fields.

Each entrant also gets an `Entered raffle` event, dated when they entered.
Its properties are `conference` (the conference's name) plus one property per
entry question you added, named by the question's key (for example
`want_to_learn`), holding the answer they gave. A conference with no
questions sends none. Use these
to personalize the follow-up: `{{ event.want_to_learn }}`.

### How the worker behaves

- **Delivery is at least once.** When Drip is slow, a request the app gave up
  on may still have been accepted. An event such as `Won raffle prize` can
  therefore arrive twice. Design your automations to tolerate a repeat.
- **First names** are sent only when they are plain: letters, marks, spaces,
  and the characters `'`, `-`, and `.`, up to 40 characters. Anything else is
  sent without a first name.
- **Rate limits.** When Drip answers 429 (too many requests), the worker
  waits as long as Drip asks, at least a few seconds and at most an hour. That
  wait does not use up the job's retries.

## Workflow A: send the prize

Trigger: **Recorded a custom event**, event name `Won raffle prize`.

1. Send an email that uses `{{ event.prize_title }}`, `{{ event.coupon_code }}`,
   and `{{ event.prize_url }}`. For example: "You won *{{ event.prize_title }}*
   at {{ event.conference }}. Claim it here: {{ event.prize_url }} (your code
   is {{ event.coupon_code }})."

The code travels in the event, not in a subscriber custom field, so it is
never overwritten when someone wins at a later conference.

## Workflow B: the follow-up after the conference

Trigger: **Applied a tag**, tag `<slug>-raffle`. Build one per conference, or
one for each tag you use as a trigger. All the entrants arrive together at
wrap-up, so the tag is applied to everyone at about the same time.

1. **Send the follow-up email.** The entry form promised exactly one.
2. **Branch on `<slug>-raffle-nonwinner`.** If the person has the tag, send
   the consolation message with the consolation code. The app never knows
   that code; it lives in Drip. Winners skip this branch.
3. **Branch on `<slug>-newsletter-optin`.**
   - **Has the tag:** add them to your newsletter now. They asked for it,
     and the app recorded their consent.
   - **Does not have the tag:** send a short notice that you will add them to
     your newsletter and how to remove themselves, wait (a week is
     typical), then add them unless they opted out. If your newsletter has no
     double opt-in, this notice is the opt-out path. An opt-out notice is
     not consent under the GDPR, so you may want to limit this branch to
     entrants outside the EU.

## Checking it worked

- After wrap-up, wait for the conference page to show no pending jobs, then
  look in Drip for the tags on a test subscriber. Your own address is on the
  exclusion list, so it will not appear; enter and wrap up a test conference
  with a second address you control to see the whole path.
- To test workflow A, draw a digital prize in a test conference using a
  second address you control.
