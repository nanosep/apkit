"""Invent a backlog of mailbox documents plus the SAP facts behind them, with the right answer written down.

    python -m demo.synthetic.make_synthetic --out <folder> [--seed 7] [--scale 1.0]

Each document is built backwards: first the sheet it must land on, then SAP facts that leave SPEC.md only that
answer. Nothing under core/ is imported: this file and the classifier are two independent readings of the same spec.
README.md in this folder lists the volumes, the shapes and the traits.
"""
import argparse
import json
import sys
import unicodedata
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

from contracts.validate import validate_table
from demo.synthetic.world import (AS_OF, CATALOGUE, CENT, CURRENCY_FACTOR, SAFE_FORMS, World, clean_reference, money,
                                  txt)

# ---- volumes -----------------------------------------------------------------------------------------------------
# The totals of the six classes are the user's own count. How they split over shapes is invented.
CLASS_SHAPES = {
    "A": {"single_item": 15, "discount_on_totals": 3, "freight_with_position_price_and_text": 3,
          "equivalent_unit_code": 3, "price_and_text_disagree": 1,
          "text_differs_in_punctuation": 2, "items_printed": 12, "paired_by_price": 6, "paired_by_text": 6,
          "items_on_totals": 8, "same_price_on_two_items": 3, "same_text_on_two_items": 2, "service_entry": 12,
          "value_limit": 9, "no_receipt_needed": 7, "several_pos": 6, "partial_billing": 6, "reversal_in_history": 4,
          "parked_on_po": 3, "competing_for_one_receipt": 24, "one_item_over_invoiced": 3, "unit_differs": 3,
          "quantity_without_unit_price": 2, "freight_on_its_own_position": 3, "carrier_invoice": 6,
          "only_freight_lines": 2, "no_lines_read": 3, "negative_line": 3, "free_item": 3, "position_contradicted": 1,
          "lines_of_kind_other": 2},
    "B": {"single_item": 1, "carrier_with_fuel_surcharge": 1, "items_printed": 1, "paired_by_price": 1,
          "paired_by_text": 1, "items_on_totals": 1, "free_item_without_quantity": 1, "service_entry": 1,
          "no_receipt_needed": 1, "several_pos": 1, "freight_explains_gap": 1, "freight_does_not_explain": 1,
          "surcharge_explains_gap": 1, "freight_under_goods_position": 1, "reversal_in_history": 1, "parked_on_po": 1,
          "competing_for_one_receipt": 1, "dear_line_beside_a_cheap_line": 2, "cheap_goods_do_not_pay_freight": 2,
          "dear_price_without_quantity": 3, "dear_price_in_value_form": 3, "only_surcharge_lines": 3,
          "lines_of_kind_other": 1, "negative_line": 1, "quantity_without_unit_price": 1,
          "freight_prints_only_a_position": 2},
    "C": {"single_item": 1, "equivalent_unit_code": 1, "carrier_with_fuel_surcharge": 1, "price_and_text_disagree": 2,
          "text_differs_in_punctuation": 1, "items_printed": 3, "discount_brings_net_under_the_receipt": 3, "paired_by_price": 2, "paired_by_text": 2,
          "items_on_totals": 3, "same_price_on_two_items": 1, "same_text_on_two_items": 1, "service_entry": 3,
          "several_pos": 3, "value_limit": 2, "freight_line": 3, "reversal_in_history": 2, "parked_on_po": 1,
          "competing_for_one_receipt": 6, "unit_differs": 1, "carrier_invoice": 2, "no_lines_read": 1,
          "negative_line": 1, "position_contradicted": 1},
    "D": {"single_item": 337, "equivalent_unit_code": 4, "carrier_with_fuel_surcharge": 2,
          "price_and_text_disagree": 2, "text_differs_in_punctuation": 2, "items_printed": 80, "paired_by_price": 30,
          "paired_by_text": 24, "items_on_totals": 44, "same_price_on_two_items": 6, "same_text_on_two_items": 4,
          "service_entry": 84, "value_limit": 26, "several_pos": 20, "freight_line": 16, "parked_on_po": 16,
          "reversal_in_history": 10, "unit_differs": 4, "competing_for_one_receipt": 3,
          "quantity_without_unit_price": 3, "carrier_invoice": 8, "only_freight_lines": 2, "no_lines_read": 6,
          "negative_line": 5, "position_contradicted": 2, "lines_of_kind_other": 2,
          "freight_prints_only_a_position": 1},
    "E": {"po_not_found": 61, "po_other_vendor": 26, "po_deleted_or_blocked": 22, "po_other_company": 18,
          "printed_position_is_deleted": 6, "two_pos_each_invalid": 4, "legal_form_with_a_slash": 3,
          "one_po_not_found_among_several": 6, "bad_po_only_on_a_line": 3, "one_po_of_another_vendor": 3,
          "one_po_of_another_company": 3, "one_po_deleted_among_several": 3},
    "F": {"single_item": 158, "equivalent_unit_code": 1, "price_and_text_disagree": 1,
          "text_differs_in_punctuation": 1, "value_limit": 120, "limit_too_small": 14, "billed_beyond_order": 12,
          "earlier_billed_dearer": 8, "items_printed": 50, "paired_by_price": 14, "paired_by_text": 12,
          "items_on_totals": 32, "same_price_on_two_items": 4, "same_text_on_two_items": 2, "service_entry": 48,
          "no_receipt_needed": 18, "parked_on_po": 14, "several_pos": 14, "freight_line": 8, "reversal_in_history": 8,
          "competing_for_one_receipt": 8, "carrier_invoice": 6, "no_lines_read": 4, "negative_line": 4,
          "position_contradicted": 1},
}
# Everything below never reaches the match. All these volumes are invented.
OTHER_SHAPES = {
    "1": {"reminder": 62, "statement": 48, "payment_question": 40, "advertising": 28, "other": 24, "bank_change": 10,
          "suspicious": 8},
    "3": {"supplier_without_po": 89, "carrier_without_po": 54, "unknown_vendor_without_po": 8,
          "credit_note_without_po": 6, "same_invoice_later_with_po": 3},
    "2": {"sap_paid": 23, "sap_posted": 20, "sap_parked": 14, "sap_blocked": 4, "sap_two_documents": 2,
          "sap_reference_with_prefix": 6, "unknown_vendor_same_number_and_gross": 4, "repeated_in_batch": 8,
          "unknown_vendor_twice": 3, "copy_with_unreadable_vendor": 3, "first_copy_on_sheet_0": 3},
    "0": {"vendor_unknown": 24, "lines_not_matched": 12, "bank_account_differs": 5, "possible_duplicate": 9,
          "unsure_reading": 7, "no_currency": 4, "competing_for_one_receipt": 2, "unsure_type": 5, "unreadable": 5,
          "lines_do_not_add_up": 4, "negative_line_and_wrong_sum": 2, "return_line": 3, "files_disagree": 5, "credit_note": 4,
          "credit_note_of_batch_invoice": 3, "currency_differs": 4, "valid_pos_in_two_currencies": 2,
          "missing_number": 3, "missing_amounts": 3, "missing_net_and_tax": 2, "amount_not_positive": 3,
          "look_alike_vat": 5, "parked_on_order": 5, "bank_account_without_record": 3},
}
# Invoices that need the same receipt: ordered and received per item, who bills, then in order of arrival (sheet, item,
# quantity billed, how the line is printed). Only a document on A takes anything, in value and in pieces.
# price: quantity and PO price; dear: quantity and a higher price; amount: no quantity; pack: in packs of 25;
# position: with the PO position; item None: every item on one invoice; blind: the supplier's own words and no price, so nothing pairs it with an item.
COMPETING = [
    ([100], [60], "goods", [("A", 0, 50, "price"), ("C", 0, 50, "price")]),
    ([100], [50], "carrier", [("A", 0, 50, "price"), ("D", 0, 50, "price")]),
    ([50], [50], "carrier", [("A", 0, 50, "price"), ("F", 0, 20, "price")]),
    ([100], [60], "carrier", [("A", 0, 50, "price"), ("C", 0, 50, "price")]),
    ([100], [50], "goods", [("A", 0, 50, "price"), ("D", 0, 50, "price")]),
    ([50], [50], "goods", [("A", 0, 50, "price"), ("F", 0, 20, "price")]),
    ([100], [60], "goods", [("A", 0, 25, "price"), ("A", 0, 25, "price"), ("C", 0, 25, "price")]),
    ([120], [60], "goods", [("A", 0, 40, "price"), ("C", 0, 40, "price"), ("A", 0, 20, "price")]),
    ([50, 50], [50, 0], "goods", [("A", 0, 50, "price"), ("D", 1, 50, "price")]),
    ([60], [60], "goods", [("A", 0, 40, "price"), ("F", 0, 30, "amount")]),  # a gap only because of the first: F, not B
    ([60], [60], "goods", [("A", 0, 40, "amount"), ("F", 0, 30, "amount")]),
    ([60], [60], "goods", [("A", 0, 40, "price"), ("B", 0, 20, "dear")]),    # too dear in any case: B
    ([100], [100], "goods", [("A", 0, 50, "pack"), ("F", 0, 80, "price")]),
    ([50, 50], [50, 50], "goods", [("A", None, 50, "blind"), ("F", 0, 20, "position")]),
    ([50, 50], [50, 50], "goods", [("A", None, 50, "blind"), ("F", None, 50, "blind")]),
    ([100, 100], [100, 100], "goods", [("0", 0, 50, "blind"), ("A", 0, 100, "position")]),  # not matched: takes nothing
    ([50], [50], "goods", [("0", 0, 50, "price"), ("A", 0, 50, "price")]),  # unknown bank account: takes nothing
    ([100], [100], "limit", [("A", 0, 60, "amount"), ("F", 0, 60, "amount")]),  # a limit has no price: only value is taken
    ([100], [100], "limit", [("A", 0, 60, "amount"), ("A", 0, 40, "amount")]),
    ([200], [100], "limit", [("A", 0, 60, "amount"), ("C", 0, 60, "amount")]),
    ([90], [60], "goods", [("A", 0, 45, "price"), ("C", 0, 30, "price")]),
]
RUNGS = ["position", "price", "text"]  # how a line is paired with an item, strongest first; "none" when nothing works
LINE_SHAPES = {"items_printed": "position", "paired_by_price": "price", "paired_by_text": "text",
               "items_on_totals": "none", "same_price_on_two_items": "none", "same_text_on_two_items": "none",
               "one_item_over_invoiced": "none", "freight_on_its_own_position": "position",
               "freight_with_position_price_and_text": "position", "discount_on_totals": "none",
               "discount_brings_net_under_the_receipt": "none",
               "freight_under_goods_position": "position", "free_item": "position", "free_item_without_quantity": "position",
               "dear_price_in_value_form": "position", "lines_not_matched": "none", "position_contradicted": "none",
               "price_and_text_disagree": "none", "text_differs_in_punctuation": "text"}
BEFORE_A = ("no_currency", "unsure_reading", "look_alike_vat", "possible_duplicate", "parked_on_order",
            "bank_account_differs", "bank_account_without_record")
E_REASON = {"printed_position_is_deleted": "po_deleted_or_blocked", "two_pos_each_invalid": "po_other_vendor",
            "one_po_not_found_among_several": "po_not_found", "bad_po_only_on_a_line": "po_not_found",
            "one_po_of_another_vendor": "po_other_vendor", "one_po_of_another_company": "po_other_company",
            "one_po_deleted_among_several": "po_deleted_or_blocked",
            "legal_form_with_a_slash": "po_other_vendor"}
REASON = {"A": "ready", "B": "amount_gap", "C": "partly_received", "D": "nothing_received", "F": "po_used_up",
          "0": "bank_account_differs"}
VENDORS = {"goods": 186, "service": 82, "carrier": 27}
TWINS = 3
STRANGE_ACCOUNTS = {"B": 1, "C": 1, "D": 8, "E": 3, "F": 7, "2": 2, "3": 4}
FILLER_OPEN_POS, FILLER_INVOICES = 160, 320
INVOICE_FIELDS = ("doc_id email_id received_at sender subject file_name doc_type doc_type_confidence vendor_name "
                  "vendor_vat vendor_iban buyer_name buyer_vat invoice_number invoice_date currency net_amount tax_amount "
                  "gross_amount po_numbers freight freight_evidence lines unsure_fields read_source reader_notes "
                  "conflicting_fields").split()


def allocate(shapes, scale, already=0):
    """Scale a volume table; the total is rounded once and the shapes share it by largest remainder.

    `already`: documents of the competing groups, which span several sheets and are built apart.
    """
    total = max(1, int(sum(shapes.values()) * scale + 0.5)) - already
    shapes = {k: n for k, n in shapes.items() if k != "competing_for_one_receipt"}
    whole = sum(shapes.values())
    exact = {k: n * total / whole for k, n in shapes.items()}
    out = {k: int(v) for k, v in exact.items()}
    for k in sorted(shapes, key=lambda k: (out[k] - exact[k], k))[:total - sum(out.values())]:
        out[k] += 1
    return out


def invoice_line(text, amount, quantity=None, unit=None, price=None, po=None, item=None, kind="goods"):
    return {"text": text, "quantity": None if quantity is None else txt(Decimal(quantity)), "unit": unit,
            "unit_price": txt(price), "amount": txt(money(amount)), "po_number": po, "po_item": item, "kind": kind}


class Backlog(World):
    def __init__(self, seed, scale):
        super().__init__(seed)
        self.scale = scale
        self.docs = []           # {"inv": row, "ans": row, plus the facts it was built from}
        self.pool = defaultdict(list)
        self.prefixed = 0
        size = max(scale, 0.2)
        for group, count in VENDORS.items():
            for _ in range(max(3, round(count * size))):
                self.add_vendor(group)
        for vendor in [v for v in self.vendors if v["group"] == "goods" and v["row"]["vat"]][:TWINS]:
            self.add_twin(vendor)
        plain = [v for v in self.vendors if not v["twin"] and v["row"]["vat"]]
        for vendor in plain[3::60]:
            vendor["row"]["bank_accounts"] = []
        self.slashed = [self.add_vendor("goods", ["5000"], "DK", "A/S") for _ in range(2)]

    # ---- choices -------------------------------------------------------------------------------------------------
    def count(self, full):
        return max(1, round(full * self.scale))

    def pick_vendor(self, group, twin=False):
        rows = [v for v in self.vendors if v["group"] == group and v["twin"] == twin]
        return self.rng.choices(rows, [v["weight"] or 1 for v in rows])[0]

    def pick_company(self, vendor):
        codes = vendor["row"]["company_codes"]
        return self.rng.choices(codes, [self.company[c]["share"] for c in codes])[0]

    def target(self, currency):
        """An invoice size: median about 1,500, with a long tail."""
        value = min(max(self.rng.lognormvariate(7.3, 1.25), 40), 380_000)
        return money(Decimal(str(round(value, 2))) * CURRENCY_FACTOR[currency])

    def arrival(self, old):
        """Arrival in the last 90 days; the classes that wait for somebody else hold most of the old ones."""
        share = self.rng.betavariate(1.7, 1.5) if old else self.rng.betavariate(1.0, 3.6)
        day = AS_OF - timedelta(days=int(share * 86))
        while day.weekday() > 4:
            day -= timedelta(days=1)
        return datetime.combine(day, time(self.rng.randint(6, 18), self.rng.randint(0, 59), self.rng.randint(0, 59)))

    def split(self, amount, parts):
        """Split a quantity (int) or a value (Decimal) in positive parts that add up exactly."""
        if isinstance(amount, Decimal):
            return [Decimal(p) * CENT for p in self.split(int(amount / CENT), parts)]
        parts = min(parts, amount)
        cuts = sorted(self.rng.sample(range(1, amount), parts - 1)) if parts > 1 else []
        return [b - a for a, b in zip([0, *cuts], [*cuts, amount])]

    # ---- one billed item: how much is ordered, received, already invoiced and billed now -------------------------
    def new_items(self, group, target, size, *more):
        """Items of one PO: no two share a text or a price, so a line can only meet the item it was printed for."""
        items = []
        while len(items) < size:
            item = self.new_item(group, target / size, *more)
            if item["by_value"] or all(item["text"] != i["text"] and item["price"] != i["price"] for i in items):
                items.append(item)
        return items

    def new_item(self, group, target, category="standard", gr_required=True, by_value=False):
        text, unit, low, high = self.rng.choice(CATALOGUE[group])
        if by_value:
            text = "Framework order: " + text.lower() if category == "limit" else "Lump sum: " + text.lower()
            return {"text": text, "unit": "LE", "category": category, "gr_required": gr_required, "by_value": True,
                    "bill": max(target, Decimal("20.00")), "price": None}
        price = money(low * (high / low) ** self.rng.random())
        return {"text": text, "unit": unit, "category": category, "gr_required": gr_required, "by_value": False,
                "bill": max(4, int(target / price)), "price": price}

    @staticmethod
    def worth(item, amount):
        """Value of a quantity of the item; a by-value item is already counted in money."""
        return amount if item["by_value"] else amount * item["price"]

    def state(self, item, state, before=False):
        """Set prior (received and invoiced), open_ (received, not invoiced) and ordered. All in the item's own measure.

        ready: exactly this invoice is received.   part: some of it is.   none: nothing is.   used: all ordered is
        already invoiced.   No tolerance is involved anywhere, so each state answers stations 5 and 6 on its own.
        """
        bill, rng = item["bill"], self.rng
        scaled = lambda share: money(bill * Decimal(str(share))) if item["by_value"] else max(1, int(bill * share))
        item["prior"] = scaled(round(rng.uniform(0.3, 2), 2)) if before else bill * 0
        if state == "used":
            item["prior"] = scaled(rng.choice([1, 1, 1, 2, 3, 6]))
            if item["category"] == "limit":  # a framework order: a round limit, many times one invoice
                item["prior"] = money(max(1, int(bill * rng.randint(4, 25) / 500)) * 500)
            item["open_"], item["ordered"] = bill * 0, item["prior"]
            return
        if state == "part":
            item["open_"] = min(scaled(round(rng.uniform(0.2, 0.8), 2)), bill - (CENT if item["by_value"] else 1))
        else:
            item["open_"] = bill if state == "ready" else bill * 0
        item["ordered"] = item["prior"] + bill

    def order(self, vendor, company, items, received, currency=None, party=None, flag=None, sibling=False,
              like=None, mixed=False):
        """Create the PO of these items. flag: 'deleted' or 'blocked' on every item. sibling: one dead item more."""
        created = self.day(received - timedelta(days=260), received - timedelta(days=45))
        specs = []
        for item in items:
            spec = {"text": item["text"], "unit": item["unit"], "category": item["category"],
                    "gr_required": item["gr_required"], "value": money(self.worth(item, item["ordered"])),
                    "quantity": 1 if item["by_value"] else item["ordered"]}
            spec["price"] = spec["value"] if item["by_value"] else item["price"]
            if flag:
                spec[flag] = True
            specs.append(spec)
        if sibling:
            specs.append({**specs[0], self.rng.choice(["deleted", "blocked"]): True})
        po = self.make_po(vendor, company, specs, created, received - timedelta(days=self.rng.randint(5, 40)), currency,
                          party, like, mixed)
        for item, stored in zip(items, po["items"]):
            item["po"], item["stored"] = po, stored
        return po

    def book(self, po, items, received, short_cent=False):
        """Write the receipts and posted invoices that the state of each item asks for."""
        start, end = po["created"] + timedelta(days=3), received - timedelta(days=4)
        middle = start + (end - start) / 2
        for item in items:
            total = item["prior"] + item["open_"]
            if item["gr_required"] and total > 0:
                for part in self.split(total, self.rng.choice([1, 1, 1, 2, 3])):
                    self.receive(po, item["stored"], None if item["by_value"] else part, self.worth(item, part),
                                 self.day(start, middle if item["prior"] else end))
        used = [i for i in items if i["prior"] > 0]
        if used:
            runs = self.rng.choice([1, 1, 2, 3, 5] if used[0]["by_value"] else [1, 1, 1, 2, 3])
            pieces = [self.split(i["prior"], runs) for i in used]
            for run in range(max(map(len, pieces))):
                parts = [(i["stored"], None if i["by_value"] else p[run],
                          money(self.worth(i, p[run]) * i.get("dearer_before", 1)))
                         for i, p in zip(used, pieces) if run < len(p)]
                if short_cent and run == 0:
                    parts[0] = (*parts[0][:2], parts[0][2] - CENT)
                self.post_invoice(po, parts, self.day(middle, end))

    # ---- what is printed -----------------------------------------------------------------------------------------
    def rung(self, raised=False, by_value=False, pieces=False):
        """How the line of a one-item order meets its item. A line without the PO price cannot be paired by price."""
        if raised or by_value:
            return self.rng.choices(["position", "text", "none"], [2, 5, 3])[0]
        return self.rng.choices(["position", "price", "text", "none"], [15, 50] + ([0, 0] if pieces else [20, 15]))[0]

    @staticmethod
    def basis(items, active):
        """(match basis, paired_by) that SPEC step 3 gives to usable lines printed on these rungs."""
        rungs = [i["rung"] for i in items]
        if "none" in rungs:
            return ("single_item" if active == 1 else "total"), None
        return "item", max(rungs, key=RUNGS.index)

    def bill_lines(self, items, po_on_line, quantities=True):
        """One line per item, printed so that exactly the item's rung connects it to the PO."""
        lines, rng = [], self.rng
        for item in items:
            rung, dearer = item["rung"], item["asked"] != item["price"]
            kind = item.get("kind") or ("service" if item["category"] != "standard" else "goods")
            own_words = rung == "none" or rung in ("price", "position") and self.chance(0.4)
            text = f"{rng.choice(['Art.', 'Ref.', 'Your order, code'])} {self.digits(6)}" if own_words else item["text"]
            if item.get("punctuated"):
                text = item["text"].replace(",", " -") + "."
            if item.get("same_text"):
                text = item["text"]
            text = text.upper() if self.chance(0.1) else text
            price = item["asked"] if rung in ("position", "price") or dearer or item.get("same_price") else None
            price = None if item.get("hide_price") else item.get("other_price", price)
            where = {"po": item["po"]["number"] if po_on_line else None,
                     "item": item["stored"]["no"] if rung == "position" else None, "kind": kind}
            if item.get("wrong"):  # price and text name this item, and the printed position is another one's
                text, price, where["item"] = item["text"], item["asked"], item["wrong"]["stored"]["no"]
            # Amount and quantity give a unit price. If that is the PO's, the line pairs by price: so a line that must
            # not (rungs text and none) prints its amount only.
            silent = rung in ("text", "none") and not (dearer or item.get("same_price") or item.get("wrong"))
            if item["by_value"] or not quantities or item.get("no_quantity") or silent:
                amount = self.worth(item, item["bill"]) if item["by_value"] else item["bill"] * item["asked"]
                lines.append(invoice_line(text, amount + item.get("more", 0), price=item.get("other_price"), **where))
                continue
            for piece in self.split(item["bill"], 2) if item.get("two_lines") else [item["bill"]]:
                lines.append(invoice_line(text, piece * item["asked"], piece, item.get("printed_unit", item["unit"]), price, **where))
        return lines

    def national(self, iban, traits):
        """Sometimes only the national account number is printed, without the country and check digits."""
        if self.chance(0.93):
            return iban
        traits.append("national_account_number")
        return iban.replace(" ", "")[-12:]

    def print_vendor(self, vendor, modes):
        """How the supplier shows on the paper, and which step of SPEC section 4 must find it."""
        row, rng, country = vendor["row"], self.rng, vendor["country"]
        weight = {"vat": 84, "bank_account": 7, "name": 6, "po": 2, "unknown": 1.5}
        usable = [m for m in modes if m != "vat" or row["vat"]]
        mode = "bank_account" if vendor["twin"] else rng.choices(usable, [weight[m] for m in usable])[0]
        if not row["bank_accounts"]:
            usable = [m for m in usable if m != "bank_account"]
            mode = rng.choices(usable, [weight[m] for m in usable])[0]
        iban = rng.choice(row["bank_accounts"] or [self.bank_account(country)])
        on_record = bool(row["bank_accounts"])
        iban = " ".join(iban[i:i + 4] for i in range(0, len(iban), 4)) if self.chance(0.6) else iban
        name, traits = row["name"], []
        if mode == "vat":
            vat = row["vat"]
            vat = f"{vat[:2]} {vat[2:5]}.{vat[5:]}" if self.chance(0.2) else vat
            return mode, name.upper() if self.chance(0.1) else name, vat, self.national(iban, traits) if self.chance(0.75) else None, traits
        if mode == "bank_account":
            if vendor["twin"]:
                return mode, name, row["vat"], iban, ["vat_on_two_vendor_records"]
            return mode, f"{self.word()} Services", None if self.chance(0.6) else self.vat(country), iban, traits
        if mode == "name":
            options = [name, name.upper()] + row["other_names"]
            if vendor["form"] in SAFE_FORMS:
                plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
                options += [plain, name[:-len(vendor["form"])].strip()]
            elif vendor["form"] != "Sp. z o.o.":  # single letters joined by dots or slashes are glued: A/S = AS
                options.append(name[:-len(vendor["form"])] + vendor["form"].replace(".", "").replace("/", ""))
            letters = vendor["form"].replace(".", "").replace("/", "")
            if len(letters) == 2 and letters.isupper():  # written apart: B. V. or S A
                options.append(name[:-len(vendor["form"])] + rng.choice(["{}. {}.", "{} {}"]).format(*letters))
            strange = None if on_record and self.chance(0.5) else self.bank_account(country)
            return mode, rng.choice(options), None, strange, traits
        if mode == "po":
            return mode, f"{vendor['first']} Group Billing", None, None if on_record else iban, traits
        return None, f"{self.word()} Trading", None if self.chance(0.4) else self.vat(country), None, traits

    def add(self, sheet, reason, shape, why, vendor=None, company=None, currency=None, received=None, lines=(), pos=(),
            modes=("vat", "bank_account", "name"), traits=(), basis=None, gap=None, printed_pos=None, doc_type="invoice",
            reference=None, invoice_age=None, buyer=None, plain_buyer=False, paired_by=None, who=None, net=None):
        """Write one mailbox document and its answer."""
        rng, traits = self.rng, list(traits)
        found_by = vendor_id = None
        name = vat = iban = None
        if vendor:
            found_by, name, vat, iban, more = self.print_vendor(vendor, modes)
            if sheet == "A" and (found_by == "name" or not vendor["row"]["bank_accounts"]):
                iban = None  # an account the record does not confirm would keep it off sheet A
            traits += more + (["vendor_unknown"] if not found_by else [])
            vendor_id = vendor["row"]["vendor_id"] if found_by else None
        net = sum((Decimal(l["amount"]) for l in lines), Decimal(0)) if net is None else net
        tax = money(net * self.tax_rate(vendor["country"], company)) if vendor else Decimal(0)
        dated = (received - timedelta(days=invoice_age if invoice_age is not None else rng.randint(0, 6))).date()
        reference = reference or (self.reference(vendor, dated) if vendor else None)
        buyer = self.company[buyer or company] if company else None
        buyer_name, buyer_vat = (buyer["name"], buyer["vat"]) if buyer else (None, None)
        if buyer and not plain_buyer and self.chance(0.08):
            buyer_vat = None
            buyer_name = "Halvorn Group Shared Services" if self.chance(0.3) else buyer_name
        kinds = {l["kind"] for l in lines}
        freight = ("carrier_invoice" if vendor and vendor["group"] == "carrier" and lines
                   else "freight_lines" if "freight" in kinds else "none")
        domain = (vendor["first"] if vendor else self.word()).lower() + ".example"
        file_name = f"{(reference or 'scan').replace('/', '-').replace(' ', '_')}.pdf"
        inv = {
            "doc_id": None, "email_id": f"<{self.digits(12)}@{domain}>", "received_at": received.isoformat() + "Z",
            "sender": f"{rng.choice(['billing', 'invoices', 'accounts', 'office'])}@{domain}",
            "subject": f"{rng.choice(['Invoice', 'Factura', 'Rechnung', 'Factuur', 'Faktura'])} {reference or ''}".strip(),
            "file_name": file_name, "doc_type": doc_type,
            "doc_type_confidence": rng.choice([0.9, 0.93, 0.95, 0.97, 0.98, 0.99, 0.99, 1.0]),
            "vendor_name": name, "vendor_vat": vat, "vendor_iban": iban, "buyer_name": buyer_name,
            "buyer_vat": buyer_vat, "invoice_number": reference, "invoice_date": dated.isoformat(),
            "currency": currency, "net_amount": txt(net), "tax_amount": txt(tax), "gross_amount": txt(net + tax),
            "po_numbers": list(printed_pos if printed_pos is not None else [p["number"] for p in pos]),
            "freight": freight,
            "freight_evidence": next((l["text"] for l in lines if l["kind"] == "freight" or freight[:7] == "carrier"), None)
            if freight != "none" else None,
            "lines": list(lines), "unsure_fields": [["buyer_name"], ["vendor_iban"]][bool(iban) and sheet not in "A0"] if self.chance(0.03) else [],
            "read_source": rng.choices(["pdf_text", "xml", "image"], [70, 18, 12])[0], "reader_notes": None,
            "conflicting_fields": []}
        ans = {"doc_id": None, "sheet": sheet, "reason_code": reason, "shape": shape, "why": why, "match_basis": basis,
               "paired_by": paired_by, "gap_explained_by": gap, "who_name": who,
               "vendor_id": vendor_id, "vendor_found_by": found_by, "traits": traits}
        doc = {"inv": inv, "ans": ans, "vendor": vendor, "company": company, "currency": currency, "pos": list(pos),
               "received": received, "net": net, "known": found_by is not None}
        self.docs.append(doc)
        return doc

    # ---- documents that reach the match --------------------------------------------------------------------------
    @staticmethod
    def who(cls, items, basis, pos):
        """Name the workbook must show (SPEC section 6). `items` are the touched items in order."""
        if cls in "CD":
            lacking = (lambda i: i["ordered"] - i["prior"] > i["open_"]) if basis == "total" else (
                lambda i: i["bill"] > i["open_"])
            item = next(i for i in items if lacking(i))
            return item["stored"]["who"] or item["po"]["plant"]
        if cls == "F":
            return pos[0]["who"] or pos[0]["group"]
        return pos[0]["group"] if cls == "B" else None

    def match_doc(self, cls, shape, index, quiet=False, flag=None, invoice_age=None, on_record=None, **override):
        """Build PO, history and invoice for one class and shape. quiet: no optional traits (used by other sheets)."""
        rng, chance = self.rng, self.chance
        received = override.pop("received", None) or self.arrival(old=cls in "DF")
        day = (received - timedelta(days=invoice_age or 0)).date()
        boundary = not quiet and shape == "single_item" and cls in "AF" and index < 2
        limit = shape in ("value_limit", "limit_too_small", "limit_and_freight_line")
        unusable = shape == "no_lines_read"
        group = {"value_limit": rng.choice(["carrier", "carrier", "service"]), "no_receipt_needed": "service",
                 "limit_too_small": rng.choice(["carrier", "service"]), "carrier_invoice": "carrier", "carrier_with_fuel_surcharge": "carrier",
                 "only_surcharge_lines": "carrier",
                 # a carrier's freight line would be what it bills, not a charge on top
                 "limit_and_freight_line": "service",
                 "service_entry": rng.choice(["service", "service", "service", "carrier"])}.get(shape, "goods")

        # Several invoices wait on the same dead PO: common for used-up framework orders.
        shared = {"value_limit": 0.8 if cls == "F" else 0.4, "single_item": 0.25 if cls == "F" else 0.12,
                  "service_entry": 0.3}.get(shape, 0)
        if cls in "DF" and not quiet and not boundary and self.pool[cls, shape] and chance(shared):
            return self.shared_po_doc(cls, shape)

        vendor = self.pick_vendor(group, twin=group == "goods" and not quiet and chance(0.02))
        while on_record is not None and not (vendor["row"]["vat"] and bool(vendor["row"]["bank_accounts"]) == on_record):
            vendor = self.pick_vendor(group)
        company, traits = self.pick_company(vendor), []
        currency = "EUR" if chance(0.08) else self.company[company]["currency"]
        party = None
        if not quiet and not vendor["twin"] and chance(0.02):
            party, traits = self.pick_vendor(group), ["billed_by_invoicing_party"]
            party = None if party is vendor else party
            traits = traits if party else []

        # 1. The order and the paper: how many items, and what connects a line to its item.
        size, target = 1, self.target(currency)
        by_value, many_pos, rung = False, shape == "several_pos", LINE_SHAPES.get(shape)
        if shape in ("freight_line", "freight_explains_gap", "freight_does_not_explain", "partial_billing"):
            rung = (None, "price" if shape == "partial_billing" else "none", "position")[index % 3]
        if many_pos:  # a PO number on every line, and then a position, nothing, or the PO price
            rung = ("position", "none", "position", "none" if cls == "B" else "price")[index % 4]
        if unusable or shape == "negative_line":
            rung = (None, "position")[index % 2]
        if shape == "dear_line_beside_a_cheap_line":
            rung = ("position", "text")[index % 2]
        if rung:
            size = 1 if shape.startswith(("free_item", "discount_brings")) else (
                2 if shape in ("dear_line_beside_a_cheap_line", "position_contradicted") else 3 if shape == "price_and_text_disagree" and index % 2
                else rng.choice([2, 2, 3] if many_pos else [2, 2, 3, 4]))
        if limit or shape in ("service_entry", "no_receipt_needed"):
            by_value = limit or index % 3 == 1
        category = "limit" if limit else ("service" if shape in ("service_entry", "no_receipt_needed", "carrier_invoice",
                                                                    "carrier_with_fuel_surcharge")
                                          else "standard")
        # Without a receipt obligation nobody waits for a receipt, so C and D always have the obligation.
        gr_required = not (shape == "no_receipt_needed" or shape == "billed_beyond_order" and index % 3 == 2
                           or limit and cls in "ABF" and index % 2 == 1)
        items = self.new_items("carrier" if shape == "only_freight_lines" else group, target, size, category, gr_required,
                               by_value)
        if shape == "same_price_on_two_items":
            for item in items:
                item.update(price=items[0]["price"], unit=items[0]["unit"], same_price=True,
                            bill=max(4, int(target / size / items[0]["price"])))
        if shape == "same_text_on_two_items":
            for item in items:
                item.update(text=items[0]["text"], unit=items[0]["unit"], same_text=True)
        if shape in ("freight_on_its_own_position", "freight_with_position_price_and_text", "dear_price_in_value_form"):
            own = {"own_rung": ("price", "text")[index % 2 if shape == "freight_on_its_own_position" else 0]}
            if shape == "freight_with_position_price_and_text":
                own = {"own_rung": "position", "same_text": True}
            items.append({**items[0], "text": "Freight, agreed in the order", "unit": "LE", "kind": "freight", "bill": 1,
                          "price": max(money(target * Decimal("0.03")), Decimal("12.00")), **own})
            size += 1
        if shape == "price_and_text_disagree":  # every line names one item and prints the price of another
            for n, item in enumerate(items):
                item.update(unit=items[0]["unit"], other_price=items[n - 1]["price"], no_quantity=True, same_text=True)
            if index % 2:  # the text fits two items, and neither has the printed price
                items[1]["text"], items[1]["other_price"] = items[0]["text"], items[2]["price"]
        if shape == "position_contradicted":
            items[0]["wrong"], items[1]["wrong"] = items[1], items[0]
        if shape == "lines_of_kind_other":
            items[0]["kind"] = "other"
        if shape == "text_differs_in_punctuation":
            for item in items:
                item["punctuated"] = True
        if shape.startswith("free_item"):  # samples that come free with the order
            items.append({**items[0], "text": "Free samples", "unit": "PC", "bill": rng.randint(2, 20),
                          "price": Decimal("0.00")})
            size += 1
        if shape == "unit_differs":  # billed by the pack of 25, ordered by the piece or kilo
            items[0]["bill"] = max(1, items[0]["bill"] // 25) * 25
        if shape == "equivalent_unit_code":  # EA on the order, a code of the e-invoice standard on the paper: both "piece"
            items[0].update(unit="EA", printed_unit=("H87", "C62")[index % 2])
        if shape in ("carrier_invoice", "carrier_with_fuel_surcharge", "only_freight_lines") or group == "carrier" and chance(0.6):
            for item in items:
                item["kind"] = "freight"

        # 2. State of every item: this is what decides stations 5 and 6.
        states = {"A": ["ready"], "B": ["ready"], "C": ["part"], "D": ["none"], "F": ["used"]}[cls] * size
        if cls == "C" and size > 1:  # some of it is here, some is not
            states = ["ready"] + [rng.choice(["none", "part"]) for _ in range(size - 1)]
            rng.shuffle(states)
        if cls == "F" and rung not in (None, "none") and not unusable and chance(0.5):
            # one item without room is enough when the paper says which items it bills
            states = ["used"] + [rng.choice(["ready", "none", "used"]) for _ in range(size - 1)]
            rng.shuffle(states)
        before = shape != "reversal_in_history" and not boundary and chance(0.2)
        for item, state in zip(items, states):
            self.state(item, state, before)
            item["asked"] = item["price"]
        if before and cls != "F":
            traits.append("earlier_invoices_on_po")
        if cls == "A" and shape == "value_limit" or cls in "CD" and (shape == "value_limit" or chance(0.2)):
            for item in items:  # more ordered than billed: the room is larger, what is received does not change
                item["ordered"] += item["bill"] * rng.randint(1, 4)
        if cls == "A" and shape == "partial_billing":
            for item in items:
                extra = item["bill"] * rng.randint(1, 4)
                item["open_"] += extra
                item["ordered"] += extra
        if shape == "billed_beyond_order":
            # Station 5, quantity form: the PO has room, but fewer pieces open than this invoice bills. Received beyond
            # the order (index 0, 3...), received exactly as ordered (1, 4...) or no receipt required (2, 5...).
            item, over = items[0], max(1, items[0]["bill"] // rng.randint(4, 12))
            self.state(item, "ready", before=index % 2 == 1)
            item["ordered"] -= over
            item["open_"] -= over if index % 3 == 1 else 0
        if shape == "earlier_billed_dearer":  # the pieces fit, but earlier invoices used more money than pieces
            self.state(items[0], "ready", before=True)
            items[0]["dearer_before"] = Decimal(rng.choice(["1.2", "1.5", "1.8"]))
        if shape == "limit_too_small":  # room is left, but less than this invoice; received or not makes no difference
            item = items[0]
            left = money(item["bill"] * Decimal(str(round(rng.uniform(0.1, 0.8), 2))))
            total = item["prior"]
            item["open_"] = left if index % 4 < 2 else item["bill"] * 0
            item["prior"] = total - left if total > left else item["bill"] * 0
            item["ordered"] = item["prior"] + left
        if shape == "quantity_without_unit_price":
            items[0]["hide_price"] = True
        if shape == "discount_brings_net_under_the_receipt":  # almost all is received, but not all that is billed
            items[0]["open_"] = items[0]["bill"] - max(1, items[0]["bill"] // 30)
        if cls == "A" and shape == "parked_on_po":  # the order carries this invoice and the parked one
            items[0]["ordered"] += items[0]["bill"]
            items[0]["open_"] += items[0]["bill"]
        if cls == "B" and shape in ("quantity_without_unit_price", "equivalent_unit_code"):
            items[0]["ordered"] += items[0]["bill"]  # trap: compared on values this would be C
        if shape in ("dear_price_without_quantity", "dear_price_in_value_form") or (
                shape == "lines_not_matched" and index % 3 != 1):
            items[0]["ordered"] += items[0]["bill"]  # more is received than billed, so the values alone show no gap
            items[0]["open_"] += items[0]["bill"]
        beside = []
        if shape == "one_item_over_invoiced":  # an item nobody bills now, invoiced far beyond its order
            beside = [self.new_item(group, target)]
            self.state(beside[0], "used")
        if shape == "freight_prints_only_a_position":  # the order has a transport item, but only its position is printed
            beside = [{**self.new_item("goods", target), "text": "Freight, agreed in the order", "unit": "LE", "bill": 1,
                       "price": max(money(target * Decimal("0.05")), Decimal("20.00"))}]
            self.state(beside[0], "ready" if cls == "B" else "none")
        if shape == "text_differs_in_punctuation" and cls == "A" or shape == "lines_not_matched" and index % 3 == 1:
            # trap: without the pairing this open item, not received, would make it C
            while not beside or any(beside[0][k] == i[k] for i in items for k in ("text", "price")):
                beside = [self.new_item(group, target)]
            self.state(beside[0], "none")
        if shape == "free_item_without_quantity" and index % 2 == 0:  # only the free item is billed
            beside, items, size = items[:1], items[1:], 1

        # 3. Freight and surcharge lines on top of the goods, and the gap for class B.
        extras, gap = [], None
        base = sum(self.worth(i, i["bill"]) for i in items)
        charge = lambda low, high: max(money(base * Decimal(str(round(rng.uniform(low, high), 4)))), Decimal("12.00"))
        if shape in ("freight_line", "freight_explains_gap", "freight_does_not_explain", "freight_under_goods_position",
                     "freight_prints_only_a_position", "limit_and_freight_line", "freight_and_surcharge_explain") or (
                         shape == "lines_not_matched" and index % 3 == 2) or (
                         cls == "B" and shape in ("paired_by_price", "lines_of_kind_other")):
            extras.append(invoice_line(rng.choice(["Freight", "Portes", "Frachtkosten", "Transport costs"]),
                                       charge(0.01, 0.06), kind="freight"))
        if shape == "only_surcharge_lines":
            extras = [invoice_line("Fuel surcharge", charge(0.02, 0.05), kind="surcharge"),
                      invoice_line("Toll", charge(0.01, 0.03), kind="surcharge")]
        elif "surcharge" in shape:
            extras.append(invoice_line("Fuel surcharge" if "fuel" in shape else rng.choice(["Pallet surcharge", "Energy surcharge"]), charge(0.01, 0.03),
                                       kind="surcharge"))
        if cls == "B":
            gap = {"surcharge_explains_gap": "surcharge_lines", "carrier_with_fuel_surcharge": "surcharge_lines",
                   "only_surcharge_lines": "surcharge_lines", "freight_does_not_explain": "unexplained",
                   "freight_and_surcharge_explain": "freight_and_surcharge_lines"}.get(
                       shape, "freight_lines" if extras or shape == "cheap_goods_do_not_pay_freight" else "unexplained")
            if shape == "cheap_goods_do_not_pay_freight":  # together goods and freight cost no more than the order
                item = items[0]
                item["asked"] = max(money(item["price"] * Decimal("0.85")), CENT)
                saved = (item["price"] - item["asked"]) * item["bill"]
                extras.append(invoice_line("Freight", max(money(saved / 2), 5 * CENT), kind="freight"))
            elif shape == "dear_line_beside_a_cheap_line":  # the net is not above the order: netting would hide the gap
                dear, cheap = items
                cheap["asked"] = max(money(cheap["price"] * Decimal("0.7")), CENT)
                saved = (cheap["price"] - cheap["asked"]) * cheap["bill"]
                step = max(CENT, min(money(dear["price"] * Decimal("0.1")), money(saved / dear["bill"]) - CENT))
                dear["asked"] = dear["price"] + step
                while dear["asked"] == cheap["price"] or cheap["asked"] == dear["price"]:
                    dear["asked"], cheap["asked"] = dear["asked"] + CENT, cheap["asked"] - CENT
            elif gap == "unexplained":  # one item is billed dearer than ordered; everything ordered is received
                item = items[-1] if shape.startswith("free_item") else items[0] if shape.startswith("dear_price") else (
                    rng.choice(items))
                share = Decimal(str(round(rng.uniform(0.02, 0.14), 4)))
                if shape == "dear_price_without_quantity":
                    item["no_quantity"] = True
                if shape.startswith("free_item"):
                    item["no_quantity"] = shape != "free_item"
                    item["asked"] = Decimal("1.50")
                elif by_value:
                    item["more"] = max(money(item["bill"] * share), Decimal("1.00"))
                else:
                    item["asked"] = item["price"] + max(money(item["price"] * share), CENT)
                    while item["asked"] in [i["price"] for i in items]:  # it must not look like another item
                        item["asked"] += CENT

        # 4. SAP facts.
        sibling = not quiet and shape == "single_item" and not boundary and chance(0.04)
        if sibling:
            traits.append("deleted_or_blocked_item_beside")
        pos = []
        for members in [[i] for i in items] if many_pos else [items + beside]:
            po = self.order(vendor, company, members, day, currency, party, flag, sibling, like=pos[-1] if pos else None,
                            mixed=cls in "CD" and size > 1 and chance(0.5))
            pos.append(po)
            if shape == "reversal_in_history":
                self.book_with_reversal(cls, po, members[0], day)
            else:
                self.book(po, members, day, short_cent=boundary and cls == "F")
        biller = party or vendor
        if shape == "one_item_over_invoiced":
            more = int(base / beside[0]["price"]) + 1
            self.post_invoice(pos[0], [(beside[0]["stored"], more, more * beside[0]["price"])], day - timedelta(days=3))
        if shape == "parked_on_po":
            room = base if cls == "A" else sum(self.worth(i, i["ordered"] - i["prior"]) for i in items) or base
            when = self.day(day - timedelta(days=30), day - timedelta(days=2))
            self.register(biller, self.reference(biller, when), room, company, currency, "parked", when, pos[0]["number"])

        # 5. The paper.
        for item in items:
            item["rung"] = rung or self.rung(item["asked"] != item["price"], by_value or shape == "unit_differs",
                                             shape in ("billed_beyond_order", "earlier_billed_dearer", "lines_of_kind_other",
                                                       "freight_prints_only_a_position"))
            if shape == "quantity_without_unit_price" and item["asked"] == item["price"]:
                item["rung"] = "price"  # the price is not printed, but amount and quantity give it
            item["rung"] = item.get("own_rung", item["rung"])
            if item.get("no_quantity") and shape == "dear_price_without_quantity":
                item["other_price"] = item["asked"]
            if shape == "unit_differs" and item["rung"] == "position":
                item["rung"] = "text"
        if shape == "equivalent_unit_code" and cls != "B":
            items[0]["rung"] = "price"
        if shape == "single_item" and boundary:
            items[0]["rung"] = "price"
        silent = items[0]["rung"] in ("text", "none") and items[0]["asked"] == items[0]["price"]
        if size == 1 and not by_value and not silent and shape != "unit_differs" and chance(0.5 if shape == "carrier_invoice" else 0.1):
            items[0]["two_lines"] = True
            traits.append("two_lines_same_price")
        quantities = not (shape == "items_printed" and cls != "A" and index % 5 == 4)
        if not quantities:
            traits.append("positions_without_quantities")
        lines = self.bill_lines(items, many_pos, quantities)
        basis, paired_by = self.basis(items, size + len(beside))
        if shape == "unit_differs":
            self.in_packs(lines[0], items[0])
        if shape == "freight_under_goods_position":
            extras[0].update(po_item=items[0]["stored"]["no"], quantity="1", unit="LE")
        if shape == "freight_prints_only_a_position":
            extras[0]["po_item"] = beside[0]["stored"]["no"]
        if shape == "only_surcharge_lines":  # nothing but charges: no item is billed
            lines, basis, paired_by = [], "single_item", None
        if boundary and cls == "A":
            lines[0]["amount"] = txt(Decimal(lines[0]["amount"]) + CENT)
        if boundary:
            traits.append("one_cent_boundary")
        lines += extras
        net = sum(Decimal(l["amount"]) for l in lines)
        if shape == "negative_line":  # the discount brings the net to the order's value or below, and must not hide a gap
            off = max(money(net * Decimal("0.03")), net - base + CENT, Decimal("0.05"))
            lines.append(invoice_line("Discount", -off, kind="other"))
            net -= off
        if shape.startswith("discount"):
            off = max(money(net * Decimal("0.03")), Decimal("0.05"))
            if shape == "discount_brings_net_under_the_receipt":
                off = (items[0]["bill"] - items[0]["open_"]) * items[0]["price"] + CENT
            lines.append(invoice_line("Discount", -off, kind="other"))
            net -= off
        if unusable:  # the net is what counts; whatever the lines print is not used
            basis, paired_by = "single_item" if size == 1 else "total", None
            if index % 3 == 0:
                for line in lines:
                    line["amount"] = None
                traits.append("lines_without_amounts")
            else:
                lines = []
        modes = ["vat", "bank_account", "name"]
        if not quiet and not party and not vendor["twin"]:
            modes += [] if many_pos else ["po"]
        keys = dict(vendor=biller, company=company, currency=currency, received=received, lines=lines, pos=pos, net=net,
                    modes=modes, traits=traits, basis=basis, paired_by=paired_by, gap=gap, invoice_age=invoice_age,
                    who=self.who(cls, items, basis, pos))
        keys.update(override)
        doc = self.add(cls, REASON[cls], shape, WHY[cls].get(shape, WHY[cls]["*"]), **keys)
        doc["items"], doc["basis"] = items, (basis, paired_by)
        if not quiet:
            self.print_oddities(doc)
            if cls in "DF" and shared and not sibling and not party and not vendor["twin"]:
                self.pool[cls, shape].append(doc)
        return doc

    def book_with_reversal(self, cls, po, item, day):
        """History with a cancelled document. Reversals are negative rows, so only the sums count."""
        store, bill, price = item["stored"], item["bill"], item["price"]
        first, second, third = day - timedelta(days=30), day - timedelta(days=22), day - timedelta(days=12)
        receive = lambda q, when: self.receive(po, store, q, q * price, when)
        if cls in "AB":    # billed once and cancelled: the room is whole again
            receive(bill, first)
            self.post_invoice(po, [(store, bill, money(bill * price))], second, reversed_on=third)
        elif cls == "C":   # all received, part of it sent back
            receive(bill, first)
            receive(item["open_"] - bill, second)
        elif cls == "D":   # received and sent back
            receive(bill, first)
            receive(-bill, second)
        else:              # billed, cancelled, billed again
            ordered = item["ordered"]
            receive(ordered, first)
            self.post_invoice(po, [(store, ordered, money(ordered * price))], second, reversed_on=third)
            self.post_invoice(po, [(store, ordered, money(ordered * price))], third)

    def shared_po_doc(self, cls, shape):
        """One more invoice against a PO that already blocks another one."""
        first = self.rng.choice(self.pool[cls, shape])
        item = dict(first["items"][0])
        item.pop("two_lines", None)
        item["rung"] = self.rung(by_value=item["by_value"])
        room = item["ordered"] - item["prior"] if cls == "D" else item["ordered"]
        low, high = (0.02, 0.15) if item["category"] == "limit" else (0.2, 0.9)
        share = Decimal(str(round(self.rng.uniform(low, high), 2)))
        item["bill"] = max(money(room * share), CENT) if item["by_value"] else max(1, int(room * share))
        late = (AS_OF - first["received"].date()).days
        received = first["received"] + timedelta(days=self.rng.randint(0, late), minutes=self.rng.randint(1, 300))
        basis, paired_by = self.basis([item], 1)
        doc = self.add(cls, REASON[cls], shape, WHY[cls].get(shape, WHY[cls]["*"]), vendor=first["vendor"],
                       company=first["company"], currency=first["currency"], received=received,
                       lines=self.bill_lines([item], False), pos=first["pos"], traits=["po_shared_in_batch"],
                       basis=basis, paired_by=paired_by, who=self.who(cls, [item], basis, first["pos"]))
        doc["items"] = [item]
        return doc

    @staticmethod
    def in_packs(line, item):
        line.update(quantity=txt(Decimal(item["bill"] // 25)), unit="PACK25", unit_price=txt(item["asked"] * 25))

    def competing(self, group):
        """Two or three invoices against one receipt; see COMPETING."""
        rng = self.rng
        ordered, arrived, seller, bills = group
        vendor = self.pick_vendor("service" if seller == "limit" else seller)
        while not (vendor["row"]["vat"] and vendor["row"]["bank_accounts"]):
            vendor = self.pick_vendor("service" if seller == "limit" else seller)
        company = self.pick_company(vendor)
        currency = self.company[company]["currency"]
        received = min(self.arrival(old=False), datetime.combine(AS_OF - timedelta(days=12), time(9)))
        day, shape = received.date(), "competing_for_one_receipt"
        limit = seller == "limit"
        items = self.new_items("service" if limit else seller, self.target(currency), len(ordered),
                               {"goods": "standard", "carrier": "service"}.get(seller, "limit"), True, limit)
        for item, whole, here in zip(items, ordered, arrived):
            unit = item["unit_of"] = money(item["bill"] / 50) if limit else max(1, item["bill"] // 50)
            item.update(asked=item["price"], prior=0 * unit, ordered=whole * unit, open_=here * unit)
        po = self.order(vendor, company, items, day, currency)
        self.book(po, items, day)
        for n, (cls, which, bill, how) in enumerate(bills):
            billed = [{**i, "bill": bill * i["unit_of"], "open_": 0} for i in (items if which is None else [items[which]])]
            for item in billed:
                item["rung"] = {"price": "price", "position": "position", "blind": "none"}.get(how, "text")
                if how == "dear":
                    item["asked"] = item["price"] + max(money(item["price"] * Decimal("0.07")), CENT)
                if seller == "carrier":
                    item["kind"] = "freight"
            lines = self.bill_lines(billed, False, how != "amount")
            if how == "pack":
                self.in_packs(lines[0], billed[0])
            basis, paired_by = self.basis(billed, len(items))
            reason = "lines_not_matched" if cls == "0" and how == "blind" else REASON[cls]
            doc = self.add(cls, reason, shape, WHY[cls][shape], vendor=vendor, company=company, currency=currency,
                           received=received, lines=lines, pos=[po], basis=basis, paired_by=paired_by,
                           gap="unexplained" if cls == "B" else None, who=self.who(cls, billed, "item", [po]),
                           traits=[f"number_{n + 1}_of_{len(bills)}", f"billed_by_{how}", f"{seller}_invoice"],
                           invoice_age=0, modes=("vat",) if cls == "0" else ("vat", "bank_account", "name"))
            if reason == "bank_account_differs":
                doc["inv"]["vendor_iban"] = self.bank_account(vendor["country"])
            doc["used"] = True
            received += timedelta(days=rng.randint(1, 4), minutes=rng.randint(1, 90))

    def print_oddities(self, doc):
        """Small things real paper does that must not change the answer."""
        inv, traits, chance = doc["inv"], doc["ans"]["traits"], self.chance
        if chance(0.03):
            inv["po_numbers"] = [f"{n[:4]} {n[4:7]} {n[7:]}" for n in inv["po_numbers"]]
            traits.append("po_printed_with_spaces")
        elif chance(0.15 if doc["ans"]["shape"] == "several_pos" else 0.01):  # the lines keep the plain number
            inv["po_numbers"] = ["00" + n for n in inv["po_numbers"]]
            traits.append("po_printed_with_leading_zeros")
        if chance(0.03):
            inv["lines"].append({**invoice_line("Delivered on 1 pallet", 0, 1, "PAL", kind="other"), "amount": None})
            traits.append("line_without_amount")
        if doc["ans"]["sheet"] != "A" and chance(0.03):
            inv["currency"] = None
            traits.append("no_currency_printed")
        if chance(0.015):
            inv["net_amount"] = None
            traits.append("net_from_gross_minus_tax")

    # ---- class E -------------------------------------------------------------------------------------------------
    def e_doc(self, shape, index):
        rng = self.rng
        modes = ("vat", "bank_account", "name")
        several = shape == "printed_position_is_deleted" or (index % 4 == 0 and shape in CLASS_SHAPES["E"]
                                                                  and shape.startswith("po_"))
        doc = self.match_doc("A", "items_printed" if several else "single_item", 99, quiet=True,
                             modes=modes,
                             flag=rng.choice(["deleted", "blocked"]) if shape == "po_deleted_or_blocked" else None,
                             received=self.arrival(old=self.chance(0.4)), plain_buyer=True)
        inv, ans = doc["inv"], doc["ans"]
        ans.update(sheet="E", reason_code=E_REASON.get(shape, shape), shape=shape, why=WHY["E"][shape],
                   match_basis=None, paired_by=None,
                   who_name=None if E_REASON.get(shape, shape) == "po_not_found" else doc["pos"][0]["who"])
        number = inv["po_numbers"][0]
        if shape == "po_not_found":
            if index % 5 < 3:
                inv["po_numbers"] = [self.missing_po_number(near=number)]
                ans["traits"].append("one_digit_from_a_real_po")
            elif index % 5 == 3:
                inv["po_numbers"] = [f"PO-{self.digits(5)}"]
                ans["traits"].append("suppliers_own_order_number")
            else:
                inv["po_numbers"] = [self.missing_po_number(), self.missing_po_number()]
                ans["traits"].append("two_numbers_none_exists")
        elif shape == "printed_position_is_deleted":  # another item of the PO is alive, but not the one billed
            dead = rng.choice(doc["items"])["stored"]["no"]
            row = next(i for i in self.po_items if (i["po_number"], i["po_item"]) == (number, dead))
            row[rng.choice(["deleted", "blocked"])] = True
        elif shape == "one_po_not_found_among_several":
            inv["po_numbers"].insert(index % 2, self.missing_po_number())
        elif shape == "bad_po_only_on_a_line":  # the header number is right; the number on the line is not
            inv["lines"][0]["po_number"] = self.missing_po_number(near=number)
        elif shape.startswith("one_po"):  # one number is right, and the other is not: the whole document waits
            other = self.other_vendor(doc["vendor"]) if shape == "one_po_of_another_vendor" else doc["vendor"]
            company = doc["company"] if shape != "one_po_of_another_company" else rng.choice(
                [c for c in self.company if c != doc["company"]])
            item = self.new_item("goods", doc["net"])
            self.state(item, "ready")
            day = doc["received"].date()
            second = self.order(other, company, [item], day, doc["currency"], like=doc["pos"][0],
                                flag="deleted" if shape == "one_po_deleted_among_several" else None)
            self.book(second, [item], day)
            inv["po_numbers"].insert(index % 2, second["number"])
        elif shape == "two_pos_each_invalid":  # theirs here, ours elsewhere: the vendor question is asked first
            buyer = self.company[rng.choice([c for c in self.company if c != doc["company"]])]
            other = self.other_vendor(doc["vendor"])
            item = self.new_item("goods", doc["net"])
            self.state(item, "ready")
            day = doc["received"].date()
            second = self.order(other, buyer["company_code"], [item], day, like=doc["pos"][0])
            self.book(second, [item], day)
            inv["po_numbers"].insert(index % 2, second["number"])
            inv.update(buyer_name=buyer["name"], buyer_vat=buyer["vat"])
        elif shape in ("po_other_vendor", "legal_form_with_a_slash"):
            other = self.other_vendor(doc["vendor"])
            found, name, vat, iban, _ = self.print_vendor(other, modes)
            if shape == "legal_form_with_a_slash":
                other = next(v for v in self.slashed if v is not doc["vendor"])
                found, name, vat, iban = "name", other["row"]["name"].replace("A/S", "AS"), None, None
            when = date.fromisoformat(inv["invoice_date"])
            inv["sender"] = f"billing@{other['first'].lower()}.example"
            inv.update(vendor_name=name, vendor_vat=vat, vendor_iban=iban, invoice_number=self.reference(other, when))
            ans.update(vendor_id=other["row"]["vendor_id"], vendor_found_by=found)
            doc["vendor"] = other
        elif shape == "po_other_company":
            by_name = index % 5 == 4  # names whose legal form has no dots, so there is one way to clean them
            codes = [c for c in (("2000", "4000", "5000", "7000") if by_name else self.company) if c != doc["company"]]
            buyer = self.company[rng.choice(codes)]
            inv.update(buyer_name=buyer["name"], buyer_vat=None if by_name else buyer["vat"])
            ans["traits"].append("buyer_known_by_name" if by_name else "buyer_known_by_vat")
        return doc

    def other_vendor(self, vendor):
        while True:
            other = self.pick_vendor("goods")
            if other is not vendor:
                return other

    # ---- documents that never reach the match --------------------------------------------------------------------
    def without_po(self, shape):
        rng = self.rng
        group = "carrier" if shape == "carrier_without_po" else rng.choice(["service", "service", "goods"])
        vendor = self.pick_vendor(group)
        company = self.pick_company(vendor)
        currency = self.company[company]["currency"]
        lines = []
        for _ in range(rng.choice([1, 1, 2, 3])):
            item = self.new_item(group, self.target(currency) / 2)
            lines.append(invoice_line(item["text"], item["bill"] * item["price"], item["bill"], item["unit"], item["price"],
                                      kind="goods" if group == "goods" else "service"))
        credit = shape == "credit_note_without_po"
        self.add("3", "no_po", shape, WHY["3"], vendor=vendor, company=company, currency=currency,
                 received=self.arrival(old=self.chance(0.25)), lines=lines,
                 modes=("unknown",) if shape == "unknown_vendor_without_po" else ("vat", "bank_account", "name"),
                 doc_type="credit_note" if credit else "invoice")

    def already_in_sap(self, shape):
        """A clean A document that SAP already holds: without station 2 it would be judged on its PO."""
        rng = self.rng
        unknown = shape.startswith("unknown")
        doc = self.match_doc("A", "single_item", 99, quiet=True, invoice_age=rng.randint(25, 60),
                             modes=("unknown",) if unknown else ("vat", "bank_account", "name"))
        status = {"sap_parked": "parked", "sap_blocked": "blocked", "sap_posted": "posted"}.get(shape, "paid")
        item, po, inv = doc["items"][0], doc["pos"][0], doc["inv"]
        when = date.fromisoformat(inv["invoice_date"]) + timedelta(days=rng.randint(2, 15))
        number, reference = self.document_number(), inv["invoice_number"]
        if self.chance(0.4):  # SAP keeps the number without separators: equal once cleaned
            stored = clean_reference(reference)
            if stored != reference:
                doc["ans"]["traits"].append("number_written_differently_in_sap")
        else:
            stored = reference
        if shape == "sap_reference_with_prefix":
            way = self.prefixed = (self.prefixed + 1) % 3
            stored = rng.choice(["RE", "CO"]) + ("00" if way == 1 else "-" if way == 2 else "") + clean_reference(reference)
            if way == 2:  # the paper prints the prefix and SAP does not
                stored, inv["invoice_number"] = clean_reference(reference), stored
            doc["ans"]["traits"].append(("prefix_in_sap", "prefix_and_zeros_in_sap", "prefix_on_paper")[way])
        if status != "parked":
            self.event(po, item["stored"], "IR", item["bill"], item["bill"] * item["price"], when, stored, number)
        self.register(doc["vendor"], stored, doc["net"], doc["company"], doc["currency"], status, when, po["number"],
                      number=number, gross=Decimal(inv["gross_amount"]))
        if shape == "sap_two_documents":
            self.register(doc["vendor"], stored, doc["net"], doc["company"], doc["currency"], "parked",
                          when + timedelta(days=3), po["number"], gross=Decimal(inv["gross_amount"]))
        doc["ans"].update(sheet="2", reason_code="already_in_sap", shape=shape, match_basis=None, paired_by=None,
                          why=WHY["2"]["unknown" if unknown else "sap"])

    def look_by_hand(self, shape, index):
        cls = "F" if shape == "credit_note" and index % 4 == 3 else "A"
        strange = {"bank_account_differs": True, "bank_account_without_record": False}.get(shape)
        if shape == "vendor_unknown":  # whatever the PO would say
            cls = "ADF"[index % 3]
        doc = self.match_doc(cls, "several_pos" if shape == "valid_pos_in_two_currencies" else shape if shape ==
                             "lines_not_matched" else "single_item", index if shape == "lines_not_matched" else 99,
                             quiet=True, modes=("vat",) if strange is not None else ("unknown",) if shape == "vendor_unknown"
                             else ("name", "po") if shape == "look_alike_vat"
                             else ("vat", "bank_account", "name"), on_record=strange,
                             received=min(self.arrival(old=False), datetime.combine(AS_OF - timedelta(days=4), time(8))))
        inv, ans, rng = doc["inv"], doc["ans"], self.rng
        reason = ("missing_fields" if shape.startswith(("missing", "amount", "lines_do", "negative"))
                  else {"no_currency": "missing_fields", "return_line": "credit_note", "look_alike_vat": "vendor_unknown",
                        "bank_account_without_record": "bank_account_differs"}[shape]
                  if shape in ("no_currency", "return_line", "look_alike_vat", "bank_account_without_record")
                  else "currency_differs" if shape == "valid_pos_in_two_currencies" else shape)
        ans.update(sheet="0", reason_code=reason, shape=shape, why=WHY["0"][shape], match_basis=None, paired_by=None,
                   who_name=None)
        if shape in ("lines_not_matched", *BEFORE_A):  # judged last: how the lines were matched is still shown
            ans.update(match_basis=doc["basis"][0], paired_by=doc["basis"][1])
        if shape == "vendor_unknown" and index % 4 == 3:
            inv["po_numbers"] = [self.missing_po_number(near=inv["po_numbers"][0])]
        elif shape == "no_currency":
            inv["currency"] = None
        elif shape == "unsure_reading":
            inv["unsure_fields"] = [["net_amount"], ["po_numbers", "buyer_name"], ["invoice_date"], ["lines"],
                                    ["vendor_vat"], ["invoice_number"], ["tax_amount"]][index % 7]
            if inv["unsure_fields"] == ["tax_amount"]:
                inv["net_amount"] = None  # so the net is computed from the doubtful tax
        elif shape == "look_alike_vat":  # the real name, and a VAT number of its own
            inv["vendor_vat"] = self.vat(doc["vendor"]["country"])
        elif shape == "parked_on_order":
            when = self.day(doc["received"].date() - timedelta(days=30), doc["received"].date() - timedelta(days=8))
            claimed = doc["net"] if index % 2 else max(money(doc["net"] / 4), Decimal("1.00"))
            self.register(doc["vendor"], self.reference(doc["vendor"], when), claimed, doc["company"], doc["currency"],
                          "parked", when, doc["pos"][0]["number"])
        elif shape == "possible_duplicate":
            when = date.fromisoformat(inv["invoice_date"])
            again = self.reference(doc["vendor"], when)
            if index % 3 == 2:  # the same number and gross, booked under another vendor
                other = self.other_vendor(doc["vendor"])
                self.register(other, inv["invoice_number"], doc["net"], doc["company"], doc["currency"], "posted", when,
                              gross=Decimal(inv["gross_amount"]))
            elif index % 3 == 1:  # booked under another number
                row = self.register(doc["vendor"], again, doc["net"], doc["company"], doc["currency"],
                                    ("posted", "paid", "parked")[index // 3 % 3], when, gross=Decimal(inv["gross_amount"]))
                row["invoice_date"] = inv["invoice_date"]
            elif self.twins_without_po:  # or sent the same morning under another number and without its PO
                self.twins_without_po -= 1
                self.copy(doc, "3", "no_po", "same_invoice_later_with_po", WHY["3"], hours=-2, invoice_number=again,
                          po_numbers=[], lines=[{**l, "po_number": None, "po_item": None} for l in inv["lines"]])
            else:
                row = self.register(doc["vendor"], again, doc["net"], doc["company"], doc["currency"], "posted", when,
                                    gross=Decimal(inv["gross_amount"]))
                row["invoice_date"] = inv["invoice_date"]
        elif strange is not None:
            inv["vendor_iban"] = self.bank_account(doc["vendor"]["country"])
        elif shape == "unreadable":
            keep = ("email_id", "received_at", "sender", "file_name")
            inv.update({k: None for k in INVOICE_FIELDS if k not in keep})
            inv.update(conflicting_fields=[], doc_type="unreadable", doc_type_confidence=rng.choice([0.3, 0.95, 1.0]),
                       po_numbers=[], lines=[], freight="none", unsure_fields=[], read_source="image", subject="Scan",
                       reader_notes="Blank or damaged scan")
            ans.update(vendor_id=None, vendor_found_by=None)
        elif shape == "unsure_type":
            inv.update(doc_type=rng.choice(["invoice", "invoice", "credit_note", "reminder", "other"]),
                       doc_type_confidence=round(rng.uniform(0.45, 0.89), 2), unsure_fields=["doc_type"])
        elif shape == "files_disagree":
            fields = (["net_amount", "gross_amount"], ["po_numbers"], ["invoice_number"], ["vendor_iban"],
                      ["invoice_date", "lines"])[index % 5]
            inv.update(conflicting_fields=list(fields), read_source="xml", file_name=inv["file_name"][:-4] + ".xml",
                       reader_notes=f"Also shown by {inv['file_name']}")
        elif shape == "return_line":  # everything billed is received, and a credit for returned goods sits inside
            item = doc["items"][0]
            back = money(item["price"] * max(1, item["bill"] // 20))
            inv["lines"].append(invoice_line("Returned goods", -back, -max(1, item["bill"] // 20) if index % 3 != 1 else None,
                                             item["unit"] if index % 3 != 1 else None,
                                             item=item["stored"]["no"] if index % 3 else None))
            net = doc["net"] - back
            tax = money(net * self.tax_rate(doc["vendor"]["country"], doc["company"]))
            inv.update(net_amount=txt(net), tax_amount=txt(tax), gross_amount=txt(net + tax))
        elif shape == "negative_line_and_wrong_sum":
            net = Decimal(inv["net_amount"])
            inv["lines"].append(invoice_line("Discount", -money(net * Decimal("0.05")), kind="other"))
            inv["unsure_fields"] = ["lines"]
        elif shape == "lines_do_not_add_up":  # everything else is clean and received: without this rule it would be on A
            line = inv["lines"][0]
            line["amount"] = txt(money(Decimal(line["amount"]) * (Decimal("0.9") if index % 2 else Decimal("1.05"))))
            inv["unsure_fields"] = ["lines"]
        elif shape == "missing_number":
            inv.update(invoice_number=None, unsure_fields=["invoice_number"])
        elif shape == "missing_amounts":
            inv.update(net_amount=None, tax_amount=None, gross_amount=None, unsure_fields=["net_amount", "gross_amount"])
        elif shape == "amount_not_positive":
            sign = -1 if index % 2 else 0
            inv.update({k: txt(money(sign * Decimal(inv[k]))) for k in ("net_amount", "tax_amount", "gross_amount")})
            for line in inv["lines"]:
                line.update(amount=txt(money(sign * Decimal(line["amount"]))), quantity=None, unit_price=None)
        elif shape == "missing_net_and_tax":
            inv.update(net_amount=None, tax_amount=None, unsure_fields=["net_amount", "tax_amount"])
        elif shape == "credit_note":
            inv["doc_type"] = "credit_note"
            if index % 2:
                for key in ("net_amount", "tax_amount", "gross_amount"):
                    inv[key] = txt(-Decimal(inv[key]))
                for line in inv["lines"]:
                    line["amount"] = txt(-Decimal(line["amount"]))
                    line["quantity"] = line["quantity"] and txt(-Decimal(line["quantity"]))
            if index % 3 == 0:  # the credited invoice is in SAP under the same number: not a duplicate
                when = self.day(doc["received"].date() - timedelta(days=60), doc["received"].date() - timedelta(days=20))
                self.register(doc["vendor"], inv["invoice_number"], doc["net"], doc["company"], doc["currency"], "paid",
                              when)
                ans["traits"].append("invoice_in_sap_with_same_number")
        elif shape == "valid_pos_in_two_currencies":
            for row in self.po_items:
                if row["po_number"] == doc["pos"][1]["number"]:
                    row["currency"] = "USD"
        elif shape == "currency_differs":
            inv["currency"] = rng.choice([c for c in ("USD", "EUR", "GBP") if c != doc["currency"]])

    def not_an_invoice(self, shape):
        rng = self.rng
        known = rng.choice([d for d in self.docs if d["known"] and d["inv"]["invoice_number"]])
        about_an_invoice = shape in ("reminder", "statement", "payment_question")
        from_vendor = about_an_invoice or shape == "other"
        doc = self.add("1", "not_invoice", shape, WHY["1"], vendor=known["vendor"] if from_vendor else None,
                       company=known["company"] if from_vendor else None, received=self.arrival(old=self.chance(0.4)),
                       doc_type=shape, reference="-")
        inv = doc["inv"]
        mentions = shape == "reminder" or (shape == "payment_question" and self.chance(0.6))
        subject = {"reminder": "Payment reminder", "statement": "Statement of account", "other": "Order confirmation",
                   "payment_question": "When will this be paid?", "bank_change": "New bank details",
                   "advertising": "Autumn offers", "suspicious": "URGENT overdue settlement"}[shape]
        body = shape in ("payment_question", "bank_change", "advertising", "suspicious")
        inv.update(invoice_number=known["inv"]["invoice_number"] if mentions else None, invoice_date=None, net_amount=None,
                   tax_amount=None, gross_amount=None, currency=None, subject=subject,
                   file_name="__body__" if body else f"{shape}.pdf", read_source="email_body" if body else "pdf_text")
        if mentions:
            doc["ans"]["traits"].append("mentions_an_invoice_of_this_batch")

    # ---- second pass: rows that make two documents, or a document and SAP, look alike ----------------------------
    def candidates(self, sheets, count, min_age=0, known=True, found_by=None):
        rows = [d for d in self.docs if d["ans"]["sheet"] in sheets and d["known"] == known
                and (not found_by or d["ans"]["vendor_found_by"] in found_by) and not d.get("used")
                and d["inv"]["doc_type"] == "invoice" and (AS_OF - d["received"].date()).days >= min_age]
        chosen = self.rng.sample(rows, min(count, len(rows)))
        for doc in chosen:
            doc["used"] = True
        return chosen

    def look_alikes(self):
        rng = self.rng
        earlier = lambda d: self.day(d["received"].date() - timedelta(days=40), d["received"].date() - timedelta(days=5))
        for n, doc in enumerate(self.candidates("ACDF3", self.count(12))):
            self.register(doc["vendor"], doc["inv"]["invoice_number"], doc["net"], doc["company"], doc["currency"],
                          "reversed" if n % 4 == 3 else "returned", earlier(doc))
            doc["ans"]["traits"].append("earlier_copy_returned_or_reversed")
        for doc in self.candidates("ADF3", self.count(6)):
            other = self.pick_vendor("goods")
            if other is not doc["vendor"]:
                self.register(other, doc["inv"]["invoice_number"], doc["net"] + 100, other["row"]["company_codes"][0],
                              doc["currency"], "paid", earlier(doc))
                doc["ans"]["traits"].append("same_number_from_another_vendor_in_sap")
        for doc in self.candidates("ADF", self.count(4)):
            self.register(doc["vendor"], doc["inv"]["invoice_number"], -doc["net"], doc["company"], doc["currency"],
                          "posted", earlier(doc), credit=True)
            doc["ans"]["traits"].append("credit_note_in_sap_with_same_number")
        for doc in self.candidates("A", self.count(3)):  # another gross and another date: an unrelated old correction
            number = "CO" + clean_reference(doc["inv"]["invoice_number"])
            self.register(doc["vendor"], number, doc["net"] + 75, doc["company"], doc["currency"], "posted",
                          doc["received"].date() - timedelta(days=60))
            doc["ans"]["traits"].append("unrelated_prefixed_number_in_sap")
        unsure = [d for d in self.docs if d["ans"]["shape"] == "unsure_type"]
        for doc, bad in zip(self.candidates("AD", self.count(3), min_age=0), unsure):
            # The first copy was taken for another type of document, so the good copy is not a repetition of it.
            when = doc["received"] - timedelta(days=2)
            keep = {k: bad["inv"][k] for k in ("doc_type_confidence", "unsure_fields", "email_id")}
            keep["doc_type"] = rng.choice(["reminder", "other", "credit_note"])
            bad["inv"].update({**json.loads(json.dumps(doc["inv"])), **keep, "received_at": when.isoformat() + "Z"})
            bad["received"] = when
            bad["ans"].update(vendor_id=doc["ans"]["vendor_id"], vendor_found_by=doc["ans"]["vendor_found_by"])
            doc["ans"]["traits"].append("first_copy_read_as_another_type")

    def copy(self, doc, sheet, reason, shape, why, hours=0, **changes):
        """The same paper again, some days later (or `hours` from now)."""
        late = (AS_OF - doc["received"].date()).days
        when = doc["received"] + (timedelta(hours=hours) if hours else timedelta(
            days=self.rng.randint(1, late), minutes=self.rng.randint(1, 50)))
        inv = json.loads(json.dumps(doc["inv"]))
        inv.update({"email_id": f"<{self.digits(12)}@copy.example>", "received_at": when.isoformat() + "Z",
                    "subject": "Copy: " + inv["subject"], "file_name": "copy_" + inv["file_name"], **changes})
        copy = {**doc, "inv": inv, "received": when, "ans": {
            "doc_id": None, "sheet": sheet, "reason_code": reason, "shape": shape, "why": why, "match_basis": None,
            "paired_by": None, "gap_explained_by": None, "who_name": None, "vendor_id": doc["ans"]["vendor_id"],
            "vendor_found_by": doc["ans"]["vendor_found_by"], "traits": []}}
        self.docs.append(copy)
        return copy

    def strange_accounts(self):
        """Known vendors whose printed account is not on their record. It must move no document."""
        for sheet, count in STRANGE_ACCOUNTS.items():
            for doc in self.candidates(sheet, self.count(count), found_by=("vat",)):
                doc["inv"]["vendor_iban"] = self.bank_account(doc["vendor"]["country"])
                doc["ans"]["traits"].append("bank_account_not_on_record")

    def bank_account_check(self, doc):
        """SPEC section 6: the expected extra field for documents whose vendor is known."""
        vendor = next((v["row"] for v in self.vendors if v["row"]["vendor_id"] == doc["ans"]["vendor_id"]), None)
        if not vendor:
            return None
        printed = doc["inv"]["vendor_iban"]
        if not printed:
            return "not_printed"
        if not vendor["bank_accounts"]:
            return "no_record"
        return "match" if any(printed.replace(" ", "") in known for known in vendor["bank_accounts"]) else "differs"

    def credit_notes_of_batch(self, count):
        for doc in self.candidates("ABCDF", count, min_age=4):
            self.copy(doc, "0", "credit_note", "credit_note_of_batch_invoice", WHY["0"]["credit_note_of_batch_invoice"],
                      doc_type="credit_note", subject=f"Credit note {doc['inv']['invoice_number']}")

    def repeat(self, count, unknown, half_read, waiting):
        """Copies of documents of this batch. The last known original is sent three times."""
        nameless = self.candidates("03", unknown, min_age=4, known=False)
        for doc in nameless:
            self.copy(doc, "2", "repeated_in_batch", "unknown_vendor_twice", WHY["2"]["nameless"],
                      vendor_name=doc["inv"]["vendor_name"].upper())
        # The first copy may hide its supplier only without a PO: with one, it would be on sheet 0.
        hidden_first = self.candidates("3", half_read // 2, min_age=4)
        for doc in hidden_first + self.candidates("ABCDF3", half_read - len(hidden_first), min_age=4):
            copy = self.copy(doc, "2", "repeated_in_batch", "copy_with_unreadable_vendor", WHY["2"]["nameless"])
            blind = doc if doc in hidden_first else copy
            blind["inv"].update(vendor_name=f"{self.word()} Trading", vendor_vat=None, vendor_iban=None)
            blind["ans"].update(vendor_id=None, vendor_found_by=None)
            blind["ans"]["traits"].append("vendor_unknown")
            blind["known"] = False
        # The first copy waits on sheet 0; the second is clean, and would be on A if the first did not count.
        first = [d for shape, most in (("bank_account_differs", 2), ("files_disagree", 9))
                 for d in [d for d in self.docs if d["ans"]["shape"] == shape and (AS_OF - d["received"].date()).days][:most]]
        for doc in first[:waiting]:
            right = {"conflicting_fields": []}
            if doc["ans"]["shape"] == "bank_account_differs":
                right["vendor_iban"] = doc["vendor"]["row"]["bank_accounts"][0]
            self.copy(doc, "2", "repeated_in_batch", "first_copy_on_sheet_0", WHY["2"]["waiting"], **right)
        count += waiting - len(first[:waiting])
        count += unknown - len(nameless)  # a very small batch may have no unknown vendor
        originals = self.candidates("ABCDEF3", count - 1 if count > 2 else count, min_age=4)
        for doc in originals + (originals[-1:] if count > 2 else []):
            copy = self.copy(doc, "2", "repeated_in_batch", "repeated_in_batch", WHY["2"]["batch"])
            if self.chance(0.4):
                copy["inv"]["invoice_number"] = clean_reference(copy["inv"]["invoice_number"]).lower()
                copy["ans"]["traits"].append("number_written_differently")

    def no_accidental_duplicates(self):
        """Same vendor, date and gross under another number is planted on purpose or not at all."""
        rows = defaultdict(list)
        for row in self.sap_invoices:
            rows[row["vendor_id"], row["invoice_date"], row["gross_amount"]].append(row)
        for doc in self.docs:
            if doc["ans"]["sheet"] == "A" or (
                    doc["ans"]["shape"] in BEFORE_A and doc["ans"]["shape"] != "possible_duplicate"):
                inv = doc["inv"]
                for row in rows[doc["ans"]["vendor_id"], inv["invoice_date"], inv["gross_amount"]]:
                    row["invoice_date"] = (date.fromisoformat(row["invoice_date"]) - timedelta(days=30)).isoformat()

    def filler(self):
        """Facts no document points at: other open POs (candidates for sheets E and 3) and old paid invoices."""
        for _ in range(self.count(FILLER_OPEN_POS)):
            group = self.rng.choice(["goods", "goods", "service", "carrier"])
            vendor = self.pick_vendor(group)
            company = self.pick_company(vendor)
            item = self.new_item(group, self.target(self.company[company]["currency"]),
                                 "standard" if group == "goods" else "service")
            self.state(item, self.rng.choice(["ready", "none", "part"]), before=self.chance(0.3))
            day = AS_OF - timedelta(days=self.rng.randint(1, 60))
            self.book(self.order(vendor, company, [item], day), [item], day)
        for _ in range(self.count(FILLER_INVOICES)):
            vendor = self.pick_vendor(self.rng.choice(["goods", "service", "service", "carrier"]))
            company = self.pick_company(vendor)
            currency = self.company[company]["currency"]
            when = AS_OF - timedelta(days=self.rng.randint(20, 330))
            self.register(vendor, self.reference(vendor, when), self.target(currency), company, currency,
                          "paid" if (AS_OF - when).days > 40 else "posted", when)

    # ---- all together --------------------------------------------------------------------------------------------
    def build(self):
        groups = COMPETING[:self.count(len(COMPETING))]
        for group in groups:
            self.competing(group)
        apart = defaultdict(int)
        for doc in self.docs:
            apart[doc["ans"]["sheet"]] += 1
        for cls, shapes in CLASS_SHAPES.items():
            for shape, count in allocate(shapes, self.scale, apart[cls]).items():
                for index in range(count):
                    self.e_doc(shape, index) if cls == "E" else self.match_doc(cls, shape, index)
        without = allocate(OTHER_SHAPES["3"], self.scale)
        self.twins_without_po = without.pop("same_invoice_later_with_po")
        for shape, count in without.items():
            for _ in range(count):
                self.without_po(shape)
        other = allocate(OTHER_SHAPES["2"], self.scale)
        repeats, nameless, half_read, waiting = map(other.pop, ("repeated_in_batch", "unknown_vendor_twice",
                                                       "copy_with_unreadable_vendor", "first_copy_on_sheet_0"))
        for shape, count in other.items():
            for _ in range(count):
                self.already_in_sap(shape)
        by_hand = allocate(OTHER_SHAPES["0"], self.scale, apart["0"])
        credits = by_hand.pop("credit_note_of_batch_invoice")
        for shape, count in by_hand.items():
            for index in range(count):
                self.look_by_hand(shape, index)
        for _ in range(self.twins_without_po):  # a very small batch may have too few possible duplicates
            self.without_po("supplier_without_po")
        self.look_alikes()
        self.strange_accounts()
        self.credit_notes_of_batch(credits)
        self.repeat(repeats, nameless, half_read, waiting)
        for shape, count in allocate(OTHER_SHAPES["1"], self.scale).items():
            for _ in range(count):
                self.not_an_invoice(shape)
        self.filler()
        self.no_accidental_duplicates()
        return self.tables("SYN")

    def tables(self, prefix):
        self.docs.sort(key=lambda d: (d["inv"]["received_at"], d["inv"]["email_id"]))
        for n, doc in enumerate(self.docs, 1):
            doc["inv"]["doc_id"] = doc["ans"]["doc_id"] = f"{prefix}-{n:05d}"
            doc["ans"]["bank_account_check"] = self.bank_account_check(doc)
        return {
            "invoices": [{k: d["inv"][k] for k in INVOICE_FIELDS} for d in self.docs],
            "po_items": sorted(self.po_items, key=lambda r: (r["po_number"], int(r["po_item"]))),
            "po_history": sorted(self.po_history, key=lambda r: (r["po_number"], r["posting_date"], int(r["po_item"]))),
            "sap_invoices": sorted(self.sap_invoices, key=lambda r: (r["vendor_id"], r["reference"], r["status"])),
            "vendors": [v["row"] for v in self.vendors], "companies": self.companies,
        }, [d["ans"] for d in self.docs]


WHY = {
    "A": {"*": "Everything billed is received and not yet invoiced, at the PO price: all seven questions pass.",
          "partial_billing": "Bills less than what is received; that is normal and lands on A.",
          "no_receipt_needed": "No receipt is required, the PO has room and the amount fits.",
          "value_limit": "The limit has room and covers the amount (accepted entries too, where they are required).",
          "competing_for_one_receipt": "First in line for this receipt, or enough is left after the earlier ones on A.",
          "one_item_over_invoiced": "Another item is invoiced beyond its order; items are never netted, so it takes nothing.",
          "unit_differs": "Billed in packs, ordered in single units: compared on values, and they are equal.",
          "quantity_without_unit_price": "The quantity is printed and received, and the amount equals the PO price.",
          "discount_on_totals": "The positive lines bill exactly everything available; the discount does not change that.",
          "freight_with_position_price_and_text": "The freight line names the order's own transport item by price and text.",
          "freight_on_its_own_position": "The freight has its own item on the PO, received like the rest.",
          "carrier_invoice": "A carrier's lines are what it bills, not charges; the trips are received and fit.",
          "only_freight_lines": "Only freight lines: they are what is billed, and the order is for them.",
          "same_price_on_two_items": "The price fits two items, so nothing says which is billed; all that is open is received.",
          "same_text_on_two_items": "The text fits two items, so nothing says which is billed; all that is open is received.",
          "items_on_totals": "No line can be paired with an item, but everything open on the order is received.",
          "no_lines_read": "No line has an amount, so the net is judged, and it is received.",
          "negative_line": "The discount line is left out; the other lines are received and at the PO price.",
          "position_contradicted": "Price and text name another item than the printed position: nothing pairs, all is billed.",
          "lines_of_kind_other": "Lines of kind other count like goods.",
          "equivalent_unit_code": "The invoice says C62 or H87 and the order EA: the same unit, so quantities are compared.",
          "free_item": "The free item is received and billed at nothing.",
          "price_and_text_disagree": "Every line names one item at another's price, so none is paired; all open is received.",
          "text_differs_in_punctuation": "The text is the item's but for punctuation; another item, not billed, is still open.",
          "reversal_in_history": "The earlier posting was reversed, so the PO has its full room again.",
          "parked_on_po": "A parked invoice sits on the PO, and what is received carries both."},
    "B": {"*": "There is room and it is received, but the price or amount is above the PO; nothing explains the gap.",
          "competing_for_one_receipt": "Enough is left after the earlier invoice, but this one is dearer than the PO.",
          "equivalent_unit_code": "Same unit under another code: the quantity is received, and it is dearer than the PO.",
          "only_surcharge_lines": "Only surcharges are billed: all are charges, and together they are the gap.",
          "lines_of_kind_other": "Lines of kind other count like goods; the gap is the freight line beside them.",
          "negative_line": "One line is dearer than the PO; the discount line does not pay for it.",
          "quantity_without_unit_price": "Amount divided by quantity is above the PO price.",
          "freight_prints_only_a_position": "A printed position alone does not make a freight line core: it is a charge.",
          "dear_line_beside_a_cheap_line": "One line is above the PO price and another below; gaps are never netted.",
          "cheap_goods_do_not_pay_freight": "The goods are cheaper than ordered, but they do not pay for the freight line.",
          "dear_price_without_quantity": "The amount fits, but the printed unit price is above the PO's.",
          "dear_price_in_value_form": "More is received than billed, so the value fits, but one printed price is above the PO's.",
          "carrier_with_fuel_surcharge": "The trips match; the gap is the fuel surcharge, a charge on a carrier's invoice too.",
          "free_item": "An amount is billed on an item that is free on the order.",
          "free_item_without_quantity": "An amount without quantity on a free item is a gap, not a missing receipt.",
          "paired_by_price": "The goods match; the gap is exactly the freight line.",
          "limit_and_freight_line": "The limit covers the work exactly; the gap is the freight line on top.",
          "unit_differs": "Other unit, so compared on values: everything is received and the invoice is larger.",
          "quantity_without_unit_price": "The quantity is received; the amount is above quantity times PO price.",
          "freight_under_goods_position": "The goods match; the freight line under their position is a charge, and the gap.",
          "freight_explains_gap": "The goods match; the gap is exactly the freight line that has no PO position.",
          "freight_does_not_explain": "There is a freight line, but goods are dearer as well: it does not equal the gap.",
          "surcharge_explains_gap": "The goods match; the gap is exactly the surcharge line.",
          "freight_and_surcharge_explain": "The goods match; freight and surcharge lines together are the gap."},
    "C": {"*": "Part of what is billed is received and not yet invoiced, and part is still to be received.",
          "discount_brings_net_under_the_receipt": "The net fits the receipt only because of a discount; the line bills more.",
          "competing_for_one_receipt": "An earlier invoice of this run on A takes part of the receipt; the rest is too little.",
          "items_on_totals": "Nothing says which items are billed, and part of the order is not received.",
          "same_price_on_two_items": "The price fits two items, and part of the order is not received.",
          "same_text_on_two_items": "The text fits two items, and part of the order is not received.",
          "reversal_in_history": "All was received, then part of the receipt was reversed."},
    "D": {"*": "The PO has room, but nothing is received beyond what earlier invoices already used.",
          "service_entry": "The PO has room, but no accepted service entry is left for this invoice.",
          "competing_for_one_receipt": "An earlier invoice of this run on A takes the whole receipt; more is still ordered.",
          "reversal_in_history": "The receipt was reversed, so nothing is received."},
    "E": {"po_not_found": "No printed PO number exists.",
          "po_other_vendor": "The PO exists but belongs to another vendor, who names no other invoicing party.",
          "po_other_company": "The PO is this vendor's but belongs to another of our companies than the one invoiced.",
          "printed_position_is_deleted": "A position printed on the invoice is deleted or blocked; other items are alive.",
          "two_pos_each_invalid": "One PO is another vendor's, the other belongs to another company; the vendor is asked first.",
          "one_po_not_found_among_several": "One printed number exists and the other does not: the whole document waits.",
          "bad_po_only_on_a_line": "The header number is right, but a line prints a number that does not exist.",
          "one_po_of_another_vendor": "One printed PO is right and the other is another vendor's.",
          "one_po_of_another_company": "One printed PO is right and the other belongs to another of our companies.",
          "one_po_deleted_among_several": "One printed PO is right and the other has no active item.",
          "legal_form_with_a_slash": "Printed AS, on record A/S: the vendor is found by name, and the PO is not theirs.",
          "po_deleted_or_blocked": "The PO is right, but every item is deleted or blocked."},
    "F": {"*": "Posted invoices already use the whole ordered value: no room is left.",
          "items_printed": "At least one printed PO position has no room left.",
          "billed_beyond_order": "Some value is left, but the invoice bills more pieces than the order has open; "
                                 "a receipt beyond the order does not create room.",
          "limit_too_small": "Something is left of the limit, but less than this invoice: a question of room, not price.",
          "earlier_billed_dearer": "The pieces are open, but earlier invoices cost more: their value is above the room left.",
          "competing_for_one_receipt": "Without the earlier invoice of this run on A it would fit; what is left does not cover it.",
          "reversal_in_history": "Posted, reversed and posted again: the sum still uses the whole order."},
    "0": {"return_line": "A negative line with a position or a quantity is a return: a credit inside the invoice.",
          "look_alike_vat": "Ready, but the supplier is known only by name or PO and prints a VAT number not on record.",
          "parked_on_order": "Ready, but a parked invoice already claims the receipt and the order cannot carry both.",
          "bank_account_without_record": "Ready, but it prints a bank account and the vendor has none on record.",
          "vendor_unknown": "The supplier cannot be recognised and a PO is printed: nothing can be compared.",
          "lines_not_matched": "Something is received, but the invoice bills part of the order and nothing says which part.",
          "possible_duplicate": "Ready in every other way, but the same vendor, date and gross exist under another number.",
          "unsure_reading": "Ready in every other way, but the reader is not sure of a key field.",
          "no_currency": "Ready in every other way, but no currency is printed.",
          "bank_account_differs": "Ready to post in every other way, but it asks for payment to an account not on record.",
          "competing_for_one_receipt": "It lands on sheet 0, so it takes nothing, and the next invoice for the same receipt gets it.",
          "files_disagree": "Two files of the same email show this invoice and disagree on a field.",
          "unreadable": "The document cannot be read.", "unsure_type": "The reader is less than 0.90 sure of the type.",
          "missing_number": "No invoice number.", "missing_amounts": "Neither net nor gross amount.",
          "negative_line_and_wrong_sum": "There is a discount line, and even with it the lines do not add up to the net.",
          "lines_do_not_add_up": "The line amounts do not add up to the net: a line was not read, or the invoice is wrong.",
          "amount_not_positive": "Typed as an invoice, but the amount is zero or negative.",
          "missing_net_and_tax": "Only the gross amount is known and the tax is not, so there is no net to compare.",
          "credit_note": "A credit note that passes stations 1 to 4; matching it is out of scope.",
          "credit_note_of_batch_invoice": "Same vendor and number as an invoice of this batch, but another document type: "
                                          "not a repetition, and credit notes are not matched.",
          "valid_pos_in_two_currencies": "The valid POs do not share one currency.",
          "currency_differs": "The printed currency is not the currency of the PO."},
    "1": "Not an invoice nor a credit note.",
    "2": {"sap": "SAP already holds this vendor's invoice number, in a status that counts.",
          "unknown": "Vendor unknown, but SAP holds the same number with the same gross amount.",
          "nameless": "One of the two vendors is unknown, but number and gross amount are the same.",
          "waiting": "The first copy waits on sheet 0; it counts, or the invoice could be posted twice.",
          "batch": "An earlier document of this batch has the same vendor and number."},
    "3": "No PO number is printed.",
}


def write(folder, tables, answer, extra=()):
    folder.mkdir(parents=True, exist_ok=True)
    problems = [p for name, rows in tables.items() for p in validate_table(name, rows)]
    if problems:
        raise ValueError("invalid tables:\n" + "\n".join(problems))
    for name, rows in [*tables.items(), ("answer", answer), ("config", {"as_of": AS_OF.isoformat()}), *extra]:
        (folder / f"{name}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8",
                                             newline="\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--scale", type=float, default=1.0)
    args = parser.parse_args(argv)
    tables, answer = Backlog(args.seed, args.scale).build()
    write(args.out, tables, answer)
    counts = defaultdict(int)
    for row in answer:
        counts[row["sheet"]] += 1
    print(", ".join(f"{name} {len(rows)}" for name, rows in tables.items()))
    print("sheets: " + ", ".join(f"{s} {counts[s]}" for s in "ABCDEF0123"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
