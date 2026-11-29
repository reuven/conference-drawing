# Prizes, not books (v0.5.0) — design

Status: approved by Reuven in conversation, 2026-11-29 ("Yes, move ahead
with it"). Builds on the earlier specs, which stay the authority for
everything not changed here.

## Why

The app was written to give away books, but nothing about a drawing needs
the prize to be a book: a prize is already just a title, an optional picture
and an optional link. Reuven is announcing the project as open source and
doesn't know who else will use it: "let's make it as generic as possible."
The neutral word is **prize**.

## Goals

1. Nobody using the app (visitors, booth staff, the owner, readers of the
   guides) sees "book", "cover" or "printed" where the thing meant is a prize.
2. The code reads the same way: a new contributor finds `Prize`, not `Book`.
3. Nothing that already works breaks: existing Drip emails, rollback to 0.4,
   stored pictures, backups.

## Non-goals

- A setting where each owner names what they give away ("a book", "a
  T-shirt"). Pages list each prize by its own title, so the generic word
  costs little, and a noun setting brings "a"/"an" and plurals with it. Add it
  only if someone asks.
- Renaming database tables or columns, or moving stored files.
- Rewriting text the owner typed (prize titles, conference names, the
  between-conferences page, the newsletter text in old migrations).

## Approaches

- **Neutral wording, internals renamed, storage kept (chosen).** Every word
  people read says "prize"; `Book` becomes `Prize` in the code; the table and
  column names stay, so the migration changes no data and 0.4 still runs on
  the upgraded database.
- **Neutral wording only.** Least work, but leaves `Book` throughout the code
  of a project announced as generic.
- **A per-install prize noun.** Rejected above (non-goals).

## Decisions

### 1. Wording

- "book" → "prize", "books" → "prizes", everywhere people read it: page
  titles, the entry and closed pages, the flyer, the booth and display pages,
  the admin (model names, labels, help text), and the guides and README.
  Examples: "Prize drawing" (default page title), "Enter to win a prize.",
  "Prizes in the drawings", "You must be present to win a physical prize."
- "printed" → "physical" (the stored kind values are already `physical` and
  `digital`; only labels and sentences change).
- "cover" → "picture" (the image shown for a prize; alt text
  "Picture of <title>").
- The README's first line describes giving away prizes at a booth, with books
  as one example.

### 2. Code names

- Model `Book` → `Prize`; field `cover` → `image`; `PrizeLine.book` →
  `PrizeLine.prize`. Helpers, templates, CSS classes, variables and tests
  follow (`books_in` → `prizes_in`, and so on).
- Storage stays: `Prize` keeps table `raffle_book`, `image` keeps column
  `cover`, `PrizeLine.prize` keeps column `book_id`. The migration must emit
  no schema SQL on PostgreSQL (state-only), checked by a test.
- New uploads still go under `covers/` (my call: the folder name is only in
  image URLs, and keeping it means backup, restore and snapshots see nothing
  new).
- Old migrations import `validators.cover_upload_to` by name, so that name
  stays importable (an alias of the renamed function is fine).
- The admin's prize pages move from `/admin/raffle/book/` to
  `/admin/raffle/prize/`.

### 3. Drip

- Each winner event gains `prize_title`. `book_title` is still sent, with the
  same value, so existing Drip emails that use `{{ event.book_title }}` keep
  working. The Drip setup guide documents `prize_title` and says
  `book_title` is kept for older emails.

### 4. Release

v0.5.0: the default wording visitors see changes. Rollback to 0.4 stays safe
(state-only migration).

## Tests

- The state-only migration: `sqlmigrate` for it prints no schema statements.
- Drip payload carries both `prize_title` and `book_title`, equal.
- A pin test that no template, Python string shown to people, or guide says
  "book"/"cover"/"printed" (with an explicit allowlist for `book_title`, the
  kept storage names and the old-migration alias).
- Existing tests renamed to the new names and passing; e2e updated for the
  admin URL and field label.

## Left to the builder

- Exact wording of each changed sentence, in the existing style.
- How the pin test finds people-facing text.
