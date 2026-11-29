# Prizes, not books (v0.5.0) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the app generic about what it gives away: "prize" everywhere people read, `Prize` in the code, storage and Drip emails unchanged.

**Architecture:** One state-only migration renames the model and two fields while `db_table`/`db_column` keep the stored names. Wording changes are template and label edits, guarded by a pin test that scans people-facing text. Drip events carry `prize_title` beside the kept `book_title`.

**Tech Stack:** Django 6.1, PostgreSQL, pytest, Playwright, mutmut.

**Spec:** `docs/superpowers/specs/2026-11-29-generic-prizes-design.md`

## Global Constraints

- Branch `release/v0.5.0`. Tiny commits (one concern each, under ~100 lines where a seam exists), pushed after committing. Every commit message ends with:
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and
  `Claude-Session: https://claude.ai/code/session_017oeMyYSivFdLP3ckhVZgog`.
- Before each commit: `uv run ruff format`, `uv run ruff check`, `uv run mypy` (as CI runs it, no path), the touched tests. Coverage stays 100% (`--cov-fail-under=100`).
- Tests run only through `~/.local/bin/testslot` (at most 3 runs at once, one heavy; e2e is heavy). Never xdist.
- Storage names stay: table `raffle_book`, column `cover` (the image), column `book_id` (PrizeLine's FK). Upload folder stays `covers/`.
- `conference_drawing.raffle.validators.cover_upload_to` stays importable (old migrations import it).
- Drip event properties: `prize_title` added; `book_title` kept with the same value.
- Words: "book" → "prize", "books" → "prizes", "printed" (meaning a prize kind) → "physical", "cover" → "picture". Fixed copy: default page title "Prize drawing"; entry page "Enter to win a prize."; flyer "Scan to enter to win a prize."; heading "Prizes in the drawings"; rule "You must be present to win a physical prize."; image alt "Picture of <title>".
- Owner-typed text (titles, names, pages, old migrations' newsletter text) is never rewritten. US English.

## Review Focus

1. A picture uploaded under 0.4 (stored as `covers/<hex>.png` in column `cover`) still shows after the upgrade → Task 1, `test_prize_reads_row_stored_by_0_4`.
2. Rolling back to 0.4 on the upgraded database → Task 1, the migration in `test_rename_migration_emits_no_sql`.
3. Existing Drip emails that use `{{ event.book_title }}` → Task 2, `test_winner_event_keeps_book_title`.
4. The flyer's prize list loses its print layout if a CSS class is renamed in the template but not in `print.css` → Task 3, `test_flyer_prize_classes_exist_in_print_css`.
5. The owner's old bookmark `/admin/raffle/book/` stops working → Task 4, the "Upgrading to 0.5" section says so (and the docs pin test requires the section).

(Permissions: only the superuser owner uses the admin, and helpers hold no Django permissions, so the content type rename needs nothing more.)

---

### Task 1: Rename `Book` to `Prize` in the code, storage kept

**Files:**
- Modify: `src/conference_drawing/raffle/models.py` (Book, PrizeLine), `validators.py` (`cover_upload_to`), `admin.py`, `schedule.py`, `draw.py`, `csv_export.py`, `drip/payloads.py`, `views/booth.py`, `views/display.py`, `views/flyer.py`, the templates that read `book`/`books`/`cover` variables
- Create: `src/conference_drawing/raffle/migrations/0017_book_to_prize.py`
- Modify tests: `tests/factories.py`, every test and e2e file using `Book`, `make_book`, `book=`, `.book`, `cover` (see `grep -rlE "\bBook\b|make_book|book=|\.book\b|cover" tests`)
- Test: `tests/test_migrations_sql.py`, `tests/test_models.py`

**Interfaces:**
- Produces: `models.Prize` (fields `title`, `image`, `link`; `Meta.db_table = "raffle_book"`; `image` has `db_column="cover"`); `PrizeLine.prize` (FK to `Prize`, `db_column="book_id"`, `on_delete=PROTECT`); `validators.prize_image_upload_to(instance, filename) -> str` (still names `covers/<hex>.<ext>`), with `cover_upload_to = prize_image_upload_to`; `schedule.prizes_in(drawings) -> list[Prize]`; `factories.make_prize(**kwargs) -> Prize` (default title `f"Prize {n}"`); `make_line(...)` takes `prize=`.

- [ ] **Step 1: Write the failing tests**
  - Add `"0017_book_to_prize"` to the parametrize list in `tests/test_migrations_sql.py`.
  - In `tests/test_models.py`, `test_prize_reads_row_stored_by_0_4`: with a raw `INSERT INTO raffle_book (title, cover, link) VALUES ('T', 'covers/abc.png', '')` through `connection.cursor()`, `Prize.objects.get(title="T").image.name == "covers/abc.png"`; and a `PrizeLine` created with `prize=` reads back `book_id` equal to that prize's pk via a raw `SELECT book_id FROM raffle_prizeline`.
- [ ] **Step 2: Run them; expect FAIL** (no such migration; `Prize` not importable).
  Run: `~/.local/bin/testslot uv run pytest tests/test_migrations_sql.py tests/test_models.py -q --no-cov`
- [ ] **Step 3: Rename in models, validators and the migration**
  Generate the migration with `makemigrations raffle --name book_to_prize`, answering yes to the rename questions; it must hold `RenameModel("Book", "Prize")`, `AlterModelTable` to `raffle_book` (or the model already set), `RenameField` for `cover`→`image` and `book`→`prize`, and `AlterField`s adding the `db_column`s. Order operations so `sqlmigrate` prints nothing: set `db_table`/`db_column` before or with the renames. If Django still emits SQL, wrap in `SeparateDatabaseAndState(state_operations=[...], database_operations=[])`.
- [ ] **Step 4: Update every source reference** (admin `PrizeAdmin`, inline field `"prize"`, `select_related("prize")`, `prize_line__prize`, `prizes_in`, template variables `prize`/`prizes`, `_books.html` → `_prizes.html`). Keep visible wording unchanged in this task except where a template variable rename forces it; Task 3 owns the wording.
- [ ] **Step 5: Update tests and factories**, including e2e (`tests/e2e/conftest.py` and the admin URL `/admin/raffle/prize/` and field name `image` wherever used).
- [ ] **Step 6: Run** the touched test files, then `~/.local/bin/testslot uv run pytest tests/e2e -q --no-cov` once (heavy slot). Expect PASS.
- [ ] **Step 7: Commit** in seams: (a) red tests; (b) model + migration + validators; (c) source references; (d) test renames; (e) e2e. Each green except (a).

### Task 2: Drip `prize_title`

**Files:** Modify `src/conference_drawing/raffle/drip/payloads.py`; Test `tests/test_drip_payloads.py`

**Interfaces:** Consumes `PrizeLine.prize` from Task 1.

- [ ] **Step 1: Failing tests** — `test_winner_event_has_prize_title`: the winner event's `properties["prize_title"] == line.prize.title`; `test_winner_event_keeps_book_title`: `properties["book_title"] == properties["prize_title"]`. Update any test pinning the exact property key set to include both.
- [ ] **Step 2: Run; expect FAIL** on `prize_title` missing.
- [ ] **Step 3: Add `"prize_title"`** beside `"book_title"` in `winner_event` properties, with a one-line comment that `book_title` is kept for Drip emails written before 0.5.
- [ ] **Step 4: Run; expect PASS. Step 5: Commit.**

### Task 3: People-facing wording, with a pin test

**Files:**
- Modify: templates (`base.html`, `entry.html`, `not_open.html`, `_prizes.html`, `booth/flyer.html`, `booth/drawing.html`, `display/_panel.html`), `static/raffle/print.css`, `schedule.py` (`MUST_BE_PRESENT`), `models.py` and `admin.py` labels/help text (`image` verbose name "picture"), docstrings and comments in `src/` that say book/cover
- Create: `tests/test_wording.py`
- Modify: tests asserting old copy (`tests/test_public_views.py`, `tests/test_flyer.py`, `tests/test_booth_views.py`, `tests/test_display_views.py`, `tests/e2e/test_flows.py`)

- [ ] **Step 1: Failing tests**
  - `test_no_book_words_in_people_facing_source`: walk `src/conference_drawing/**/*.{py,html,css,js}` excluding `migrations/`; for each line matching `(?i)\b(books?|covers?|printed book)\b`, fail unless the line is allowlisted. Allowlist (file name, substring): `payloads.py` `"book_title"`; `models.py` `"raffle_book"`, `db_column="cover"`, `db_column="book_id"`; `validators.py` `cover_upload_to`, `"covers"`. Reword comments rather than allowlisting them (e.g. outbox.py "this covers it" → "this is enough"). Failure message lists `file:line`.
  - Copy tests updated to the Global Constraints' fixed copy (entry page, flyer lead, heading, rule, default title, alt text).
  - `test_flyer_prize_classes_exist_in_print_css`: every class name in `booth/flyer.html`'s prize list `<ul class="…">` appears as `.<name>` in `print.css`.
- [ ] **Step 2: Run; expect FAIL** listing the current book lines.
- [ ] **Step 3: Change the wording** per Global Constraints; CSS class `books` → `prizes`, `book` → `prize`.
- [ ] **Step 4: Run** touched tests, then e2e once (heavy slot). Expect PASS.
- [ ] **Step 5: Commit** in seams: pin test (red); templates + CSS; Python strings/labels; comments/docstrings; copy-test updates go with the change they track.

### Task 4: Guides, README, package description

**Files:** `README.md`, `docs/admin-guide.md`, `docs/booth-staff-guide.md`, `docs/drip-setup.md`, `docs/server-setup.md`, `docs/development.md`, `pyproject.toml` (`description`), `deploy/up.sh` (header comment), `CONTRIBUTING.md` if it mentions books; Test: `tests/test_wording.py`

- [ ] **Step 1: Failing test** `test_guides_say_prize`: in `README.md`, `CONTRIBUTING.md` and `docs/*.md` (not `docs/superpowers/`), no `(?i)\b(books?|covers?)\b` except lines containing `book_title`, `raffle/book` (the old admin URL in the upgrade note), or the README's "for example, books" line; and `docs/server-setup.md` has a heading `### Upgrading to 0.5`.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Edit the guides.** README first line: giving away prizes at a conference booth (books, swag, anything), with books as one example. drip-setup: document `prize_title`, say `book_title` is kept for older emails and new emails should use `prize_title`. server-setup `### Upgrading to 0.5`: no data changes (state-only migration; 0.4 still runs on it), the admin's prize pages moved from `/admin/raffle/book/` to `/admin/raffle/prize/`, Drip gains `prize_title`. `pyproject.toml` description: "Self-hosted Django app for running prize drawings at a conference booth". `deploy/up.sh` comment: prizes.
- [ ] **Step 4: Run** `tests/test_wording.py` and `uv run ruff format --check .`. Expect PASS.
- [ ] **Step 5: Commit** one guide per commit.

### Task 5: Version and release checks

**Files:** `pyproject.toml` (`version = "0.5.0"`), `uv.lock`, `TODO.md`

- [ ] **Step 1:** Set version 0.5.0; `uv lock`; commit.
- [ ] **Step 2:** mutmut on the changed logic modules (`drip/payloads.py`, `schedule.py`, `validators.py`) through testslot; close real survivors with tests, ignore string-literal mutants. Record counts.
- [ ] **Step 3:** TODO.md: a v0.5.0 section with these tasks checked off; commit.
- [ ] **Step 4 (controller):** CI `workflow_dispatch` on `release/v0.5.0`, read each job; then merge `--no-ff` to main, tag `v0.5.0`, push, delete the branch.
