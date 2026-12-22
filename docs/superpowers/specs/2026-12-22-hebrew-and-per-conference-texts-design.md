# Hebrew pages and per-conference texts (v0.6.0) — design

Status: approved by Reuven in conversation, 2026-12-22 ("move ahead with
everything in it"). Builds on the earlier specs, which stay the authority
for everything not changed here.

## Why

The next conference is an HR conference in Israel on 2026-12-24. Its
attendees speak Hebrew. Every prize is physical, handed over at the booth,
and there is no newsletter. Until now one install had one set of texts, in
English, and Drip was on for every conference once its keys were set.

## Decisions

1. **Language per conference, with a switch.** Each conference picks English
   or Hebrew. Its attendee pages (entry, thanks, "opens on", closed, the
   "Too many" pages, privacy, home) start in that language, and each page
   links to the other one ("English" / "עברית", each in its own language) by
   adding `?lang=`. The choice carries to the thanks and privacy pages. The
   printed flyer and the booth display follow the conference's language,
   with no switch. Hebrew pages are right to left.
2. **English is the default.** A new conference, and every conference that
   existed before 0.6, is English. The admin and the booth stay English.
3. **No `LocaleMiddleware`.** The browser's `Accept-Language` never decides.
   An attendee at an Israeli conference whose phone is set to English still
   sees the Hebrew page the organizer chose, and can switch. The language is
   applied per view (`raffle/language.py`), around the whole view, so form
   errors come out in the page's language too.
4. **Per-conference texts, falling back to Install settings.** A conference
   can set its own follow-up checkbox text (blank uses the install's) and
   choose its newsletter checkbox: the install's text, none, or its own. The
   entrant row records the wording actually shown, as before.
5. **Use Drip, per conference.** On by default. Off means nothing goes to
   Drip for that conference: digital codes show at the booth, wrap-up sends
   no one, and jobs queued before it was unticked are retired as failed
   (`DripOff`) when the worker sees them. One function, `drip_for`, makes
   every Drip decision about a conference, so the install's keys and the
   conference's box can't disagree.
6. **The cutoff is the moment Start is tapped.** It was the earlier of the
   scheduled time and Start, so starting a few minutes late shut out people
   who entered while the crowd gathered for the drawing. This replaces the
   cutoff rule in the 2026-11-22 design.
7. **Privacy page in plain words.** The built-in text is shorter. The
   placeholder "No privacy note has been added yet" is gone: a blank note now
   shows only the built-in text. Install settings gain a Hebrew privacy note,
   shown on the Hebrew page (falling back to the English note).
8. **Small booth fixes.** The conference page reloads every 5 seconds, and
   says so, while Drip jobs are pending. The empty-pool message says who is
   out. A site icon stops browsers asking for `/favicon.ico`.

Migrations 0018 and 0019 only add columns, with database defaults, so 0.5.2
runs on the new schema and a rollback needs no database step.

## Left out

- **Per-language versions of texts the owner types.** Conference names,
  prize titles, checkbox texts, the booth location, entry questions and the
  after-a-conference text are shown exactly as typed, in both languages. The
  owner writes them in the conference's language. Add per-language fields
  only if a conference really needs both.
- Languages other than English and Hebrew, and translating the admin or the
  booth.
