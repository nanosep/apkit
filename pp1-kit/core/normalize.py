"""Cleaning and parsing of single values (SPEC section 3, "Words"). Cleaned values are only compared, never shown."""
import datetime as dt
import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

ZERO = Decimal(0)
CENT = Decimal("0.01")
LARGEST = Decimal(10) ** 15

LEGAL_FORMS = frozenset(
    "gmbh ag bv nv sa sl srl ltd limited inc llc sas sarl spa oy ab as aps kg co company".split())
_DASHES = "\u2010\u2011\u2012\u2013\u2014\u2015\u2212-"
_REFERENCE_NOISE = re.compile(rf"[\s./\\_{_DASHES}]+")
_ID_NOISE = re.compile(rf"[\s.{_DASHES}]+")
_INITIALS = re.compile(r"\b(?:[a-z][./])+[a-z]\b")
_LETTERS = str.maketrans({"\u00f8": "o", "\u0142": "l", "\u0111": "d", "\u00e6": "ae", "\u0153": "oe"})
_DATETIME = re.compile(
    r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})(?::(\d{2})(?:\.\d+)?)?(?:(Z)|([+-]\d{2}):?(\d{2}))?$")


class InputError(ValueError):
    """The input cannot be used. The message names the table, the row and the field."""


def clean_reference(text):
    """Invoice number: upper case, no spaces, dashes, dots, slashes or underscores, then no leading zeros."""
    return _REFERENCE_NOISE.sub("", text or "").upper().lstrip("0")


def clean_id(text):
    """VAT number or bank account: upper case, no spaces, dots or dashes."""
    return _ID_NOISE.sub("", text or "").upper()


def clean_text(text):
    """Lower case, no accents, initials glued ("S.A." -> "sa"), punctuation as space, single spaces."""
    folded = unicodedata.normalize("NFKD", (text or "").casefold().translate(_LETTERS))
    folded = "".join(c for c in folded if not unicodedata.combining(c))
    folded = _INITIALS.sub(lambda m: re.sub(r"[./]", "", m.group()), folded)
    folded = re.sub("['\u2019`\u00b4]", "", folded)
    return " ".join(re.sub(r"[\W_]+", " ", folded).split())


def clean_name(text):
    """Company name: clean text without legal-form words, also when the name ends in "B. V." or "S A"."""
    words = clean_text(text).split()
    if [len(w) for w in words[-2:]] == [1, 1] and "".join(words[-2:]) in LEGAL_FORMS:
        words = words[:-2]
    return " ".join(w for w in words if w not in LEGAL_FORMS)


def clean_po(text):
    """PO number or item number as printed, without spaces."""
    return re.sub(r"\s+", "", text or "")


def without_zeros(text):
    """PO number or item number without spaces and leading zeros."""
    return clean_po(text).lstrip("0")


def to_decimal(value, where):
    """Decimal from contract text, None from None. Floats are refused: money is never a float."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise InputError(f"{where}: expected a decimal written as text, got {value!r}")
    try:
        number = Decimal(value)
    except InvalidOperation:
        number = None
    if number is None or not number.is_finite():
        raise InputError(f"{where}: {value!r} is not a decimal number")
    if abs(number) >= LARGEST:
        raise InputError(f"{where}: {value!r} is too large to be an amount or a quantity")
    return number


def to_date(value, where):
    try:
        return dt.date.fromisoformat(value)
    except (TypeError, ValueError):
        raise InputError(f"{where}: {value!r} is not a real date (YYYY-MM-DD)") from None


def to_datetime(value, where):
    """Aware datetime used to order documents; a time without a zone is read as UTC."""
    match = _DATETIME.match(value) if isinstance(value, str) else None
    try:
        day, clock, seconds, _, zone_h, zone_m = match.groups()
        zone = f"{zone_h}:{zone_m}" if zone_h else "+00:00"
        return dt.datetime.fromisoformat(f"{day}T{clock}:{seconds or '00'}{zone}")
    except (AttributeError, ValueError):
        raise InputError(f"{where}: {value!r} is not a real date and time") from None


def to_cents(number):
    """Round half up to two decimals."""
    return number.quantize(CENT, ROUND_HALF_UP)


def money(number):
    """Amount as evidence text with two decimals; None stays None."""
    if number is None:
        return None
    return format(to_cents(number) + ZERO, "f")  # + ZERO turns -0.00 into 0.00


def plain(number):
    """Quantity as evidence text, exactly as computed."""
    return None if number is None else format(number, "f")


def price(number):
    """Unit price as evidence text: two decimals, or all of them when it has more."""
    if number is None:
        return None
    return money(number) if to_cents(number) == number else plain(number)
