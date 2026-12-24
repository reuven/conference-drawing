"""Text normalization and validation shared by models, forms and CSV export."""

import unicodedata

from django.core.exceptions import ValidationError
from django.utils.translation import gettext
from email_validator import EmailNotValidError, validate_email

# Control, format (zero-width and bidi overrides), and line/paragraph separators.
_FORBIDDEN_CATEGORIES = frozenset({"Cc", "Cf", "Zl", "Zp"})
# Format characters real text needs: ZWJ glues emoji sequences (woman + laptop),
# ZWNJ is required by Persian and Indic scripts. Neither can reorder text.
_ALLOWED_FORMAT_CHARS = frozenset({"\u200c", "\u200d"})


# Unicode's Bidi_Control characters: invisible, and only steer text direction.
_DIRECTION_MARKS = dict.fromkeys(
    [0x061C, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A)]
)


def drop_direction_marks(value: str) -> str:
    """Return `value` without invisible text-direction characters.

    Use on a name before validating it: phones add these marks when someone
    copies or autofills Hebrew or Arabic, and nobody can find an invisible
    character to delete it. Dropping them is as safe as refusing them.
    """
    return value.translate(_DIRECTION_MARKS)


def has_forbidden_chars(value: str, allow_newline: bool = False) -> bool:
    """True if `value` has control, invisible-format or separator characters.

    Rejects Cc, Zl/Zp and every Cf (bidi overrides, zero-width space, BOM,
    soft hyphen) except ZWJ and ZWNJ. Newlines are allowed only on request,
    for free-text answers; single-line labels never allow them.
    """
    return any(
        unicodedata.category(ch) in _FORBIDDEN_CATEGORIES
        and ch not in _ALLOWED_FORMAT_CHARS
        and not (allow_newline and ch == "\n")
        for ch in value
    )


def normalize_email(raw: str) -> str:
    """Return the canonical form of an email address.

    Entry, exclusion lists and the unique constraint must all agree on who is
    "the same person"; routing every comparison through this one function is
    what makes `Alice@Example.COM ` and `alice@example.com` match.
    """
    return unicodedata.normalize("NFC", raw.strip()).lower()


def email_key(raw: str) -> str:
    """Return the "same mailbox" key for an address, for duplicate and exclusion checks.

    One person should be one entrant however they spell their address, so the
    key drops a `+tag` from the local part (`ada+1@x` is `ada@x`) and uses the
    domain's IDNA ASCII form (`bücher.example` is `xn--bcher-kva.example`).
    The domain comes from `email-validator`, the same library that validates
    entry emails, so there is one IDNA implementation (IDNA 2008/UTS-46), not
    two that can disagree. The key is only for "is this the same person"; mail
    still goes to the entrant's real stored address.

    Raises ValueError if the address cannot be normalized or nothing is left of
    the local part once the tag is removed (`+x@example.com`); the entry form
    turns that into "invalid email". Use `lenient_email_key` for stored data.
    """
    try:
        parsed = validate_email(normalize_email(raw), check_deliverability=False)
    except EmailNotValidError as err:
        raise ValueError("not a normalizable email address") from err
    local = parsed.local_part.split("+", 1)[0]
    if not local:
        raise ValueError("nothing left of the local part after removing the tag")
    return f"{local}@{parsed.ascii_domain}".lower()


def lenient_email_key(raw: str) -> str:
    """`email_key`, or the plain normalized address if it has no proper key.

    For stored rows and staff exclusion lists, which Django's looser
    `EmailField` may have admitted before the entry form was strict: they must
    still get a key (so exact repeats and exact exclusions keep matching)
    instead of crashing a migration or a wrap-up. Never use it on new entries.
    """
    try:
        return email_key(raw)
    except ValueError:
        return normalize_email(raw)


def validate_deliverable_email(value: str) -> str:
    """Return `value` if Drip's payload validation will accept it, else raise.

    Django's `EmailField` is more lenient than the `email-validator` library
    behind pydantic's `EmailStr` (it allows `a@localhost`, `a@x.test`, ...).
    Entry must refuse anything the Drip payload would later reject, so both
    sides use this one rule; no DNS lookup is made.
    """
    try:
        validate_email(value, check_deliverability=False)
    except EmailNotValidError:
        raise ValidationError(gettext("Please enter a valid email address.")) from None
    return value


def validate_single_line_label(value: str, max_len: int = 200) -> str:
    """Return `value` stripped, or raise ValidationError if it is unsafe as a label.

    Names and titles end up on a projected display, in CSVs and in emails, so
    they must be one visible line: no newlines, control or invisible format
    characters (including bidi overrides that can spoof text direction), and
    no excess length. Use it on any short free-text field a visitor types.
    """
    stripped = value.strip()
    if not stripped:
        raise ValidationError(gettext("This field cannot be blank."), code="blank")
    if len(stripped) > max_len:
        raise ValidationError(
            gettext("Ensure this value has at most %(max)d characters.")
            % {"max": max_len},
            code="max_length",
        )
    # Check the raw value: stripping first would hide a leading/trailing newline.
    if has_forbidden_chars(value):
        raise ValidationError(
            gettext("Remove line breaks and invisible or control characters."),
            code="invalid_characters",
        )
    return stripped
