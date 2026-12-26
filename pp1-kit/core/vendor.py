"""Who is the supplier (SPEC section 4), and which of our companies is the buyer (station 4)."""
import re
from collections import defaultdict

from core.normalize import clean_id, clean_name

_COUNTRY = re.compile(r"^[A-Z]{2}(.+)$")
MIN_FIRST_WORD = 4
MIN_ACCOUNT = 8  # a national account number this long inside an IBAN is the same account


def _only(ids):
    """The single id of a set, or None when there is none or more than one."""
    return next(iter(ids)) if ids and len(ids) == 1 else None


def _same_account(one, other):
    """Equal, or a national number of at least 8 characters inside the other's IBAN."""
    short, long = sorted((one, other), key=len)
    return one == other or (len(short) >= MIN_ACCOUNT and short in long)


def _without_country(vat):
    """The number behind a two-letter country code, or None when it has none."""
    match = _COUNTRY.match(vat)
    return match.group(1) if match else None


def same_vat(one, other):
    """Equal, or one is the other with a two-letter country code in front (SPEC section 3)."""
    one, other = clean_id(one), clean_id(other)
    return bool(one and other) and (one == other or _without_country(one) == other or one == _without_country(other))


class VatIndex:
    """Ids by VAT number, with and without the country code."""

    def __init__(self):
        self._full, self._bare = defaultdict(set), defaultdict(set)

    def add(self, vat, entry_id):
        vat = clean_id(vat)
        if vat:
            self._full[vat].add(entry_id)
            self._bare[_without_country(vat)].add(entry_id)

    def find(self, vat):
        """Every id whose number is the same_vat as this one."""
        vat = clean_id(vat)
        if not vat:
            return set()
        return self._full.get(vat, set()) | self._bare.get(vat, set()) | self._full.get(_without_country(vat), set())


class VendorIndex:
    """The vendor master, indexed once by VAT, bank account and name."""

    def __init__(self, vendors):
        self.by_id = {v["vendor_id"]: v for v in vendors}
        self._vat, self._bank, self._name = VatIndex(), defaultdict(set), defaultdict(set)
        for v in vendors:
            self._vat.add(v["vat"], v["vendor_id"])
            for account in v["bank_accounts"]:
                self._bank[clean_id(account)].add(v["vendor_id"])
            for name in [v["name"], *v["other_names"]]:
                self._name[clean_name(name)].add(v["vendor_id"])
        for index in (self._bank, self._name):
            index.pop("", None)

    def name_of(self, vendor_id):
        vendor = self.by_id.get(vendor_id)
        return vendor["name"] if vendor else None

    def bank_account_check(self, vendor_id, printed):
        """match, differs, not_printed or no_record (SPEC section 6)."""
        account, vendor = clean_id(printed), self.by_id.get(vendor_id)
        on_record = {clean_id(a) for a in vendor["bank_accounts"]} - {""} if vendor else set()
        if not account:
            return "not_printed"
        if not on_record:
            return "no_record"
        return "match" if any(_same_account(account, a) for a in on_record) else "differs"

    def find(self, doc, existing_pos):
        """(vendor_id, found_by), or (None, None). existing_pos: the printed POs that exist in SAP."""
        steps = (("vat", self._vat.find(doc["vendor_vat"])),
                 ("bank_account", self._bank.get(clean_id(doc["vendor_iban"]))),
                 ("name", self._name.get(clean_name(doc["vendor_name"]))))
        for found_by, ids in steps:
            if _only(ids) is not None:
                return _only(ids), found_by
        if len(existing_pos) == 1 and self._shares_first_word(doc, existing_pos[0]):
            return existing_pos[0].vendor_id, "po"
        return None, None

    def _shares_first_word(self, doc, po):
        printed = clean_name(doc["vendor_name"]).split()
        on_po = clean_name(self.name_of(po.vendor_id) or po.vendor_name).split()
        return bool(printed and on_po and printed[0] == on_po[0] and len(printed[0]) >= MIN_FIRST_WORD)


class CompanyIndex:
    """Our own companies, to recognise the buyer by VAT and then by name. Empty when the table is not given."""

    def __init__(self, companies):
        self._vat, self._name = VatIndex(), defaultdict(set)
        for c in companies or []:
            self._vat.add(c["vat"], c["company_code"])
            for name in [c["name"], *c["other_names"]]:
                self._name[clean_name(name)].add(c["company_code"])
        self._name.pop("", None)

    def find(self, doc):
        """The buyer's company_code, or None when it is not recognised without doubt."""
        by_vat = _only(self._vat.find(doc["buyer_vat"]))
        return by_vat or _only(self._name.get(clean_name(doc["buyer_name"])))
