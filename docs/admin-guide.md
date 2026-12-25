# Admin guide: running conferences

For the owner of a working install. It follows a conference from setup to
cleanup, in the order you'd do things. (Setting up the server itself is in
[Setting up a server](server-setup.md).)

You work in two places, both under your site's address:

- **The admin**, at `/admin/`, where you set things up: prizes, conferences,
  drawings, settings. Every admin page has a **Booth** link at the top.
- **The booth**, at `/booth/`, made for your phone at the booth: starting
  drawings, marking winners, wrapping up.

Sign in with your username or email address. Your booth staff can use the
[booth staff guide](booth-staff-guide.md) to answer attendees' questions.

## Once per install: Install settings

In the admin, open **Install settings**:

- **Owner name**: shown on the site's home page and as the logo's alt text.
- **Privacy note**: your text on `/privacy/`, which the entry form links to.
  Say who you are and what happens to the data; the
  [privacy notes](#privacy-and-personal-data) below list what the app does.
  The page always starts with "We keep your entry until the organizer
  deletes it," then says how long backups and the web server's record of
  visits last. Your note follows. If you leave it blank, the page shows just
  that built-in text.
- **Privacy note in Hebrew**: the same note, for the Hebrew privacy page.
  Leave it blank and the Hebrew page shows the note above instead.
- **Followup ack text**: the required checkbox on the entry form (by default
  "Entering means one follow-up email after the conference."). A conference
  can use its own text instead ([see below](#language-wording-and-email)).
- **Newsletter checkbox text**: the optional newsletter opt-in checkbox on
  the form, in your own words. It starts blank, and while it is blank (or
  only spaces) the form shows no newsletter checkbox at all. A conference can
  use its own text, or none.
- **After a conference**: what people see once a conference is over (see
  [After a conference](#after-a-conference)).

## Setting up a conference

### 1. Prizes

Add each prize you'll give away: title, an optional picture, an optional
link. A prize can be anything: a book, a T-shirt, a course. Prizes are reused
across conferences, so this is mostly a one-time job.

### 2. The conference

Add a conference:

- **Name**, as attendees will see it.
- **Slug**: a short name of lowercase letters, digits, and dashes, such as
  `pycon-us-2027`. It becomes the entry address (`/c/pycon-us-2027/`) and the
  start of the Drip tags.
- **Time zone**: click the list and type a city, such as "Denver", to jump
  there. Drawing times are entered and shown in this zone.
- **Booth location**, shown on the flyer.
- **Starts on** and **ends on**. The entry form accepts entries only from the
  start date through the end date, in the conference's time zone. Before the
  start date, visitors see an "opens on" page. After the end date, they see
  the closed page. To try the form before a conference, change the dates
  temporarily so today falls inside them, then change them back.
- **Entries per network per hour** (default 60; 0 means no limit). A venue's
  Wi-Fi, or a mobile carrier's shared address, counts as one network. Raise
  it for a conference where many people will enter through one address at the
  same time. Only entries that are actually created count; repeat submissions
  of an address already entered do not.
- **Exclusion list**: the email addresses of you and your staff, one per
  line. Excluded people can enter (handy for testing the form) but never win
  and are never sent to Drip.

#### Language, wording and email

Each conference has a **Language, wording and email** section:

- **Language**: English (the default) or Hebrew. The conference's entry form
  and the pages around it start in this language
  ([see Languages](#languages)).
- **Follow-up checkbox text**: the required checkbox on this conference's
  form. Leave it blank to use the text in Install settings. For a Hebrew
  conference, write it here in Hebrew: the app never translates what you
  type.
- **Newsletter checkbox**: *Use the install settings' text*, *No newsletter
  checkbox*, or *This conference's own text*. With the last one, type the
  wording in **Newsletter checkbox text** just below; with the other two,
  leave that field empty.
- **Use Drip** (ticked by default). Untick it to send nothing to Drip for
  this conference, even when Drip is set up for the install: wrap-up sends no
  one, and Drip can't email the winners. If you untick it after jobs were
  queued, those jobs are not sent: the worker marks them failed (as
  "DripOff"). Ticking it again doesn't send them by itself; tap **Retry
  failed** on the booth page if you do want them sent.
- **Who emails the winners**: **This app** (it needs a
  [mail account](email-setup.md)), **Drip**, or **Nobody**. If the one you
  choose isn't set up, or you choose Nobody, digital codes show on the booth
  page for you to hand out; they are always in the CSV too. Unless you choose
  Nobody, the entry form's required checkbox also says "If you win, we'll email
  you about your prize."
- **Subject and text of the two emails**, used only by **This app**. Leave
  them blank for the built-in wording, in the conference's language. In your
  own, these words are filled in: `{name}` (the first name), `{prize}`,
  `{code}`, `{link}`, `{conference}`, `{booth}` (the booth location) and
  `{deadline}`. The digital-prize text must include `{code}`, and the
  come-to-the-booth text `{deadline}`. Every email ends by saying why the
  person got it.

The entry form records the exact checkbox wording each person saw, so
changing these texts later doesn't change what earlier entrants agreed to.

#### Entry questions and helpers

A new conference starts with no entry questions; add any you want on the
conference page. Pick its **Helpers** there too ([see below](#helpers)).
Once the conference is saved, its **Pages** row links to
its booth page, its printable flyer, and its entry page.

If you follow a link away from a form you've typed into, the browser asks
before throwing your changes away. If a save fails, the first field with a
problem is highlighted and everything you typed is kept, except a chosen
image file, which you pick again.

### 3. Drawings

Add each drawing with its date and time, in the conference's time zone. Give
it one or more **prize lines**, each a prize, a quantity, and a kind:

- **Physical**: something you hand over at the booth. The winner must be
  there.
- **Digital**: an ebook, course, license or other download. It has a prize
  URL (which may contain `{code}`) and either a pool of unique codes, pasted
  one per line, or one shared code. The app won't start a drawing whose pool
  has fewer unused codes than the quantity. Digital winners needn't be
  present: they are emailed (see **Who emails the winners** above).

### 4. The flyer

On the conference's admin page, open **Printable flyer (QR code)**, then
print it or save it as a PDF from the browser. It shows the QR code, a short
address for typing by hand, the prizes, the drawing times, and who must be
present, in the conference's language: "You must be present to win" when
every prize is physical, "You must be present to win a physical prize" when
some are digital, and no line at all when every prize is digital.

### 5. The booth display (optional)

The conference's booth page has a **Booth display link**: open it on a
monitor at the booth. Between drawings it shows the next drawing's time and
how many people have entered (once there are 20), with a countdown during the last 24 hours
and a QR code for the entry page. If the next drawing has a single prize with
a picture, the picture shows too;
during and after a drawing it shows the winners' names, in the conference's
language. It also shows your logo, if you set one (see
[After a conference](#after-a-conference); reload the display after adding
it). Anyone with the link can see
those names, so treat it like a password. If it leaks, select the conference
in the admin and run **Rotate display token**: the old link stops working,
and the booth page shows the new one.

## At the booth

Open `/booth/` on your phone or computer and tap the conference. On a
computer, the conference's page has a QR code that opens it on your phone.

1. When a drawing's time comes, open it and tap **Start drawing**. The app
   picks the winners at random from everyone eligible.
2. **Digital** winners are announced at once and emailed. Each one shows
   whether the email was sent; if it wasn't, the code shows so you can hand it
   out.
3. For each **physical** pick, call the name. Tap **Claimed** if the person is
   there, or **Not here** to draw a replacement straight away.
4. A mis-tap can be undone while the drawing is open, or after the claim that
   finished it (that reopens the drawing), but never after you close the
   drawing yourself or after wrap-up.
5. Tap **Close drawing** when every copy is claimed, or when you decide to
   stop.

**When the winner isn't there but you'd rather wait.** If this app emails the
winners, tap **Email winner** instead of **Not here**, and choose a time to
come by. The page then shows the time they were asked to come by, and "Time's
up" once it passes. Nothing is redrawn by itself: tap **Claimed** when they come, or **Not
here** to draw someone else.

You can close a drawing while emailed winners are still on their way, and start
the next one. Those prizes are listed under **Prizes waiting** on the
conference's page. Mark each one before you wrap up. Someone with a prize
waiting can't win another in the meantime.

Who can be picked:

- One entry covers every drawing at the conference.
- A drawing picks only from people who entered **before** you started it.
- Nobody wins twice at one conference (a claimed physical prize or a digital one).
- Someone marked **Not here** can still win a later drawing.
- People on the exclusion list never win.

If nobody is left for a copy, the booth says so: everyone who entered before
Start has won, was marked **Not here**, or is on the exclusion list.

### Helpers

To let someone else run drawings on their own phone:

1. In the admin, open **Users** and add a user. The Add user form asks only
   for a username and a password. On the next screen, fill in the **Email
   address** if you want them to sign in with it; without one they can sign
   in only by username. Leave **Staff status** and **Superuser status**
   unticked: a helper never needs the admin.
2. Open the conference and, in **Helpers**, move that user from the left list
   to the right. Save. (The list shows active accounts that aren't
   superusers.)
3. Give them the username (or email address) and password. They sign in at
   `/booth/login/` and see only the conferences you listed them on.

A helper can open the conference's booth page, the booth display link and the
flyer; start and close drawings; and tap **Claimed**, **Not here**, **Email
winner**, or undo. They can't see or use **Download CSV**, **Wrap up**, **Delete
entrants**, **Send me a test email**, or the sending status and **Retry
failed**, and those addresses show them "not
found". Only you, as a superuser, can.

A helper can start a drawing from 15 minutes before its scheduled time. You,
as the owner, can start it earlier: the app shows a confirmation screen
first.

Because helpers see the booth display link, consider rotating it after
someone stops helping: select the conference in the admin and run **Rotate
display token** (see [The booth display](#5-the-booth-display-optional)). The
old link stops working.

A helper's access ends when you take them out of **Helpers**, when you
deactivate the account, or when the conference is wrapped up. If you later
deactivate a helper or make them a superuser, the next save of that
conference removes them from its Helpers list; reactivating the account
doesn't put them back, so add them again. Passwords are reset on the server
([Passwords and logins](server-setup.md#passwords-and-logins)). Each booth
page has a **Sign out** button.

**Passwords.** A password must be at least 12 characters and pass Django's
standard checks (not too common, not all digits, not too like the username).
Existing passwords keep working until they are changed. If you create a
superuser with `createsuperuser` on the server, it offers to bypass password
validation. Don't.

**Sign-in lockout.** After 10 failed sign-ins for one account name from one
network, that network can't sign in to that account for 15 minutes from the
latest failure, on either login page (`/admin/login/` or `/booth/login/`).
Other networks still can, so a stranger elsewhere can't lock you out. If it
happens on a venue's Wi-Fi, which counts as one network, use your phone's
mobile data. After 100 failures from all networks together, the account is
locked everywhere for the same 15 minutes. A username and an email address are
counted separately, and a session you are already signed in to is not affected.
Sign-in attempts are also limited to 10 a minute per address.

**Upgrading from 0.2.x:** before 0.3, a helper was an account with **Staff
status** ticked. Staff status no longer reaches the booth. Add each of those
accounts to the **Helpers** list of every conference they should work on
(they can then untick **Staff status**).

## After the last drawing

1. **Wrap up.** On the conference's booth page, tap **Wrap up**. It shows the
   counts, closes entries, and, if Drip is set up, queues every entrant for
   Drip ([what is sent](drip-setup.md)). A background worker sends the
   queue; the booth page shows how many jobs are pending or failed, with a
   **Retry failed** button. While jobs are pending, the page says so and
   reloads itself every 5 seconds until they are sent. (With **Use Drip**
   unticked, wrap-up queues nothing.)
2. **Export.** Tap **Download CSV**. It holds names, emails, answers, entry
   times, what each person won, and the consent timestamps. It is personal
   data: keep it somewhere private.
3. **Delete (optional).** Once everything is sent (nothing pending),
   **Delete entrants** removes the conference's personal data and keeps the
   drawings, prizes, and counts. Nothing deletes entrants for you: entrants
   you keep stay in the install, under their own conference.
4. **Next conference.** Add it in the same admin. Its entrants, drawings, and
   Drip tags are its own; prizes are reused.

## Languages

Attendee pages come in English and Hebrew. A conference's **Language** sets
the language its entry form, thanks page, "opens on" and closed pages, and
the "Too many entries" and "Too many tries" pages start in. Each of these pages has a link to the other
language ("English" or "עברית"), so an attendee can switch. The choice
carries through to the thanks page and the privacy page. The browser's own
language setting is never used. Hebrew pages read right to left.

The flyer and the booth display are in the conference's language, with no
switch. The admin and the booth pages on your phone are always in English.

What you type is shown exactly as you typed it, in both languages: the
conference name, prize titles, the checkbox texts, the booth location, entry
questions, and the after-a-conference text. For a Hebrew conference, type
them in Hebrew.

The site's home page and the privacy page have no conference, so they start
in English; the switch works there too. The privacy page shows your Hebrew
privacy note in Hebrew, if you wrote one.

## After a conference

People keep scanning old flyers. Once a conference is wrapped up, its entry
address can show your own page instead of a bare "closed" message, or send
people elsewhere. **Install settings** and each conference have an **After a
conference** section with four fields:

- **Mode**: *page* shows the logo and text below; *redirect* sends visitors
  to the redirect URL. A conference can also *inherit* the site's mode.
- **Logo**: PNG, JPEG, WebP, or GIF, at most 2 MB. SVG is refused (it can
  carry scripts).
- **Markdown**: your text, at most 20,000 characters. Links (https, http, and
  mailto) work; raw HTML and images don't, so put images in the logo field.
- **Redirect URL**: `https` only, for example `https://example.com/next-event`.

A conference's blank fields use the site's, field by field, so usually you
fill in Install settings once and leave conferences blank.

- A wrapped-up conference's address shows its name, "Entries for this
  conference are closed", then the logo and text (or redirects).
- The site's home page, `/`, shows the site-wide logo and text, or redirects.
  With nothing set, it shows a short built-in page: your owner name (or
  "Conference raffle") and how to enter, with no list of conferences.

## Drawing history

Each drawing's events are recorded, with ids and counts but no names: started,
picked, claimed, not here, undo, void, exhausted (no eligible person was left
for a slot), and closed. In the admin, open **Audit events** to read them; the list is read-only. The conference's booth
page shows undo and void counts, to you only. A slot never redraws someone who
was already voided for it, so undoing "Not here" and marking it again draws a
new person.

## Privacy and personal data

- **What the entry form collects.** Name, email address, answers to the
  optional questions, the follow-up acknowledgement (the wording shown and
  when it was accepted), and, if ticked, the newsletter opt-in (the wording
  shown and when). That box is unchecked by default. Entering the same email
  again changes nothing and shows the same thanks page, so the form can't be
  used to find out who has entered. Two spellings of one mailbox count as the
  same person: `ada+1@example.com` and `Ada@example.com` are one entry, and
  so are the two spellings of an international domain name. Only `+` tags are
  removed; dots are kept. Anyone can type someone else's email address, and
  tick the newsletter box for them. The booth form cannot prove who typed an
  address. Tell people this when they ask, and see
  [Setting up Drip](drip-setup.md) for what it means there.
- **Who sees names.** Winners' names appear on your phone and on the booth
  display. The flyer and entry pages never show them. Every page tells search
  engines not to index it, and the server's logs never hold names or emails
  (see [Logs](server-setup.md#logs)).
- **What goes to Drip, and when.** Nothing goes to Drip for a conference
  with **Use Drip** unticked. Otherwise, nothing goes to Drip while people
  enter.
  When a digital prize is drawn and Drip emails the winners, the winner's
  email gets a `Won raffle prize`
  event with the prize title, code, prize URL, and conference name. At wrap-up
  every entrant, except those on your exclusion list, becomes a Drip
  subscriber (email and first name, never a subscription status) with the
  conference's tags, plus an `Entered raffle` event holding the conference
  name and their answers. Only people who ticked the newsletter box carry an
  EU consent grant, with the exact wording they saw. Details:
  [Setting up Drip](drip-setup.md).
- **What goes through your mail account.** Only when this app emails the
  winners: one email per digital prize, and one per **Email winner** tap, to
  the winner alone. Your mail provider handles them, and may keep a copy in the
  Sent folder. The app keeps no copy of the text.
- **Deleting.** "Delete entrants" removes every entrant of the conference, and
  with them their picks, the admin-history rows about them, and any failed
  Drip or email jobs; the remaining jobs keep a row but lose their contents. It
  also empties the rate-limit cache, whose keys are hashes of visitors' IP
  addresses and sign-in names; otherwise each key expires but its row can
  stay in the table until overwritten. Emptying it also resets every
  conference's per-network entry caps for the hour and lifts any sign-in
  lockouts, so avoid deleting entrants while a conference is open. It
  then tries to rewrite the affected database tables so the deleted rows leave
  the files. That rewrite is best effort: it gives up (and only logs it) if a
  table stays locked for more than 5 seconds, and even when it runs, the
  database's write-ahead log files can still hold the rows until they are
  recycled, and older snapshots hold them until they age out (next point). It
  does not touch Drip or your mail account's Sent folder. The drawings,
  prizes, and counts stay.
- **Backups still hold what you deleted.** Anything saved **before** a
  deletion still contains the deleted people until it ages out or you delete
  it. The server's hourly snapshots, and the one taken before each upgrade,
  are deleted after about 48 hours (they rotate by age, and by count), so
  deleted entrants can live on there for that long. The web server's access
  log, which records the address and time of each request, is kept 14 days,
  also after deletion. The default privacy page says both.
  Backups on your laptop (`backups/`) never age out and are not encrypted:
  delete entrants **before** taking one you mean to keep, and delete old
  backups yourself.
