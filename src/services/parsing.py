"""Reading values that arrive in forms and query strings."""
from models import MAX_INTEGER
from .errors import ValidationError

MAX_DIGITS = len(str(MAX_INTEGER))


def parse_int(value, minimum: int, maximum: int) -> int | None:
    """``value`` as a whole number from ``minimum`` to ``maximum``, or None when it is not one.

    Only decimal digits count (``str.isdecimal``): the ASCII ones and those of other scripts that ``int()``
    reads, such as the Arabic-Indic "١٢" typed on an Arabic keyboard. Signs, spaces, underscores, "1.0", more
    than ten digits and characters that are digits but not decimal ones, such as "²" (``str.isdigit()`` accepts
    it, ``int()`` does not), make no number.
    """
    text = str(value)
    if not text.isdecimal() or len(text) > MAX_DIGITS:
        return None
    number = int(text)
    return number if minimum <= number <= maximum else None


def parse_id(value) -> int | None:
    """A record id sent by the browser, a whole number from 1 to MAX_INTEGER (see ``parse_int``), or None."""
    return parse_int(value, 1, MAX_INTEGER)


def clean_text(value: str | None) -> str:
    """Text typed into a text area, without surrounding whitespace and with every line break as "\\n".

    Browsers send line breaks as "\\r\\n" but count each as one character (as the text area's maxlength
    does), so length limits count them once, and re-saving an unchanged text changes nothing.
    """
    return (value or "").replace("\r\n", "\n").replace("\r", "\n").strip()


def clean_description(value: str | None, limit: int) -> str:
    """A description as typed (see clean_text); one longer than ``limit`` characters is refused, not cut."""
    description = clean_text(value)
    if len(description) > limit:
        raise ValidationError(f"Description must be at most {limit:,} characters (this one has {len(description):,}).")
    return description
