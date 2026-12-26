"""The seven stations (SPEC section 5): every document gets one sheet, one reason and the facts that prove it.

    classify(tables, config) -> list of `results` rows, in the order of `invoices`

Each station is one method of Case. It returns None ("yes, go on") or the finished result ("no, it lands here").
"""
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from heapq import nsmallest

from contracts.validate import SPEC, validate_table
from core import reasons
from core.config import make_config
from core.normalize import (InputError, ZERO, clean_id, clean_po, clean_reference, clean_text, money, plain, price,
                            to_cents, to_date, to_datetime, to_decimal, without_zeros)
from core.vendor import CompanyIndex, VendorIndex, same_vat

REQUIRED = ("invoices", "po_items", "po_history", "sap_invoices", "vendors")
OPTIONAL = ("companies",)
WHO_ACTS = {"0": "ap", "1": "ap", "2": "ap", "3": "ap", "E": "supplier_or_requester", "F": "requester_or_buyer",
            "D": "receiving", "C": "receiving", "B": "purchasing", "A": "ap"}
IN_SAP = ("paid", "posted", "blocked", "parked")  # also the order in which matches are listed: a paid one first
NOT_IN_SAP = ("returned", "reversed")
CHARGE_KINDS = ("freight", "surcharge")
GOODS_KINDS = ("goods", "service", "other")
PAIRED_BY = ("position", "price", "text")  # strongest first
CONFLICT, POSITION_CONFLICT = "conflict", "position conflict"
SHORTEST_BEHIND_PREFIX = 4  # "REF1" is not "F1" with a prefix
RECEIPTS = ("GR", "SES")
THREE, FOUR = Decimal("0.001"), Decimal("0.0001")
COPIED = ("doc_id", "freight", "invoice_number", "invoice_date", "currency", "net_amount", "gross_amount",
          "po_numbers", "email_id", "received_at", "sender", "subject", "file_name", "doc_type", "unsure_fields")


# ---------------------------------------------------------------- input check

def check_tables(tables):
    """Stop with the table, row and field when the input does not follow contracts/tables.json."""
    if not isinstance(tables, dict):
        raise InputError("tables: expected an object that maps table names to lists of rows")
    missing = [t for t in REQUIRED if tables.get(t) is None]
    if missing:
        raise InputError(f"missing table(s): {', '.join(missing)}")
    unknown = sorted(str(t) for t in tables if t not in REQUIRED + OPTIONAL)
    if unknown:
        raise InputError(f"unknown table(s): {', '.join(unknown)}")
    for name in REQUIRED + OPTIONAL:
        rows = tables.get(name)
        if rows is None:
            continue
        problems = validate_table(name, rows, max_problems=5)
        if problems:
            raise InputError(f"table {name} is not valid: " + "; ".join(problems[:5]))
        for f in SPEC[name]["fields"]:
            convert = {"date": to_date, "datetime": to_datetime}.get(f["type"])
            if convert:
                for i, row in enumerate(rows):
                    if row[f["name"]] is not None:
                        convert(row[f["name"]], f"{name}[{i}].{f['name']}")


def with_conflicting_fields(tables):
    """Tables written before `conflicting_fields` existed: a row without the key counts as an empty list."""
    if not isinstance(tables, dict) or not isinstance(tables.get("invoices"), list):
        return tables  # check_tables says what is wrong
    rows = [{"conflicting_fields": [], **row} if isinstance(row, dict) else row for row in tables["invoices"]]
    return {**tables, "invoices": rows}


# ---------------------------------------------------------------- SAP facts, indexed once

@dataclass(eq=False)
class Item:
    """A PO item with the sums of its history (SPEC section 3)."""
    row: dict
    po_number: str
    number: str
    ordered_value: Decimal
    net_price: Decimal
    ordered_quantity: Decimal
    unit_key: str
    invoiced_value: Decimal = ZERO
    received_value: Decimal = ZERO
    invoiced_quantity: Decimal = ZERO
    received_quantity: Decimal = ZERO
    quantities_known: bool = True
    history: list = field(default_factory=list)
    taken: list = field(default_factory=list)  # (doc_id, value) of earlier invoices of this run on sheet A

    def __post_init__(self):
        self.clean_text = clean_text(self.row["item_text"])

    @property
    def is_free(self):
        return self.ordered_value == 0

    @property
    def active(self):
        return not self.row["deleted"] and not self.row["blocked"]

    @property
    def gr_required(self):
        return self.row["gr_required"]

    @property
    def room(self):
        return max(self.ordered_value - self.invoiced_value, ZERO)

    def add(self, row, where):
        value, quantity = to_decimal(row["value"], where + ".value"), to_decimal(row["quantity"], where + ".quantity")
        if quantity is None:
            self.quantities_known = False
        if row["event"] in RECEIPTS:
            self.received_value += value
            self.received_quantity += quantity or ZERO
        else:
            self.invoiced_value += value
            self.invoiced_quantity += quantity or ZERO
        self.history.append((row, value))

    def take(self, doc_id, value, quantity):
        """An invoice of this run that lands on A counts as invoiced from now on. Billing nothing takes nothing.

        When the invoice gives no comparable quantity, it is what the value buys at the PO price, so that later
        invoices are still compared by quantity and a price difference on them stays visible.
        """
        if quantity is None and value == 0:
            return
        self.invoiced_value += value
        if quantity is None and self.net_price:
            quantity = self.quantity_for(value)
        if quantity is None:
            self.quantities_known = False
        else:
            self.invoiced_quantity += quantity
        self.taken.append((doc_id, value))

    def quantity_for(self, value):
        """The whole quantity that costs this value to the cent, else three decimals."""
        exact = value / self.net_price
        whole = exact.quantize(Decimal(1), ROUND_HALF_UP)
        return whole if to_cents(whole * self.net_price) == to_cents(value) else exact.quantize(THREE, ROUND_HALF_UP)


@dataclass(eq=False)
class PurchaseOrder:
    number: str
    row: dict  # its first item: vendor, company and currency are the same on every item
    items: dict = field(default_factory=dict)
    unknown_items: set = field(default_factory=set)  # items that have history but no row in po_items

    @property
    def vendor_id(self):
        return self.row["vendor_id"]

    @property
    def vendor_name(self):
        return self.row["vendor_name"]

    @property
    def vendor_ids(self):
        """The ordering vendor and any invoicing party."""
        return {i.row[k] for i in self.items.values() for k in ("vendor_id", "invoicing_party_id")} - {None}

    @property
    def active_items(self):
        return [i for i in self.items.values() if i.active]

    def may_be_invoiced_by(self, vendor_id):
        return vendor_id in self.vendor_ids


class SapFacts:
    """All SAP tables, indexed once per run."""

    def __init__(self, tables, config):
        self.config, self.cent = config, config.cent
        self.vendors = VendorIndex(tables["vendors"])
        self.companies = CompanyIndex(tables.get("companies"))
        self.pos, self._pos_no_zeros = {}, {}
        self._read_po_items(tables["po_items"])
        self._read_history(tables["po_history"])
        self._read_sap_invoices(tables["sap_invoices"])
        self._pos_by_vendor = defaultdict(list)
        for po in self.pos.values():
            for vendor_id in po.vendor_ids:
                self._pos_by_vendor[vendor_id].append(po)
        self._open = {}

    def _read_po_items(self, rows):
        def order(entry):
            number = without_zeros(entry[1]["po_item"])
            return (len(number), number) if number.isdigit() else (99, number)

        for i, row in sorted(enumerate(rows), key=order):
            where = f"po_items[{i}]"
            po_number, number = clean_po(row["po_number"]), without_zeros(row["po_item"])
            if not po_number or not number:
                raise InputError(f"{where}: po_number and po_item must not be empty")
            po = self.pos.get(po_number)
            if po is None:
                po = self.pos[po_number] = PurchaseOrder(po_number, row)
                twin = self._pos_no_zeros.setdefault(without_zeros(po_number), po)
                if twin is not po:
                    raise InputError(f"{where}.po_number: {po_number} and {twin.number} differ only in leading zeros")
            for name in ("vendor_id", "company_code", "currency"):
                if row[name] != po.row[name]:
                    raise InputError(f"{where}.{name}: {row[name]!r} differs from {po.row[name]!r} on another item "
                                     f"of PO {po_number}")
            if number in po.items:
                raise InputError(f"{where}.po_item: item {number} of PO {po_number} appears twice")
            po.items[number] = Item(row, po_number, number, to_decimal(row["net_value"], where + ".net_value"),
                                    to_decimal(row["net_price"], where + ".net_price"),
                                    to_decimal(row["quantity"], where + ".quantity"),
                                    self.config.unit_key(row["unit"]))

    def _read_history(self, rows):
        for i, row in enumerate(rows):
            po = self.find_po(row["po_number"])
            if po is None:
                continue
            number = without_zeros(row["po_item"])
            if number in po.items:
                po.items[number].add(row, f"po_history[{i}]")
            else:
                po.unknown_items.add(number)

    def _read_sap_invoices(self, rows):
        self.sap_by_reference, self.sap_behind_prefix = defaultdict(list), defaultdict(list)
        self.parked_by_po, self.sap_by_date = defaultdict(list), defaultdict(list)
        for i, row in enumerate(rows):
            where = f"sap_invoices[{i}]"
            gross = to_decimal(row["gross_amount"], where + ".gross_amount")
            net = to_decimal(row["net_amount"], where + ".net_amount")
            entry = (row, gross, net)
            reference = clean_reference(row["reference"])
            self.sap_by_reference[reference].append(entry)
            for plain_reference in self.behind_prefix(reference):
                self.sap_behind_prefix[plain_reference].append(entry)
            if row["invoice_date"] and row["status"] in IN_SAP and not row["is_credit_note"]:
                self.sap_by_date[row["vendor_id"], row["invoice_date"]].append(entry)
            po = self.find_po(row["po_number"]) if row["po_number"] else None
            if po and row["status"] == "parked" and not row["is_credit_note"]:
                self.parked_by_po[po.number].append((row, gross if net is None else net))

    def behind_prefix(self, reference):
        """The plain numbers behind an accounts-payable prefix, zeros after the prefix ignored."""
        prefixes = self.config.sap_reference_prefixes
        return {clean_reference(reference[len(p):]) for p in prefixes if reference.startswith(p)} - {""}

    def same_number(self, case):
        """SAP rows (row, gross, net) of any vendor with the document's number (SPEC section 3, clean reference).

        A number that differs by a prefix counts only when it is long enough and the amount or the date agree too.
        """
        exact = self.sap_by_reference.get(case.reference, [])
        if len(case.reference) < SHORTEST_BEHIND_PREFIX:
            return exact
        prefixed = list(self.sap_behind_prefix.get(case.reference, []))
        for plain_reference in sorted(self.behind_prefix(case.reference)):
            prefixed += self.sap_by_reference.get(plain_reference, [])
        date = case.doc["invoice_date"]
        return exact + [(row, gross, net) for row, gross, net in prefixed
                        if case.same_amount(gross, net) or (date and row["invoice_date"] == date)]

    def find_po(self, printed):
        """Exact after removing spaces; else without leading zeros."""
        number = clean_po(printed)
        return self.pos.get(number) or (self._pos_no_zeros.get(without_zeros(number)) if number else None)

    def open_pos(self, vendor_id, net, printed=()):
        """Up to 3 POs of the vendor with room, closest to the invoice net first. None when the vendor is unknown."""
        if vendor_id is None:
            return None
        if vendor_id not in self._open:
            self._open[vendor_id] = {po.number: self._room_on(po) for po in self._pos_by_vendor.get(vendor_id, [])}
        others = ((number, room, asks) for number, (room, asks) in self._open[vendor_id].items()
                  if room > self.cent and number not in printed)
        closest = nsmallest(3, others, key=lambda p: (abs(p[1] - net), p[0]))
        return [{"po_number": n, "room": money(room), "requisitioner": asks} for n, room, asks in closest]

    @staticmethod
    def _room_on(po):
        active = po.active_items
        asks = next((i.row["requisitioner"] for i in active if i.row["requisitioner"]), None)
        return total(i.room for i in active), asks

    def room_changed(self, po_number):
        """An invoice of this run took room on this PO: refresh what open_pos remembers."""
        po = self.pos[po_number]
        for vendor_id in po.vendor_ids & self._open.keys():
            self._open[vendor_id][po_number] = self._room_on(po)


# ---------------------------------------------------------------- the invoice against its PO items

@dataclass(eq=False)
class Position:
    """An active PO item as this invoice sees it (SPEC section 5, "Figures per PO item")."""
    item: Item
    lines: list = field(default_factory=list)  # the core lines paired with it
    parked: Decimal = ZERO                     # share of parked invoices, only with count_parked_as_invoiced
    need: Decimal = None                       # net amount billed on it; None on basis total
    invoice_quantity: Decimal = None           # IQ

    # values

    @property
    def invoiced_value(self):
        return self.item.invoiced_value + self.parked

    @property
    def room(self):
        return max(self.item.ordered_value - self.invoiced_value, ZERO)

    @property
    def received_not_invoiced(self):
        if not self.item.gr_required:
            return self.room
        return max(self.item.received_value - self.invoiced_value, ZERO)

    @property
    def available(self):
        """What an invoice can bill on this item today."""
        return min(self.received_not_invoiced, self.room)

    @property
    def available_without_taken(self):
        """`available` as if no earlier invoice of this run had taken anything."""
        invoiced = self.invoiced_value - total(value for _, value in self.item.taken)
        limits = [self.item.ordered_value, self.item.received_value] if self.item.gr_required else [
            self.item.ordered_value]
        return max(min(limits) - invoiced, ZERO)

    @property
    def not_received(self):
        """The open part of the order that still needs a receipt."""
        return self.room - self.available if self.item.gr_required else ZERO

    # quantities, only when quantity_usable

    @property
    def open_quantity(self):
        return max(self.item.ordered_quantity - self.item.invoiced_quantity, ZERO)

    @property
    def quantity_to_invoice(self):
        """rnq: received quantity minus invoiced quantity."""
        if not self.item.gr_required:
            return self.open_quantity
        return max(self.item.received_quantity - self.item.invoiced_quantity, ZERO)

    @property
    def available_quantity(self):
        return min(self.quantity_to_invoice, self.open_quantity)

    @property
    def quantity_over(self):
        return max(self.invoice_quantity - self.open_quantity, ZERO)

    @property
    def quantity_missing(self):
        return max(self.invoice_quantity - self.quantity_to_invoice, ZERO)

    @property
    def value_at_po_price(self):
        return self.invoice_quantity * self.item.net_price

    # what the invoice lines say

    @property
    def goods_lines(self):
        """The lines whose quantity counts."""
        return [ln for ln in self.lines if ln["kind"] in GOODS_KINDS]

    @property
    def other_units(self):
        """Units printed on the lines that are not the unit of the PO item."""
        return list(dict.fromkeys(ln["unit"].strip() for ln in self.lines if units_differ(ln, self.item)))

    @property
    def priced_above(self):
        """Lines whose unit price is above the PO price, in the same unit."""
        ordered = self.item.net_price
        return [ln for ln in self.lines if ordered is not None and ln["highest_price"] is not None
                and ln["highest_price"] > ordered and not units_differ(ln, self.item)]

    @property
    def quantity_usable(self):
        """Step 4: can this item be compared by quantity?"""
        item = self.item
        return (item.row["item_category"] != "limit" and self.invoice_quantity is not None
                and item.net_price is not None and item.ordered_quantity is not None and item.quantities_known
                and not self.other_units)


class RunSoFar:
    """The documents of this run already judged, to find a second copy (station 2) and a look-alike (sheet A)."""

    def __init__(self):
        self.by_number, self.by_date = defaultdict(list), defaultdict(list)

    def add(self, case, sheet):
        if case.reference:
            self.by_number[case.reference, case.doc["doc_type"]].append((case, sheet))
        if case.vendor_id and case.doc["invoice_date"]:
            self.by_date[case.vendor_id, case.doc["invoice_date"], case.doc["doc_type"]].append(case)


def total(values):
    return sum(values, ZERO)


def units_differ(line, item):
    """Equivalent codes are equal; a missing unit on either side is not a difference."""
    return bool(line["unit_key"] and item.unit_key and line["unit_key"] != item.unit_key)


def add_prices(line):
    """`price`: the unit price printed, else amount / quantity. `highest_price`: the higher of the two.
    `is_return`: a negative line with a position, or of goods or service, gives something back; not a discount.

    A line that prints the order's price but bills more per unit must not pass the price check.
    """
    printed, billed = line["unit_price"], None
    line["is_return"] = (line["amount"] is not None and line["amount"] < 0
                         and (bool(line["po_item"]) or line["kind"] in ("goods", "service")))
    if line["quantity"] is not None and line["quantity"] < 0:
        line["quantity"] = None  # says nothing about what is billed
    if line["amount"] is not None and line["quantity"]:
        billed = line["amount"] / line["quantity"]
    line["price"] = billed if printed is None else printed
    line["highest_price"] = max((x for x in (printed, billed) if x is not None), default=None)


def shown_price(number):
    """A price computed from amount / quantity can have endless decimals: four are shown."""
    return price(number if number is None or number.as_tuple().exponent >= -6 else number.quantize(FOUR))


def invoice_quantity(lines):
    """Sum of the line quantities, or None when one is missing."""
    if not lines or any(ln["quantity"] is None for ln in lines):
        return None
    return total(ln["quantity"] for ln in lines)


def spread_parked(positions, parked):
    """Share a parked total over the items in proportion to room, in whole cents that add up to the total."""
    room = total(p.room for p in positions)
    open_positions = [p for p in positions if p.room > 0]
    left = parked
    for p, p_room in [(p, p.room) for p in open_positions]:
        p.parked = left if p is open_positions[-1] else to_cents(parked * p_room / room)
        left -= p.parked


# ---------------------------------------------------------------- one document

class Case:
    """One document on its way through the stations."""

    def __init__(self, doc, where, facts, config, run_so_far):
        self.doc, self.facts, self.config, self.cent = doc, facts, config, config.cent
        self.run_so_far = run_so_far
        self.is_credit_note = doc["doc_type"] == "credit_note"
        self.net, self.tax, self.gross = (
            to_decimal(doc[k], f"{where}.{k}") for k in ("net_amount", "tax_amount", "gross_amount"))
        self.lines = [
            {**ln, **{k: to_decimal(ln[k], f"{where}.lines[{i}].{k}") for k in ("quantity", "unit_price", "amount")},
             "po_number": clean_po(ln["po_number"]), "po_item": without_zeros(ln["po_item"]),
             "unit_key": config.unit_key(ln["unit"])}
            for i, ln in enumerate(doc["lines"])]
        for ln in self.lines:
            add_prices(ln)
        self.reference = clean_reference(doc["invoice_number"])
        self.notes, self.earlier_returned, self.not_found, self.taken_by_earlier = [], [], [], []
        numbers = [*doc["po_numbers"], *(ln["po_number"] for ln in doc["lines"] if ln["po_number"])]
        self.printed = list({clean_po(p): p for p in reversed(numbers) if clean_po(p)}.values())[::-1]
        self.found = list({po.number: po for po in map(facts.find_po, self.printed) if po}.values())
        self.vendor_id, self.vendor_found_by = facts.vendors.find(doc, self.found)
        self.valid = []
        self.alike = None  # possible_duplicates, known after station 2
        self.bank_account_check = None
        if self.vendor_id is not None:
            self.bank_account_check = facts.vendors.bank_account_check(self.vendor_id, doc["vendor_iban"])
            if self.bank_account_check == "differs":
                self.note("bank_differs")

    # -- helpers

    def note(self, key, **values):
        self.notes.append(reasons.note(key, self.config.language, **values))

    def detail(self, key, **values):
        return reasons.detail(key, self.config.language, **values)

    def result(self, sheet, station, code, evidence, po="", who_name=None, variant=None, shown=()):
        """The finished `results` row. `shown`: the positions behind invoiced_value, when the sentence prints it."""
        if self.bank_account_check:
            evidence["bank_account_check"] = self.bank_account_check
        if self.alike is not None:
            evidence["possible_duplicates"] = self.alike
        if self.not_found:
            evidence["po_numbers_not_found"] = self.not_found
        if self.earlier_returned:
            evidence["earlier_returned"] = self.earlier_returned
        if self.taken_by_earlier:
            evidence["taken_by_earlier"] = self.taken_by_earlier
        evidence["notes"] = self.notes
        taken = total(value for p in shown for _, value in p.item.taken)
        doc = self.doc
        row = {k: list(doc[k]) if isinstance(doc[k], list) else doc[k] for k in COPIED}
        row.update(
            sheet=sheet, station=station, reason_code=code, who_acts=WHO_ACTS[sheet], who_name=who_name,
            reason_text=reasons.reason_text(code, evidence, self.config.language, po, doc["invoice_number"], variant,
                                            money(taken) if taken else None),
            is_credit_note=self.is_credit_note, vendor_id=self.vendor_id, vendor_found_by=self.vendor_found_by,
            vendor_name=self.facts.vendors.name_of(self.vendor_id) or doc["vendor_name"], evidence=evidence)
        return {f["name"]: row[f["name"]] for f in SPEC["results"]["fields"]}

    def by_hand(self, station, code, detail, po="", po_currency=None, variant=None):
        return self.result("0", station, code, {"detail": detail, "po_currency": po_currency}, po,
                           variant=variant)

    def run(self):
        for station in (self.station_1_is_invoice, self.station_2_is_new, self.station_3_has_po,
                        self.station_4_po_exists, self.not_matched_yet, self.station_5_has_room,
                        self.station_6_is_received, self.station_7_amount_fits):
            landed = station()
            if landed:
                return landed
            if station == self.station_2_is_new and self.vendor_id is not None:
                self.find_possible_duplicates()
        return self.ready()

    # -- station 1

    def station_1_is_invoice(self):
        doc, minimum = self.doc, self.config.min_type_confidence
        confidence = Decimal(str(doc["doc_type_confidence"]))
        if doc["doc_type"] == "unreadable":
            return self.by_hand(1, "unreadable", doc["reader_notes"])
        if confidence < minimum:
            return self.by_hand(1, "unsure_type", self.detail(
                "unsure_type", doc_type=doc["doc_type"], confidence=self.confidence(confidence),
                minimum=self.confidence(minimum)))
        if doc["doc_type"] not in ("invoice", "credit_note"):
            return self.result("1", 1, "not_invoice",
                               {"doc_type": doc["doc_type"], "mentions_invoice": doc["invoice_number"]})
        missing = [] if self.reference else ["invoice_number"]
        if self.net is None and self.gross is None:
            missing.append("amounts")
        elif self.net is None and self.tax is None:
            missing.append("net_without_tax")
        if missing:
            return self.by_hand(1, "missing_fields", ", ".join(self.detail(m) for m in missing))
        if self.net is None:
            self.net = self.gross - self.tax
            self.note("net_computed")
        if self.net <= 0 and not self.is_credit_note:
            amount = reasons.format_amount(money(self.net), self.config.language)
            return self.by_hand(1, "missing_fields", self.detail("not_positive", amount=amount))
        if doc["conflicting_fields"]:
            return self.by_hand(1, "files_disagree",
                                reasons.field_names(doc["conflicting_fields"], self.config.language))
        return None

    def confidence(self, number):
        return reasons.format_quantity(price(number), self.config.language)

    # -- station 2

    def station_2_is_new(self):
        same = [row for row, gross, net in self.facts.same_number(self)
                if (row["vendor_id"] == self.vendor_id if self.vendor_id is not None else self.same_amount(gross, net))]
        same = [r for r in same if r["is_credit_note"] is None or r["is_credit_note"] == self.is_credit_note]
        self.earlier_returned = self.sap_documents(same, NOT_IN_SAP)
        documents = self.sap_documents(same, IN_SAP)
        if documents:
            if self.vendor_id is None:
                vendors = sorted({r["vendor_id"] for r in same if r["status"] in IN_SAP})
                self.note("sap_vendor", vendors=", ".join(vendors))
            return self.duplicate("already_in_sap", documents)
        first = next(((other.doc["doc_id"], sheet)
                      for other, sheet in self.run_so_far.by_number.get((self.reference, self.doc["doc_type"]), [])
                      if (other.vendor_id == self.vendor_id if other.vendor_id and self.vendor_id
                          else self.same_amount(other.gross, other.net))), None)
        return self.duplicate("repeated_in_batch", [], *first) if first else None

    def same_amount(self, gross, net):
        """Gross to the cent; the net when a gross is missing on either side."""
        mine, other = (self.net, net) if self.gross is None or gross is None else (self.gross, gross)
        return mine is not None and other is not None and abs(mine - other) <= self.cent

    @staticmethod
    def in_order(rows, statuses):
        return sorted((r for r in rows if r["status"] in statuses),
                      key=lambda r: (statuses.index(r["status"]), r["posting_date"] or "", r["doc_number"] or ""))

    def sap_documents(self, rows, statuses):
        keys = ("doc_number", "status", "posting_date", "payment_date", "gross_amount", "currency")
        return [{k: money(Decimal(r[k])) if k == "gross_amount" and r[k] is not None else r[k] for k in keys}
                for r in self.in_order(rows, statuses)]

    def look_alike(self, row=None, case=None):
        """An entry of possible_duplicates: a SAP row, or a document of this run."""
        if row:
            return {**self.sap_documents([row], (row["status"],))[0], "reference": row["reference"], "doc_id": None}
        return {"doc_number": None, "status": None, "posting_date": None, "payment_date": None,
                "gross_amount": money(case.gross), "currency": case.doc["currency"],
                "reference": case.doc["invoice_number"], "doc_id": case.doc["doc_id"]}

    def duplicate(self, code, documents, first_doc_id=None, first_sheet=None):
        by_reference = code == "already_in_sap" and self.vendor_id is None
        return self.result("2", 2, code, {"sap_documents": documents, "first_doc_id": first_doc_id,
                                          "first_sheet": first_sheet,
                                          "vendor_matched_by_reference": by_reference})

    # -- station 3

    def station_3_has_po(self):
        if self.printed:
            return None
        vendor = self.facts.vendors.by_id.get(self.vendor_id)
        return self.result("3", 3, "no_po", {"vendor_open_pos": self.facts.open_pos(self.vendor_id, self.net),
                                             "is_carrier": vendor["is_carrier"] if vendor else None})

    # -- station 4

    def station_4_po_exists(self):
        """An unknown supplier stops here; then every printed number must be a valid PO of this supplier."""
        if self.vendor_id is None:
            return self.vendor_unknown()
        self.not_found = [p for p in self.printed if not self.facts.find_po(p)]
        if self.not_found:
            return self.po_problem("po_not_found", [])
        for code, _, passes in self.po_checks():
            failing = [po for po in self.found if not passes(po)]
            if failing:
                return self.po_problem(code, failing)
        self.valid = self.found
        inactive = self.inactive_positions(self.valid)
        if inactive:
            numbers = {i.po_number for i in inactive}
            return self.po_problem("po_deleted_or_blocked", [p for p in self.valid if p.number in numbers], inactive)
        self.ignore_unknown_positions()
        return None

    def po_checks(self):
        """(reason, note, check) in the order of the table of station 4."""
        buyer = self.facts.companies.find(self.doc)
        return (("po_other_vendor", "po_vendor", lambda po: po.may_be_invoiced_by(self.vendor_id)),
                ("po_other_company", "po_company", lambda po: buyer is None or po.row["company_code"] == buyer),
                ("po_deleted_or_blocked", "po_inactive", lambda po: bool(po.active_items)))

    def vendor_name_on(self, po):
        return po.vendor_name or self.facts.vendors.name_of(po.vendor_id) or po.vendor_id

    def vendor_unknown(self):
        evidence = self.printed_vendor()
        printed = {k: v or self.unknown for k, v in evidence["printed_vendor"].items()}
        return self.result("0", 4, "vendor_unknown", {
            "detail": self.detail("printed_vendor", **printed), "po_currency": None, **evidence,
        }, ", ".join(self.printed))

    @property
    def unknown(self):
        return reasons.LABELS[self.config.language]["phrases"]["unknown"]

    def printed_vendor(self):
        """The evidence of vendor_unknown."""
        doc, rows = self.doc, [row for row, _, _ in self.facts.same_number(self)]
        return {
            "printed_vendor": {"name": doc["vendor_name"], "vat": doc["vendor_vat"],
                               "bank_account": doc["vendor_iban"]},
            "po_vendor_name": ", ".join(dict.fromkeys(self.vendor_name_on(po) for po in self.found)) or None,
            "possible_duplicates": [self.look_alike(row) for row in self.in_order(rows, IN_SAP + NOT_IN_SAP)]}

    def items_printed(self, line, pos):
        """The items of `pos` a line may mean: on the PO it names, else on any. None when it names another PO."""
        if line["po_number"]:
            named = self.facts.find_po(line["po_number"])
            if named not in pos:
                return None
            pos = [named]
        return [po.items[line["po_item"]] for po in pos if line["po_item"] in po.items]

    def inactive_positions(self, pos):
        """Deleted or blocked items a line names, by position or by text, when no active item has the same."""
        inactive, by_text = {}, defaultdict(list)
        for po in pos:
            for i in po.items.values():
                by_text[i.clean_text].append(i)
        for ln in self.lines:
            text = clean_text(ln["text"])
            for items in (self.items_printed(ln, pos) if ln["po_item"] else None, by_text.get(text) if text else None):
                if items and not any(i.active for i in items):
                    inactive.update(dict.fromkeys(items))
        return list(inactive)

    def ignore_unknown_positions(self):
        """A printed position that is on none of the valid POs says nothing: the line counts as without position."""
        unknown = {}
        for ln in self.lines:
            if ln["po_item"] and self.items_printed(ln, self.valid) == []:
                po = ln["po_number"] or ", ".join(p.number for p in self.valid)
                unknown[po, ln["po_item"]] = None
                ln["po_item"] = ""
        for po, number in unknown:
            self.note("position_unknown", po=po, item=number)

    def po_problem(self, code, pos, inactive=()):
        """Sheet E. `pos`: the POs the reason is about; `inactive`: deleted or blocked items the invoice prints."""
        valid = []
        for po in self.found:
            note = next((note for _, note, passes in self.po_checks() if not passes(po)), None)
            if note is None:
                valid.append(po.number)
            elif po not in pos:
                self.note(note, po=po.number)
        names = [self.vendor_name_on(po) for po in pos]
        asked = [*inactive, *(i for po in pos for i in po.items.values())]
        asks = next((i.row["requisitioner"] for i in asked if i.row["requisitioner"]), None)
        label = ", ".join(po.number for po in pos) or ", ".join(self.not_found)
        if inactive:
            label = self.items_label(inactive)
            for i in inactive:
                self.note("position_inactive", po=i.po_number, item=i.number)
        evidence = {
            "po_printed": self.printed, "po_found": valid,
            "po_vendor_name": ", ".join(dict.fromkeys(names)) or None,
            "po_company_code": ", ".join(dict.fromkeys(po.row["company_code"] for po in pos)) or None,
            "candidates": self.facts.open_pos(self.vendor_id, self.net, [po.number for po in self.found]),
        }
        if inactive:
            evidence["positions"] = [{"po_number": i.po_number, "po_item": i.number} for i in inactive]
        return self.result("E", 4, code, evidence, po=label, who_name=asks)

    def not_matched_yet(self):
        """Credit notes, other currencies (end of station 4) and lines that do not add up (step 1) stop here."""
        po = ", ".join(p.number for p in self.valid)
        if self.is_credit_note:
            return self.by_hand(4, "credit_note", self.detail("credit_note"), po)
        currencies = list(dict.fromkeys(p.row["currency"].strip().upper() for p in self.valid))
        po_currency, own = ", ".join(currencies), (self.doc["currency"] or "").strip().upper()
        if own and currencies != [own]:
            return self.by_hand(4, "currency_differs", self.detail(
                "currency_differs", currency=own, po_currency=po_currency), po, po_currency)
        if len(currencies) > 1:
            return self.by_hand(4, "currency_differs", self.detail("currencies_mixed", po_currency=po_currency),
                                po, po_currency)
        if not own:
            self.note("no_currency", currency=po_currency)
        amounts = [ln["amount"] for ln in self.lines if ln["amount"] is not None]
        billed = total(amounts)
        if amounts and abs(billed - self.net) > self.cent:
            language = self.config.language
            return self.by_hand(5, "missing_fields", self.detail(
                "lines_other_sum", lines=reasons.format_amount(money(billed), language),
                net=reasons.format_amount(money(self.net), language)), po)
        if any(ln["is_return"] for ln in self.lines):
            return self.by_hand(5, "credit_note", self.detail("return_line"), po, variant="credit_line")
        self.prepare_match()
        return None

    # -- stations 5, 6 and 7: what is compared with what

    def prepare_match(self):
        """Steps 1 to 4 of the match: usable lines, charges, pairing, and quantity form or value form."""
        self.active = [i for po in self.valid for i in po.active_items]
        self.positions = positions = {i: Position(i) for i in self.active}
        self.parked = [entry for po in self.valid for entry in self.facts.parked_by_po.get(po.number, [])]
        if self.config.count_parked_as_invoiced:
            for po in self.valid:
                amounts = [a for _, a in self.facts.parked_by_po.get(po.number, []) if a is not None]
                spread_parked([positions[i] for i in po.active_items], total(amounts))

        pairs = [(ln, *self.pair(ln)) for ln in self.usable_lines()]
        for ln, _, method in pairs:
            if method == CONFLICT:
                self.note("price_and_text_differ", text=ln["text"])
            elif method == POSITION_CONFLICT:
                self.note("position_and_text_differ", text=ln["text"], item=ln["po_item"])
        self.unpaired_lines = [ln for ln, item, _ in pairs if item is None]
        pairs, self.charge_lines = self.split_charges(pairs)
        core_lines = [ln for ln, _, _ in pairs]
        self.charges = total(ln["amount"] for ln in self.charge_lines)
        self.net_core = self.billed - self.charges
        self.paired_by = None
        if pairs and all(item for _, item, _ in pairs):
            self.basis = "item"
            self.paired_by = max((method for _, _, method in pairs), key=PAIRED_BY.index)
            for ln, item, _ in pairs:
                positions[item].lines.append(ln)
            self.touched = [positions[i] for i in dict.fromkeys(item for _, item, _ in pairs)]
            for p in self.touched:
                p.need = total(ln["amount"] for ln in p.lines)
        elif len(self.active) == 1:
            self.basis = "single_item"
            self.touched = [positions[self.active[0]]]
            self.touched[0].lines = core_lines
            self.touched[0].need = self.net_core
        else:
            self.basis = "total"
            self.touched = list(positions.values())
        for p in self.touched:
            p.invoice_quantity = invoice_quantity(p.goods_lines)
        parked_counts = self.config.count_parked_as_invoiced and self.parked
        self.by_quantity = self.basis != "total" and not parked_counts and all(p.quantity_usable for p in self.touched)
        self.received_not_invoiced = total(p.received_not_invoiced for p in self.touched)
        self.available = total(p.available for p in self.touched)
        self.room = total(p.room for p in self.touched)
        self.still_to_receive = total(p.not_received for p in self.touched)  # U
        self.add_match_notes()

    def usable_lines(self):
        """Step 1: the lines with an amount (they add up to the net), without the discounts.

        A discount never offsets a gap: `billed` is what the other lines bill, the net plus the discounts.
        """
        lines = [ln for ln in self.lines if ln["amount"] is not None]
        if self.lines and not lines:
            self.note("lines_no_amount")
        discounts = -total(ln["amount"] for ln in lines if ln["amount"] < 0)
        self.billed = self.net + discounts
        if discounts:
            self.note("discount", amount=reasons.format_amount(money(discounts), self.config.language))
        return [ln for ln in lines if ln["amount"] >= 0]

    def split_charges(self, pairs):
        """Step 3: (core pairs, charge lines), from the pairs (line, item, method) of step 2."""
        only = self.active[0] if len(self.active) == 1 else None  # a line without a pair bills the only item there is
        positive = [ln for ln, _, _ in pairs if ln["amount"] > 0]
        carrier = self.doc["freight"] == "carrier_invoice" or all(ln["kind"] in CHARGE_KINDS for ln in positive)
        goods_items = {item or only for ln, item, _ in pairs if ln["kind"] in GOODS_KINDS}

        def has_own_item(ln, item, taken_items):
            """The order has an item for this charge: its price or text names it, printed position or not."""
            return item is not None and item not in taken_items and [item] in self.named_by(ln)

        freight_items = {item or only for ln, item, _ in pairs if ln["kind"] == "freight"
                         and (carrier or has_own_item(ln, item, goods_items))}

        def is_core(ln, item, method):
            if ln["kind"] == "freight":
                return carrier or has_own_item(ln, item, goods_items)
            if ln["kind"] == "surcharge":
                return len(positive) == 1 or (method in ("price", "text")
                                              and has_own_item(ln, item, goods_items | freight_items))
            return True

        return [pair for pair in pairs if is_core(*pair)], [pair[0] for pair in pairs if not is_core(*pair)]

    def candidates_of(self, line):
        """The active items a line may bill: those of the PO it prints, else of all valid POs."""
        if not line["po_number"]:
            return self.active
        named = self.facts.find_po(line["po_number"])
        return [i for i in self.active if named and i.po_number == named.number]

    def at_position(self, line):
        return [i for i in self.candidates_of(line) if i.number == line["po_item"]]

    def named_by(self, line):
        """([item its price names], [item its text names]): the one item each of them fits, empty when not exactly one.

        A position found on several POs narrows the choice to those items.
        """
        at_position = self.at_position(line)
        items = self.candidates_of(line) if len(at_position) < 2 else at_position
        text = clean_text(line["text"])
        by_price = [i for i in items if line["price"] is not None and i.net_price == line["price"]]
        by_text = [i for i in items if text and i.clean_text == text]
        return (by_price if len(by_price) == 1 and not units_differ(line, by_price[0]) else [],
                by_text if len(by_text) == 1 else [])

    def pair(self, line):
        """Step 2: (item, method) for a line: by position, then a unique price, then a unique text; else (None, None).

        A text that names an item at another item's price proves nothing: (None, CONFLICT). Nor does a position when
        price and text both name another item: (None, POSITION_CONFLICT). A position found on several POs is not a pair.
        """
        at_position = self.at_position(line)
        by_price, by_text = self.named_by(line)
        if len(at_position) == 1:
            other_item = by_price and by_price == by_text and by_price != at_position
            return (None, POSITION_CONFLICT) if other_item else (at_position[0], "position")
        if by_price:
            text = clean_text(line["text"])
            names_another = text != by_price[0].clean_text and text and any(i.clean_text == text for i in self.active)
            return (None, CONFLICT) if names_another else (by_price[0], "price")
        return (by_text[0], "text") if by_text else (None, None)

    def add_match_notes(self):
        for po in self.valid:
            if po.unknown_items:
                self.note("history_unknown_item", po=po.number, items=", ".join(sorted(po.unknown_items)))
        if self.basis == "total":
            self.note("totals_one_po" if len(self.valid) == 1 else "totals_many_pos",
                      pos=len(self.valid), items=len(self.active))
        for p in self.touched:
            for unit in p.other_units:
                self.note("unit_differs", item=p.item.number, invoice_unit=unit, po_unit=p.item.row["unit"].strip())
            if p.item.row["final_invoice"]:
                self.note("final_invoice", item=p.item.number)
        taken = defaultdict(Decimal)
        for p in self.touched:
            for doc_id, value in p.item.taken:
                taken[doc_id] += value
        if taken:
            self.taken_by_earlier = [{"doc_id": doc_id, "value": money(value)} for doc_id, value in taken.items()]
            self.note("taken_by_earlier")
        if self.parked and self.config.count_parked_as_invoiced:
            self.note("parked_counted")
        without_amount = sum(1 for _, amount in self.parked if amount is None)
        if without_amount:
            self.note("parked_no_amount", n=without_amount)

    # -- shared evidence

    def po_label(self, positions):
        """PO numbers in words; with the items when the invoice names them."""
        if self.basis == "item":
            return self.items_label([p.item for p in positions])
        return ", ".join(dict.fromkeys(p.item.po_number for p in positions))

    def items_label(self, items):
        by_po = {}
        for i in items:
            by_po.setdefault(i.po_number, []).append(i.number)
        return ", ".join(reasons.po_with_items(po, items, self.config.language) for po, items in by_po.items())

    def parked_on_po(self):
        rows = sorted(self.parked, key=lambda e: (e[0]["posting_date"] or "", e[0]["doc_number"] or "",
                                                  e[0]["reference"]))
        return {"count": len(rows), "total": money(total(a for _, a in rows if a is not None)),
                "documents": [{"reference": r["reference"], "doc_number": r["doc_number"],
                               "net_amount": r["net_amount"], "gross_amount": r["gross_amount"],
                               "currency": r["currency"]} for r, _ in rows]}

    # -- station 5

    def station_5_has_room(self):
        if self.by_quantity:
            full = [p for p in self.touched if p.quantity_over or p.value_at_po_price > p.room + self.cent]
        elif self.basis == "total":
            full = self.touched if self.room <= self.cent else []
        else:
            full = [p for p in self.touched if not p.item.is_free and p.room <= self.cent]
        if full:
            exhausted = all(p.room <= self.cent and not p.item.is_free for p in full) or self.basis == "total"
            return self.used_up(5, full, None if exhausted else "po_used_up_open")
        only_limits = all(p.item.row["item_category"] == "limit" for p in self.touched)
        if only_limits and self.net - self.room > self.cent:  # SPEC station 5: the whole net, charges included
            return self.used_up(5, self.touched, "po_used_up_limit")
        return None

    def used_up(self, station, full, variant=None):
        """Sheet F. `full`: the touched items the invoice does not fit on; the figures are theirs."""
        if len(full) < len(self.touched):
            self.note("some_items_used_up", used=len(full), touched=len(self.touched))
        over_by_quantity = None
        if self.by_quantity:
            for p in full:
                self.note_over(p)
            if len({p.item.unit_key for p in full}) == 1:
                over_by_quantity = total(p.quantity_over for p in full)
            over_by = total(max(p.value_at_po_price - p.room, ZERO) for p in full)
        elif variant == "po_used_up_limit":
            over_by = max(self.net - self.room, ZERO)  # a limit has to carry the whole net
        elif self.basis == "item":
            over_by = total(max(p.need - p.room, ZERO) for p in full)
        else:
            over_by = max(self.net_core - self.room, ZERO)
        first = full[0].item.row
        posted = [(row, value) for p in full for row, value in p.item.history if row["event"] == "IR"]
        posted.sort(key=lambda e: (e[0]["posting_date"] or "", e[0]["doc_number"] or ""))
        return self.result("F", station, "po_used_up", {
            "match_basis": self.basis, "paired_by": self.paired_by,
            "ordered_value": money(total(p.item.ordered_value for p in full)),
            "invoiced_value": money(total(p.invoiced_value for p in full)),
            "room": money(total(p.room for p in full)), "invoice_net": money(self.net), "over_by": money(over_by),
            "over_by_quantity": plain(over_by_quantity),
            "posted_against_po": [{"reference": r["reference"], "doc_number": r["doc_number"],
                                   "posting_date": r["posting_date"], "value": money(v)} for r, v in posted],
            "parked_on_po": self.parked_on_po(), "requisitioner": first["requisitioner"],
            "purchasing_group": first["purchasing_group"],
        }, po=self.po_label(full), who_name=first["requisitioner"] or first["purchasing_group"],
            variant=variant, shown=full)

    def note_over(self, p):
        language = self.config.language
        quantity = reasons.format_quantity(plain(p.invoice_quantity), language)
        if p.quantity_over:
            self.note("over_quantity", item=p.item.number, quantity=quantity,
                      open_quantity=reasons.format_quantity(plain(p.open_quantity), language))
        if p.value_at_po_price > p.room + self.cent:
            self.note("over_value", item=p.item.number, quantity=quantity,
                      value=reasons.format_amount(money(p.value_at_po_price), language),
                      room=reasons.format_amount(money(p.room), language))

    # -- station 6

    def station_6_is_received(self):
        """The items that need a receipt and lack it decide between D, C and going on."""
        if self.basis == "total":
            open_part = [p for p in self.touched if p.not_received > 0]
            if self.received_not_invoiced <= self.cent:
                return self.not_received("D", "nothing_received", open_part)
            if self.net_core > self.received_not_invoiced + self.cent and self.still_to_receive > self.cent:
                return self.not_received("C", "partly_received", open_part)
            return None
        need_receipt = [p for p in self.touched if p.item.gr_required]
        if self.by_quantity:
            lacking = [p for p in need_receipt if p.quantity_missing]
            if not lacking:
                return None
            if not total(p.quantity_to_invoice for p in need_receipt):
                return self.not_received("D", "nothing_received", lacking)
            return self.not_received("C", "partly_received", lacking)
        need_receipt = [p for p in need_receipt if not p.item.is_free]
        lacking = [p for p in need_receipt if p.received_not_invoiced + self.cent < p.need]
        if not lacking:
            return None
        if total(p.received_not_invoiced for p in need_receipt) <= self.cent:
            return self.not_received("D", "nothing_received", lacking)
        lacking = [p for p in lacking if p.received_not_invoiced < p.room - self.cent]
        return self.not_received("C", "partly_received", lacking) if lacking else None

    def not_received(self, sheet, code, lacking):
        """Sheets D and C. `lacking`: the items without the receipt; the first one says who to ask."""
        missing_quantity = None
        if self.by_quantity:
            missing_value = total(p.quantity_missing * p.item.net_price for p in lacking)
            if len({p.item.unit_key for p in lacking}) == 1:
                missing_quantity = total(p.quantity_missing for p in lacking)
        elif self.basis == "total":
            missing_value = min(max(self.net_core - self.available, ZERO), self.still_to_receive)
        else:
            missing_value = total(max(min(p.need, p.room) - p.received_not_invoiced, ZERO) for p in lacking)
        first = (lacking or self.touched)[0].item
        waiting = None
        if self.doc["received_at"]:
            waiting = (self.config.as_of - to_date(self.doc["received_at"][:10], "invoices.received_at")).days
        return self.result(sheet, 6, code, {
            "match_basis": self.basis, "paired_by": self.paired_by,
            "ordered_value": money(total(p.item.ordered_value for p in self.touched)),
            "received_value": money(total(p.item.received_value for p in self.touched)),
            "invoiced_value": money(total(p.invoiced_value for p in self.touched)),
            "received_not_invoiced": money(self.received_not_invoiced), "invoice_net": money(self.net),
            "missing_value": money(missing_value), "missing_quantity": plain(missing_quantity),
            "needs": self.needs(first), "requisitioner": first.row["requisitioner"], "plant": first.row["plant"],
            "delivery_date": first.row["delivery_date"], "days_waiting": waiting, "parked_on_po": self.parked_on_po(),
        }, po=self.po_label(self.touched), who_name=first.row["requisitioner"] or first.row["plant"],
            shown=self.touched)

    @staticmethod
    def needs(item):
        """GR or SES: what the item already uses; before any receipt, what its category uses."""
        used = [row["event"] for row, _ in item.history if row["event"] in RECEIPTS]
        return used[-1] if used else "GR" if item.row["item_category"] == "standard" else "SES"

    # -- station 7

    def item_gap(self, p, available):
        """What the invoice bills on one item beyond what the PO supports; never below 0, never netted."""
        excess = total((ln["highest_price"] - p.item.net_price) * ln["quantity"] for ln in p.priced_above
                       if ln["quantity"] is not None)
        supported = to_cents(p.value_at_po_price) if self.by_quantity else available(p)
        return max(p.need - supported, min(to_cents(excess), p.need), ZERO)

    def gap(self, available):
        """Gap of station 7; `available` gives the figure to use for each item. None: totals prove nothing."""
        if self.basis != "total":
            return total(self.item_gap(p, available) for p in self.touched) + self.charges
        on_order = total(available(p) for p in self.touched)
        if self.net_core > on_order + self.cent:
            return self.billed - on_order
        if self.net_core >= on_order - self.cent and self.still_to_receive <= self.cent:
            return self.charges
        return None

    def station_7_amount_fits(self):
        gap = self.gap(lambda p: p.available)
        if gap is None:
            return self.lines_not_matched()
        no_size = any(ln["quantity"] is None for p in self.touched for ln in p.priced_above)
        if gap <= self.cent and not no_size:
            return None
        gap_alone = self.gap(lambda p: p.available_without_taken) or ZERO  # had no earlier invoice taken anything
        if self.taken_by_earlier and not no_size and gap_alone <= self.cent:
            full = [p for p in self.touched if self.basis != "item" or p.need > p.available + self.cent]
            self.note("earlier_used_order")
            return self.used_up(7, full or self.touched, "po_used_up_earlier")
        if no_size:
            self.note("price_without_quantity")
        sized = gap > self.cent
        first = self.touched[0].item.row
        return self.result("B", 7, "amount_gap", {
            "match_basis": self.basis, "paired_by": self.paired_by,
            "expected_value": money(self.net - gap) if sized else None, "invoice_net": money(self.net),
            "gap": money(gap) if sized else None, "gap_explained_by": self.explain(gap),
            "unpaired_charges": [{"text": ln["text"], "amount": money(ln["amount"]), "kind": ln["kind"]}
                                 for ln in self.charge_lines],
            "item_detail": [] if self.basis == "total" else [self.item_detail(p) for p in self.touched],
            "purchasing_group": first["purchasing_group"], "requisitioner": first["requisitioner"],
            "parked_on_po": self.parked_on_po(),
        }, po=self.po_label(self.touched), who_name=first["purchasing_group"],
            variant="amount_gap_price" if not sized else "amount_gap_discount" if self.billed > self.net else None)

    def lines_not_matched(self):
        return self.result("0", 7, "lines_not_matched", {
            "detail": self.detail("lines_not_matched"), "po_currency": None, "match_basis": self.basis,
            "paired_by": self.paired_by, "invoice_net": money(self.net),
            "unpaired_lines": [{"text": ln["text"], "quantity": plain(ln["quantity"]),
                                "unit_price": price(ln["unit_price"]), "amount": money(ln["amount"])}
                               for ln in self.unpaired_lines],
            "items_available": [{"po_number": p.item.po_number, "po_item": p.item.number,
                                 "item_text": p.item.row["item_text"], "net_price": price(p.item.net_price),
                                 "available": money(p.available)} for p in self.touched],
        }, self.po_label(self.touched))

    def explain(self, gap):
        sums = {kind: [ln["amount"] for ln in self.charge_lines if ln["kind"] == kind] for kind in CHARGE_KINDS}
        for name, amounts in (("freight_lines", sums["freight"]), ("surcharge_lines", sums["surcharge"]),
                              ("freight_and_surcharge_lines", sums["freight"] + sums["surcharge"])):
            if amounts and abs(total(amounts) - gap) <= self.cent:
                return name
        return "unexplained"

    @staticmethod
    def item_detail(position):
        above = [ln["highest_price"] for ln in position.priced_above]
        prices = {max(above)} if above else {ln["price"] for ln in position.goods_lines or position.lines}
        return {"po_item": position.item.number, "po_price": price(position.item.net_price),
                "invoice_price": shown_price(prices.pop()) if len(prices) == 1 else None,
                "quantity": plain(position.invoice_quantity)}

    # -- before sheet A

    def last_check(self):
        """(reason_code, extra evidence, wording) of the first of the six last checks that holds, else None."""
        doc, config = self.doc, self.config
        if config.missing_currency_blocks_a and not (doc["currency"] or "").strip():
            return "missing_fields", {"detail": self.detail("currency")}, None
        key_fields = [*config.key_fields, *(["tax_amount"] if doc["net_amount"] is None else [])]
        unsure = [name for name in dict.fromkeys(key_fields) if name in doc["unsure_fields"]]
        if config.unsure_fields_block_a and unsure:
            return "unsure_reading", {"detail": reasons.field_names(unsure, config.language)}, None
        if config.weak_vendor_match_blocks_a and self.vendor_is_weak():
            on_record = self.facts.vendors.by_id.get(self.vendor_id, {}).get("vat")
            detail = self.detail("weak_vendor", vat=doc["vendor_vat"], on_record=on_record or self.unknown)
            return "vendor_unknown", {"detail": detail, **self.printed_vendor()}, "vendor_unknown_weak"
        if config.possible_duplicate_blocks_a and self.alike:
            other_vendor = clean_reference(self.alike[0]["reference"]) == self.reference
            return ("possible_duplicate", {"detail": reasons.look_alikes(self.alike, config.language)},
                    "possible_duplicate_other_vendor" if other_vendor else None)
        if config.parked_blocks_a and self.parked_claims_the_order():
            return "parked_on_order", {"detail": self.detail("parked_on_order")}, None
        if config.bank_mismatch_blocks_a and self.bank_account_check in ("differs", "no_record"):
            on_record = self.facts.vendors.by_id.get(self.vendor_id, {}).get("bank_accounts", [])
            key = "bank_account" if self.bank_account_check == "differs" else "no_bank_account"
            return "bank_account_differs", {"detail": self.detail(key), "bank_accounts_on_record": list(on_record),
                                            "bank_account_printed": doc["vendor_iban"]}, None
        return None

    def vendor_is_weak(self):
        """Recognised only by name or PO, and the VAT number printed is not the one on record."""
        printed = self.doc["vendor_vat"]
        on_record = self.facts.vendors.by_id.get(self.vendor_id, {}).get("vat")
        return self.vendor_found_by in ("name", "po") and bool(clean_id(printed)) and not same_vat(printed, on_record)

    def parked_claims_the_order(self):
        """On a PO this document bills: what it takes plus the parked invoices is more than what is available.

        A parked invoice without any amount cannot be shown to fit. With count_parked_as_invoiced the parked amounts
        are already out of `available`.
        """
        if self.config.count_parked_as_invoiced:
            return False
        for number in {p.item.po_number for p in self.touched}:
            parked = [amount for _, amount in self.facts.parked_by_po.get(number, [])]
            takes = total(p.available if self.basis == "total" else p.need
                          for p in self.touched if p.item.po_number == number)
            available = total(p.available for p in self.positions.values() if p.item.po_number == number)
            if parked and (None in parked or takes + total(parked) > available + self.cent):
                return True
        return False

    def find_possible_duplicates(self):
        """Look-alikes with the same amount: in SAP the same vendor and date under another reference, or the same
        reference under another vendor; earlier in the run the same vendor and date, from another email.

        Shown on every sheet; they only keep a document off sheet A. A credit note is not compared with SAP invoices:
        the one it corrects has the same amount.
        """
        date, facts, kind = self.doc["invoice_date"], self.facts, self.doc["doc_type"]
        dated, numbered = [], []
        if not self.is_credit_note:
            dated = [row for row, gross, net in facts.sap_by_date.get((self.vendor_id, date), [])
                     if self.same_amount(gross, net) and clean_reference(row["reference"]) != self.reference]
            numbered = [row for row, gross, net in facts.sap_by_reference.get(self.reference, [])
                        if row["vendor_id"] != self.vendor_id and row["status"] in IN_SAP
                        and self.same_amount(gross, net) and not row["is_credit_note"]]
        email = self.doc["email_id"]
        cases = [c for c in self.run_so_far.by_date.get((self.vendor_id, date, kind), [])
                 if self.same_amount(c.gross, c.net) and c.reference != self.reference
                 and (email is None or c.doc["email_id"] != email)]
        self.alike = [*(self.look_alike(row) for row in self.in_order(dated + numbered, IN_SAP)),
                      *(self.look_alike(case=c) for c in cases)]
        if dated or cases:
            self.note("possible_duplicate")
        if numbered:
            self.note("possible_duplicate_other_vendor")

    def assert_ready(self):
        """What every sheet-A document satisfies (end of station 7). A failure is a fault in the core: stop."""
        proven = (self.vendor_id is not None and not self.not_found and self.charges <= self.cent
                  and all(passes(po) for po in self.found for _, _, passes in self.po_checks())
                  and self.last_check() is None)
        if self.by_quantity:
            proven = proven and all(
                p.invoice_quantity <= p.available_quantity and p.value_at_po_price <= p.room + self.cent
                and p.need <= to_cents(p.value_at_po_price) + self.cent for p in self.touched)
        elif self.basis == "total":
            proven = (proven and abs(self.net_core - self.available) <= self.cent
                      and self.still_to_receive <= self.cent)
        else:
            proven = proven and all(p.need <= p.available + self.cent and
                                    self.item_gap(p, lambda q: q.available) <= self.cent for p in self.touched)
        if not proven:
            raise InputError(f"document {self.doc['doc_id']}: about to land on sheet A without proof "
                             "(a fault in the core, SPEC section 5, station 7)")

    def ready(self):
        """Sheet A, or sheet 0 with the same facts when one of the six last checks holds."""
        listed = self.touched
        if self.basis == "total":
            listed = [p for p in self.touched if p.available > self.cent]
        items = [{"po_number": p.item.po_number, "po_item": p.item.number, "quantity": plain(p.invoice_quantity),
                  "value": money(p.need), "gr_documents": self.gr_documents(p.item)} for p in listed]
        evidence = {
            "match_basis": self.basis, "paired_by": self.paired_by,
            "po_number": ", ".join(dict.fromkeys(p.item.po_number for p in self.touched)),
            "items": items, "invoice_net": money(self.net), "received_not_invoiced": money(self.received_not_invoiced),
            "room_after": money(max(self.room - self.billed, ZERO)), "parked_on_po": self.parked_on_po(),
        }
        po, stopped = self.po_label(self.touched), self.last_check()
        if stopped:
            code, extra, variant = stopped
            return self.result("0", 7, code, {"po_currency": None, **extra, **evidence}, po, variant=variant)
        self.assert_ready()
        return self.result("A", 8, "ready", evidence, po)

    def take_from_po(self):
        """After landing on A: what this invoice bills counts as invoiced for the later documents of the run."""
        doc_id = self.doc["doc_id"]
        for p in self.touched:
            if self.basis == "total":
                p.item.take(doc_id, p.available, None)
            else:
                p.item.take(doc_id, p.need, p.invoice_quantity if self.by_quantity else None)
        for po_number in {p.item.po_number for p in self.touched}:
            self.facts.room_changed(po_number)

    @staticmethod
    def gr_documents(item):
        """Every receipt (+) and reversal (-) of the item, oldest first."""
        rows = sorted((row["posting_date"] or "", row["doc_number"],
                       "-" if value < 0 or (row["quantity"] or "").startswith("-") else "+")
                      for row, value in item.history if row["event"] in RECEIPTS and row["doc_number"])
        return list(dict.fromkeys(sign + number for _, number, sign in rows))


# ---------------------------------------------------------------- public function

def classify(tables, config=None):
    """One `results` row per `invoices` row, in the same order. Pure: same tables and config in, same rows out."""
    settings = make_config(config)
    tables = with_conflicting_fields(tables)
    check_tables(tables)
    facts = SapFacts(tables, settings)
    docs = tables["invoices"]

    def arrival(i):
        """Earlier received_at first, then doc_id; documents without a date come last."""
        at = docs[i]["received_at"]
        moment = to_datetime(at, f"invoices[{i}].received_at").timestamp() if at else float("inf")
        return moment, docs[i]["doc_id"]

    results, run_so_far = {}, RunSoFar()
    for i in sorted(range(len(docs)), key=arrival):
        case = Case(docs[i], f"invoices[{i}]", facts, settings, run_so_far)
        results[i] = case.run()
        run_so_far.add(case, results[i]["sheet"])
        if results[i]["sheet"] == "A":
            case.take_from_po()
    return [results[i] for i in range(len(docs))]
