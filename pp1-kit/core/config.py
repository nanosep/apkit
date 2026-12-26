"""Settings of a run (SPEC section 8). Every key is optional; an unknown key is an error."""
import datetime as dt
import json
from dataclasses import dataclass, field, fields
from decimal import Decimal, InvalidOperation
from pathlib import Path

from contracts.validate import SPEC
from core.normalize import InputError, clean_reference, to_date

LANGUAGES = ("es", "en")
KEY_FIELDS = ("invoice_number", "invoice_date", "net_amount", "gross_amount", "currency", "po_numbers", "vendor_vat",
              "vendor_iban", "lines")
SWITCHES = ("count_parked_as_invoiced", "bank_mismatch_blocks_a", "possible_duplicate_blocks_a",
            "unsure_fields_block_a", "missing_currency_blocks_a", "weak_vendor_match_blocks_a", "parked_blocks_a")
UNIT_GROUPS = (  # codes of the same unit: SAP, UN/ECE (e-invoices) and usual abbreviations
    "EA PCE PC PCS ST STK C62 H87 UN UNIT", "KG KGM", "G GRM", "T TO TNE", "L LTR", "M MTR", "H HR HUR STD",
    "DAY TAG", "BX KAR CT", "PAL PF PX")


def unit_table(extra=()):
    """{code: first code of its group}. Extra groups that share a code with another group join it."""
    table = {}
    for group in [g.split() for g in UNIT_GROUPS] + [[c.strip().upper() for c in g] for g in extra]:
        same = {table[c] for c in group if c in table} | {group[0]}
        name = min(same)
        table.update({c: name for c in group})
        table.update({c: name for c, old in table.items() if old in same})
    return table


@dataclass(frozen=True)
class Config:
    language: str = "es"
    as_of: dt.date = None
    min_type_confidence: Decimal = Decimal("0.90")
    count_parked_as_invoiced: bool = False
    cent: Decimal = Decimal("0.01")
    bank_mismatch_blocks_a: bool = True
    possible_duplicate_blocks_a: bool = True
    unsure_fields_block_a: bool = True
    missing_currency_blocks_a: bool = True
    weak_vendor_match_blocks_a: bool = True
    parked_blocks_a: bool = True
    key_fields: tuple = KEY_FIELDS
    sap_reference_prefixes: tuple = ("RE", "CO")
    unit_synonyms: dict = field(default_factory=unit_table)

    def unit_key(self, unit):
        """What two units are compared by: equivalent codes give the same key, an unknown code itself."""
        code = (unit or "").strip().upper()
        return self.unit_synonyms.get(code, code)


KEYS = tuple(f.name for f in fields(Config))


def _number(key, value, low, high):
    try:
        if isinstance(value, bool):
            raise InvalidOperation
        number = Decimal(str(value))
        if not low <= number <= high:  # also refuses NaN
            raise InvalidOperation
    except InvalidOperation:
        raise InputError(f"config.{key}: expected a number from {low} to {high}, got {value!r}") from None
    return number


def _texts(key, value):
    if not isinstance(value, (list, tuple)) or not all(isinstance(x, str) for x in value):
        raise InputError(f"config.{key}: expected a list of texts, got {value!r}")
    return tuple(value)


def make_config(values=None):
    """Config from a dict; missing keys take their default, as_of defaults to today."""
    if values is None:
        values = {}
    if not isinstance(values, dict):
        raise InputError("config: expected an object with settings")
    unknown = sorted(str(k) for k in values if k not in KEYS)
    if unknown:
        raise InputError(f"config: unknown key(s) {', '.join(unknown)}; known: {', '.join(KEYS)}")
    out = dict(values)
    if "language" in out and out["language"] not in LANGUAGES:
        raise InputError(f"config.language: expected one of {', '.join(LANGUAGES)}, got {out['language']!r}")
    as_of = out.get("as_of")
    if as_of is None:
        out["as_of"] = dt.date.today()
    elif not isinstance(as_of, dt.date):
        out["as_of"] = to_date(as_of, "config.as_of")
    if "min_type_confidence" in out:
        out["min_type_confidence"] = _number("min_type_confidence", out["min_type_confidence"], 0, 1)
    if "cent" in out:
        out["cent"] = _number("cent", out["cent"], 0, 1)
    for key in SWITCHES:
        if not isinstance(out.get(key, False), bool):
            raise InputError(f"config.{key}: expected true or false")
    if "key_fields" in out:
        known = [f["name"] for f in SPEC["invoices"]["fields"]]
        out["key_fields"] = _texts("key_fields", out["key_fields"])
        wrong = [name for name in out["key_fields"] if name not in known]
        if wrong:
            raise InputError(f"config.key_fields: not a field of invoices: {', '.join(wrong)}")
    if "sap_reference_prefixes" in out:
        prefixes = _texts("sap_reference_prefixes", out["sap_reference_prefixes"])
        out["sap_reference_prefixes"] = tuple(clean_reference(p) for p in prefixes)
        if "" in out["sap_reference_prefixes"]:
            raise InputError("config.sap_reference_prefixes: a prefix has no letter or digit to compare")
    if "unit_synonyms" in out:
        groups = out["unit_synonyms"]
        if not isinstance(groups, list) or not all(
                isinstance(g, list) and g and all(isinstance(c, str) and c.strip() for c in g) for g in groups):
            raise InputError('config.unit_synonyms: expected a list of groups of codes, like [["EA", "UD"]]')
        out["unit_synonyms"] = unit_table(groups)
    return Config(**out)


def load_config(path):
    """The dict held in a JSON config file, checked."""
    try:
        values = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except OSError as e:
        raise InputError(f"config: cannot read {path} ({e.strerror})") from None
    except ValueError as e:
        raise InputError(f"config: {path} is not valid JSON ({e})") from None
    make_config(values)
    return values
