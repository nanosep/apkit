"""Independent review of core/ against SPEC.md.

What this is. Four rounds of review, written by a reviewer who did not write the core. Run it before the kit touches
real data and after every change to core/ or SPEC.md:

    python -m unittest tests.test_core_review        (about two minutes; standard library only)

How to read it. A failing test is a finding: its docstring says what SPEC.md requires. A test marked expectedFailure
documents a limit that SPEC section 10 accepts; do not mark anything else that way.

- FirstRound to FourthRound: the smallest example of each finding, rewritten where the text of SPEC changed.
- Holds: hard cases that worked from the start.
- Properties: random scenarios with fixed seeds (20261224, 7, 11 and 5), so a failure repeats exactly. oracle() is a
  second reading of stations 4 to 7, compared sheet by sheet with the core; audit() recomputes the money of sheet A.
  It was written from SPEC.md, and corrected after comparisons where the reviewer had misread the text. Agreement therefore means "two readings of the same text",
  not "the text is right".

Measured in the fourth round (12,000 scenarios of scenario2(), seed 99, first invoice of each, where what the invoice
really bills is known). The measuring script is not part of the kit.
- Wrong documents on sheet A: 79 of 1,965 (4%); on totals 1 of 30. On the frozen core: 70 of 1,956; on totals 1 of 30.
- Of 2,759 invoices that could truly be posted, 1,857 (67%) reach A; 626 wait as lines_not_matched and 240 because a
  parked invoice claims the order.
WARNING: these numbers come from invented data. They compare versions of the core; they do not predict what happens
with a real mailbox and a real SAP system. Count again there before trusting sheet A.
"""
import copy
import itertools
import json
import random
import re
import unittest
from decimal import ROUND_HALF_UP, Decimal as D
from pathlib import Path

from contracts.validate import validate_table
from core.normalize import clean_name
from core.stations import classify

CFG = {"as_of": "2026-12-24", "language": "en"}
CENT = D("0.01")


def item(po="4500000001", no="10", value="100.00", qty="10", price="10.00", **kw):
    row = dict(po_number=po, po_item=no, company_code="1000", vendor_id="V1", vendor_name="Acme Foods",
               invoicing_party_id=None, currency="EUR", item_text=None, item_category="standard", quantity=qty,
               unit="EA", net_price=price, net_value=value, gr_required=True, deleted=False, blocked=False,
               delivery_completed=None, final_invoice=None, requisitioner="Ana", purchasing_group="PG1",
               plant="P1", delivery_date=None, created_on=None)
    row.update(kw)
    return row


def hist(event="GR", value="100.00", qty="10", po="4500000001", no="10", doc="5000000001"):
    return dict(po_number=po, po_item=no, event=event, doc_number=doc, posting_date="2026-12-01", quantity=qty,
                value=value, reference="OLD" if event == "IR" else None)


def line(amount="100.00", qty="10", no="10", kind="goods", **kw):
    row = dict(text="line", quantity=qty, unit=None, unit_price=None, amount=amount, po_number=None, po_item=no,
               kind=kind)
    row.update(kw)
    return row


def inv(doc_id="d1", net="100.00", lines=(), at="2026-12-10T10:00:00", **kw):
    row = dict(doc_id=doc_id, email_id=None, received_at=at, sender=None, subject=None, file_name=None,
               doc_type="invoice", doc_type_confidence=0.99, vendor_name="Acme Foods", vendor_vat="ES1",
               vendor_iban=None, buyer_name=None, buyer_vat=None, invoice_number="INV-" + doc_id, invoice_date=None,
               currency="EUR", net_amount=net, tax_amount=None, gross_amount=net, po_numbers=["4500000001"],
               freight="none", freight_evidence=None, lines=list(lines), unsure_fields=[], conflicting_fields=[],
               read_source=None, reader_notes=None)
    row.update(kw)
    return row


def sap(reference, gross="100.00", **kw):
    row = dict(vendor_id="V1", reference=reference, doc_number="1900000001", fiscal_year=None, company_code=None,
               invoice_date=None, posting_date=None, gross_amount=gross, currency="EUR", status="posted",
               payment_date=None, po_number=None, net_amount=None, is_credit_note=None)
    row.update(kw)
    return row


VENDORS = [dict(vendor_id="V1", name="Acme Foods", other_names=[], vat="ES1", bank_accounts=[], company_codes=[],
                is_carrier=None)]


def run(docs, items, history=(), sap_rows=(), vendors=None, **cfg):
    tables = dict(invoices=list(docs), po_items=list(items), po_history=list(history), sap_invoices=list(sap_rows),
                  vendors=vendors or VENDORS)
    return classify(tables, {**CFG, **cfg})


def sheets(results):
    return "".join(r["sheet"] for r in results)


class FirstRound(unittest.TestCase):
    # ---- a document on A that should not be there
    def test_two_carrier_invoices_do_not_share_one_receipt(self):
        """SPEC 5, several invoices on one PO: the older one takes the receipt, the newer is judged on what is left.
        When every line is freight without position, N_core is 0, so the first invoice takes nothing."""
        freight = [line(no=None, qty=None, kind="freight")]
        r = run([inv("d1", lines=freight), inv("d2", lines=freight, at="2026-12-11T10:00:00")], [item()], [hist()])
        self.assertEqual(r[0]["sheet"], "A")
        self.assertNotEqual(r[1]["sheet"], "A")

    def test_freight_beside_goods_is_a_gap_and_takes_nothing(self):
        """SPEC step 2 and station 7: 100 goods + 50 freight, 200 received: the freight is a charge, so B; the second
        invoice finds the whole receipt."""
        lines = [line(no=None, qty=None), line("50.00", None, None, "freight")]
        r = run([inv("d1", "150.00", lines), inv("d2", at="2026-12-11T10:00:00")],
                [item(value="200.00", qty="20")], [hist(value="200.00", qty="20")])
        self.assertEqual(sheets(r), "BA")

    def test_lines_that_do_not_add_up_are_looked_at(self):
        """SPEC step 1: lines read 50, net 150: sheet 0, and nothing is taken."""
        r = run([inv("d1", "150.00", [line("50.00", None)]), inv("d2", "150.00", at="2026-12-11T10:00:00")],
                [item(value="200.00", qty="20")], [hist(value="200.00", qty="20")])
        self.assertEqual(sheets(r), "0A")

    def test_receipt_of_one_position_does_not_cover_another_item_basis(self):
        """SPEC 3: receipts are counted item by item. The invoice bills 100 on item 10 (nothing received) and 100 on
        item 20 (200 received); without quantities it must not be ready."""
        r = run([inv(net="200.00", lines=[line(qty=None), line(qty=None, no="20")])],
                [item(), item(no="20", value="200.00", qty="20")], [hist(value="200.00", qty="20", no="20")])
        self.assertNotEqual(r[0]["sheet"], "A")

    def test_line_larger_than_its_item_is_not_covered_by_another_item(self):
        """SPEC 3: room is counted item by item. Item 10 (ordered and received 100) is billed 150 without quantity,
        item 20 (ordered and received 200) is billed 10: item 10 cannot carry 150."""
        r = run([inv(net="160.00", lines=[line("150.00", None), line("10.00", None, "20")])],
                [item(), item(no="20", value="200.00", qty="20")], [hist(), hist(value="200.00", qty="20", no="20")])
        self.assertNotEqual(r[0]["sheet"], "A")

    def test_over_receipt_does_not_cover_another_item_total_basis(self):
        """SPEC 3 and 5: received more than ordered does not raise what the PO can carry. Item 10: ordered 100,
        received 200. Item 20: ordered 100, nothing received. Only 100 can be invoiced, not 200."""
        r = run([inv(net="200.00")], [item(), item(no="20")], [hist(value="200.00", qty="20")])
        self.assertNotEqual(r[0]["sheet"], "A")

    def test_count_parked_also_counts_in_quantity_form(self):
        """SPEC 5, parked: with count_parked_as_invoiced the parked 50 is invoiced value, so room is 50 and an
        invoice of 100 is not ready. The quantity form ignores it."""
        parked = [sap("OTHER", status="parked", po_number="4500000001", net_amount="50.00")]
        r = run([inv(lines=[line()])], [item()], [hist()], parked, count_parked_as_invoiced=True)
        self.assertNotEqual(r[0]["sheet"], "A")

    def test_quantity_form_respects_the_value_room(self):
        """Review brief: a document on A never bills more than the room. Ordered 100, invoiced 90 for 5 units:
        5 units more at 10.00 is 50 against a room of 10."""
        r = run([inv(net="50.00", lines=[line("50.00", "5")])], [item()], [hist(), hist("IR", "90.00", "5")])
        self.assertNotEqual(r[0]["sheet"], "A")

    def test_credit_line_does_not_create_receipt(self):
        """SPEC 5: value and quantity are taken together. A line of -5 units on item 20 takes value 0 but quantity
        -5, so a later invoice for 10 units passes with only 5 received. New text: a negative line makes the lines
        unusable; the net is part of what is available and nothing says which part (sheet 0), so nothing is taken and
        the second invoice misses 5 units (C)."""
        lines = [line(), line("-50.00", "-5", "20")]
        r = run([inv("d1", "50.00", lines), inv("d2", "100.00", [line(no="20")], at="2026-12-11T10:00:00")],
                [item(), item(no="20")], [hist(), hist(value="50.00", qty="5", no="20")])
        self.assertEqual(sheets(r), "0C")

    def test_unknown_vendor_without_gross_is_not_a_silent_duplicate(self):
        """SPEC station 2 compares number and gross for an unknown vendor. With no gross printed nothing can be
        compared, so an invoice already in SAP must not come out as ready."""
        doc = inv(vendor_name="Zeta", vendor_vat=None, gross_amount=None)
        r = run([doc], [item()], [hist()], [sap("INV-d1", net_amount="100.00")])
        self.assertNotEqual(r[0]["sheet"], "A")

    def test_same_invoice_twice_when_only_one_copy_shows_the_vendor(self):
        """SPEC 10: same invoice twice in one run, the second one goes to sheet 2. Here the second copy prints no
        recognisable vendor; both land on A when the receipt covers two."""
        a = inv("d1", invoice_number="F1")
        b = inv("d2", invoice_number="F1", vendor_name="Zeta", vendor_vat=None, at="2026-12-11T10:00:00")
        r = run([a, b], [item(value="200.00", qty="20")], [hist(value="200.00", qty="20")])
        self.assertEqual(sheets(r), "A2")

    # ---- wrong person or reason
    def test_carrier_invoice_larger_than_receipt_is_partly_received(self):
        """SPEC station 6: ordered 1000, received 100, billed 500, all freight lines without position: the receipt is
        missing (C), it is not a price question for purchasing (B)."""
        r = run([inv(net="500.00", lines=[line("500.00", None, None, "freight")])],
                [item(value="1000.00", qty="100")], [hist()])
        self.assertEqual(r[0]["sheet"], "C")

    def test_carrier_invoice_over_a_limit_is_used_up(self):
        """SPEC 10: an invoice larger than what is left of a value limit goes to F, also when it bills freight."""
        r = run([inv(net="150.00", lines=[line("150.00", None, None, "freight")])],
                [item(item_category="limit", qty=None, price=None, gr_required=False)])
        self.assertEqual(r[0]["sheet"], "F")

    def test_missing_receipt_goes_to_the_requisitioner_of_the_missing_item(self):
        """SPEC 6 says "the requisitioner of the first touched item". Ana's item 10 is received, Bob's item 20 is
        not: chasing Ana is chasing the wrong person."""
        r = run([inv(net="200.00", lines=[line(), line(no="20")])],
                [item(), item(no="20", requisitioner="Bob")], [hist()])
        self.assertEqual((r[0]["sheet"], r[0]["who_name"]), ("C", "Bob"))

    def test_free_item_does_not_send_the_invoice_to_used_up(self):
        """A free-of-charge item (ordered value 0) was never used up. SPEC station 5 read literally gives F."""
        r = run([inv(lines=[line(), line("0.00", "1", "20")])],
                [item(), item(no="20", value="0.00", qty="1", price="0.00")],
                [hist(), hist(value="0.00", qty="1", no="20")])
        self.assertEqual(r[0]["sheet"], "A")

    def test_name_with_initials_followed_by_a_single_letter_word(self):
        """SPEC 3, clean name: only letters joined by dots or slashes are glued. "S.A. y Cia" equals "SA y Cia"."""
        self.assertEqual(clean_name("Lopez S.A. y Cia"), clean_name("Lopez SA y Cia"))

    # ---- a sentence or a figure that is not true
    def test_still_to_receive_is_not_more_than_the_order(self):
        """SPEC 6: no sentence may state anything untrue. Ordered 100, received 50, billed 500: 50 is still to be
        received, not 450."""
        r = run([inv(net="500.00")], [item()], [hist(value="50.00", qty="5")])[0]
        self.assertEqual(r["sheet"], "C")
        self.assertLessEqual(D(r["evidence"]["missing_value"]), 50)

    def test_limit_sentence_with_a_discount_line(self):
        """Limit 100, goods 105, discount -10 as surcharge, net 95: the invoice fits; the sentence says that 95 does
        not fit in 100."""
        lines = [line("105.00", None, None), line("-10.00", None, None, "surcharge")]
        r = run([inv(net="95.00", lines=lines)], [item(item_category="limit", qty=None, price=None, gr_required=False)])
        self.assertNotEqual(r[0]["sheet"], "F", r[0]["reason_text"])

    def test_reversed_receipt_is_shown_as_reversed(self):
        """SPEC 6: gr_documents lists every receipt and reversal with its sign."""
        h = [hist(doc="G1"), hist(value="-100.00", qty="-10", doc="G2"), hist(doc="G3")]
        r = run([inv(lines=[line()])], [item()], h)[0]
        self.assertEqual(r["evidence"]["items"][0]["gr_documents"], ["+G1", "-G2", "+G3"])


class SecondRound(unittest.TestCase):
    # ---- a document on A that should not be there
    def test_line_that_names_another_po_is_not_billed_on_this_one(self):
        """SPEC step 3 pairs a line "within the line's po_number when it prints one". The line prints an order that is
        another vendor's (or does not exist); basis single_item then bills it on the only item left. SPEC section 5:
        A means the facts prove it."""
        for others in ([], [item(po="4500000009", vendor_id="V9")]):
            doc = inv(lines=[line(no=None, po_number="4500000009")], po_numbers=["4500000001", "4500000009"])
            self.assertNotEqual(sheets(run([doc], [item(), *others], [hist()])), "A")

    def test_quantity_form_does_not_net_prices_across_items(self):
        """SPEC: figures are never netted across items. Item 10 is billed 150 for 10 units ordered at 10.00, item 20
        is billed 50 for 10 units at 10.00: 50 too much on one hides 50 too little on the other."""
        r = run([inv(net="200.00", lines=[line("150.00"), line("50.00", no="20")])],
                [item(), item(no="20")], [hist(), hist(no="20")])
        self.assertNotEqual(sheets(r), "A")

    def test_freight_is_not_hidden_by_a_price_below_the_order(self):
        """Goods 90 (10 units ordered at 10.00) + freight 10, net 100: the charge is accepted on A without a word,
        while the same freight beside goods at the ordered price goes to B."""
        r = run([inv(lines=[line("90.00"), line("10.00", None, None, "freight")])], [item()], [hist()])
        self.assertNotEqual(sheets(r), "A")

    def test_totals_do_not_hide_a_price_that_is_on_no_item(self):
        """Everything is received, the invoice bills 5 units at 20.00 and every item costs 10.00. On totals 100 fits
        in 200. A means "can be posted without looking"."""
        r = run([inv(lines=[line("100.00", "5", None, unit_price="20.00")])], [item(), item(no="20")],
                [hist(), hist(no="20")])
        self.assertNotEqual(sheets(r), "A")

    def test_value_form_does_not_hide_a_printed_price(self):
        """The same with the position printed, when one receipt has no quantity: 5 units at 20.00, ordered at 10.00."""
        r = run([inv(lines=[line("100.00", "5", unit_price="20.00")])], [item()], [hist(qty=None)])
        self.assertNotEqual(sheets(r), "A")

    def test_an_earlier_free_line_does_not_switch_off_the_quantity_check(self):
        """d2 bills 5 units at 20.00, ordered at 10.00: B when it comes alone. When d1 bills a free item in value form
        first, Item.take finds no price, marks the free item's quantities as unknown, and d2 falls to values: A.
        SPEC gives a taken value no effect on whether the history quantities are known."""
        items = [item(value="200.00", qty="20"), item(no="20", value="0.00", qty="5", price="0.00")]
        history = [hist(value="200.00", qty="20"), hist(value="0.00", qty="5", no="20")]
        d1 = inv("d1", "50.00", [line("50.00", "5", unit="KG"), line("0.00", "1", "20")])
        d2 = inv("d2", "100.00", [line("100.00", "5"), line("0.00", "1", "20")], at="2026-12-11T10:00:00")
        self.assertEqual(sheets(run([d2], items, history)), "B")
        self.assertEqual(sheets(run([d1, d2], items, history)), "AB")

    def test_price_does_not_win_when_the_text_names_other_items(self):
        """SPEC step 3: price and text must not point at different items. The text is that of items 10 and 30, the
        price that of item 20, a pump. The rule only looks when the text names exactly one item."""
        items = [item(price="12.00", value="120.00", item_text="nuts"), item(no="20", item_text="pump"),
                 item(no="30", price="13.00", value="130.00", item_text="nuts")]
        r = run([inv(lines=[line(no=None, text="nuts", unit_price="10.00")])], items, [hist(no="20")])
        self.assertNotEqual(sheets(r), "A")

    def test_possible_duplicate_without_amounts_is_not_ready(self):
        """SPEC station 2: unknown vendor, SAP holds the same number but no amount to compare. Nothing proves that the
        invoice is new; it lands on A without a word."""
        doc = inv(vendor_name="Zeta", vendor_vat=None)
        self.assertNotEqual(sheets(run([doc], [item()], [hist()], [sap("INV-d1", gross=None)])), "A")

    def test_unknown_vendor_is_not_ready(self):
        """SPEC: A means "can be posted without looking", yet the note on this row says "not checked that the PO is
        theirs". Section 4 lets an unknown vendor through: the two texts contradict each other."""
        self.assertNotEqual(sheets(run([inv(vendor_name="Zeta", vendor_vat=None)], [item()], [hist()])), "A")

    def test_unknown_account_of_an_unknown_vendor_is_not_ready(self):
        """SPEC station 7: an invoice that asks to be paid into an unknown account must never be posted without
        looking. The check needs a known vendor: when neither the supplier nor the account is recognised, the more
        suspicious case, nothing is checked and it lands on A."""
        v = [dict(VENDORS[0], bank_accounts=["ES1122"])]
        known = inv(vendor_iban="XX99")
        unknown = inv(vendor_iban="XX99", vendor_name="Zeta", vendor_vat=None)
        self.assertEqual(sheets(run([known], [item()], [hist()], vendors=v)), "0")
        self.assertNotEqual(sheets(run([unknown], [item()], [hist()], vendors=v)), "A")

    # ---- wrong person or reason
    def test_freight_item_of_the_order_takes_the_freight_line(self):
        """The order has its own transport item, received; the invoice bills it without printing the position. The
        text names that item, but charges are set apart before pairing, so purchasing gets a false gap (B)."""
        lines = [line(), line("50.00", None, None, "freight", text="transport")]
        r = run([inv(net="150.00", lines=lines)],
                [item(), item(no="20", value="50.00", qty="1", price="50.00", item_text="transport")],
                [hist(), hist(value="50.00", qty="1", no="20")])
        self.assertEqual(sheets(r), "A")

    def test_line_without_amount_does_not_spoil_the_pairing(self):
        """SPEC step 1 and 2 speak of lines with an amount. "1 pallet" without amount sends a received and fully
        identified item to C, because item 20 (not billed) is not received."""
        r = run([inv(lines=[line(), line(None, "1", None, text="pallet")])], [item(), item(no="20")], [hist()])
        self.assertEqual(sheets(r), "A")


class ThirdRound(unittest.TestCase):
    """Findings against the text of 04:05 and the core of 04:07."""
    # ---- a document on A that should not be there
    def test_printed_vat_of_somebody_else_is_not_ignored(self):
        """SPEC section 5: the supplier must be known. The printed VAT number is on no record, so the vendor is taken
        from the name, or only from the first word of the name and the printed PO. The contradiction is not even in
        the notes. A clerk would look."""
        for name in ("Acme Foods", "Acme Transport"):
            with self.subTest(name=name):
                self.assertNotEqual(sheets(run([inv(vendor_vat="ES999", vendor_name=name)], [item()], [hist()])), "A")

    def test_account_without_any_record_is_not_ready(self):
        """SPEC, last check 4: "an invoice that asks to be paid into an unknown account is the one thing that must
        never be posted without looking". With no account on record (no_record) every account is unknown."""
        self.assertNotEqual(sheets(run([inv(vendor_iban="XX99")], [item()], [hist()])), "A")

    def test_receipt_claimed_by_a_parked_invoice_is_not_ready(self):
        """Ordered and received 100, and SAP holds a parked invoice of 100 on this PO. The tables show that both
        cannot be posted; only the evidence says so. The switch counts parked invoices but is off by default."""
        parked = [sap("OTHER", status="parked", po_number="4500000001", net_amount="100.00")]
        self.assertNotEqual(sheets(run([inv(lines=[line()])], [item()], [hist()], parked)), "A")

    def test_same_number_and_amount_under_another_vendor_id_is_not_ready(self):
        """Same clean reference, same gross, booked under a second vendor number: a common double payment. SPEC only
        lists such rows (possible_duplicates) when the vendor is unknown."""
        self.assertNotEqual(sheets(run([inv()], [item()], [hist()], [sap("INV-d1", vendor_id="V2")])), "A")

    def test_price_that_follows_from_amount_and_quantity_counts(self):
        """5 units for 100, ordered at 10.00: the price is 20.00 although no unit price is printed. It is lost in the
        value form (a receipt without quantity) and always for a line of kind other, whose quantity never counts."""
        for ln, receipt in ((line("100.00", "5"), hist(qty=None)), (line("100.00", "5", kind="other"), hist())):
            with self.subTest(kind=ln["kind"]):
                self.assertNotEqual(sheets(run([inv(lines=[ln])], [item()], [receipt])), "A")

    def test_discount_line_does_not_hide_a_printed_price(self):
        """5 units at 22.00 minus a discount of 10: 20.00 a unit, ordered at 10.00. A negative line makes the core
        forget all lines, printed prices included."""
        lines = [line("110.00", "5", unit_price="22.00"), line("-10.00", None, None, "other")]
        self.assertNotEqual(sheets(run([inv(lines=lines)], [item()], [hist()])), "A")

    def test_position_against_text_and_price(self):
        """The line prints position 10 (perhaps its own line number) but the text and the price of item 20. SPEC step 2
        lets price and text contradict each other, never the position."""
        items = [item(price="15.00", value="150.00", item_text="pump"),
                 item(no="20", price="12.00", value="120.00", item_text="nuts")]
        r = run([inv(net="60.00", lines=[line("60.00", "4", text="nuts", unit_price="12.00")])], items,
                [hist(value="150.00")])
        self.assertNotEqual(sheets(r), "A")

    def test_freight_beside_a_line_of_kind_other_is_a_charge(self):
        """The surcharge rule counts every other core line, the freight rule only goods and service: 66 (kind other)
        + 9 freight under the same position is accepted on A."""
        lines = [line("66.00", "2", kind="other"), line("9.00", None, "10", "freight")]
        r = run([inv(net="75.00", lines=lines)], [item(price="33.00", value="99.00", qty="3")],
                [hist(value="99.00", qty="3")])
        self.assertNotEqual(sheets(r), "A")

    def test_freight_under_a_goods_position_does_not_use_the_goods_receipt(self):
        """Goods on position 20; 9.00 freight printed under position 10, a pump that is received and not billed. SPEC
        step 3 takes position 10 for "the order's own transport item", so the freight eats the pump's receipt."""
        lines = [line(no="20"), line("9.00", None, "10", "freight")]
        r = run([inv(net="109.00", lines=lines)], [item(item_text="pump"), item(no="20")], [hist(), hist(no="20")])
        self.assertNotEqual(sheets(r), "A")

    def test_unsure_tax_is_unsure_net(self):
        """No net printed: it is gross minus tax, and the reader is unsure of the tax. tax_amount is not a key field."""
        doc = inv(net=None, gross_amount="121.00", tax_amount="21.00", unsure_fields=["tax_amount"])
        self.assertNotEqual(sheets(run([doc], [item()], [hist()])), "A")

    def test_possible_duplicate_without_gross_compares_the_net(self):
        """Station 2 falls back to the net when a gross is missing; last check 3 does not, and says nothing."""
        doc = inv(invoice_date="2026-12-01", gross_amount=None)
        r = run([doc], [item()], [hist()], [sap("X", invoice_date="2026-12-01", net_amount="100.00")])
        self.assertNotEqual(sheets(r), "A")

    # ---- wrong reason
    def test_prefix_needs_more_than_the_number(self):
        """SAP holds CO1234 of 2024 for 999.00; invoice 1234 of today for 100.00 is told "already in SAP" and may never
        be paid. A prefixed match should also need the amount or the date."""
        r = run([inv(invoice_number="1234", invoice_date="2026-12-01")], [item()], [hist()],
                [sap("CO1234", gross="999.00", invoice_date="2024-01-01")])
        self.assertNotEqual(sheets(r), "2")

    def test_national_account_number_inside_the_iban_is_the_same_account(self):
        """The record holds the IBAN, the invoice prints the national number that ends it: no difference."""
        v = [dict(VENDORS[0], bank_accounts=["ES9121000418450200051332"])]
        r = run([inv(vendor_iban="2100 0418 4502 0005 1332")], [item()], [hist()], vendors=v)
        self.assertEqual(sheets(r), "A")


class FourthRound(unittest.TestCase):
    """Findings against the text of 04:23."""
    def test_line_whose_text_names_a_deleted_item(self):
        """Step 2 pairs among active items only. The line's text is that of item 20, deleted; the core bills it on
        item 10, the only one left. With the position printed the same invoice goes to E."""
        items = [item(item_text="bolts"), item(no="20", item_text="pump", deleted=True)]
        r = run([inv(net="60.00", lines=[line("60.00", None, None, text="pump")])], items, [hist()])
        self.assertNotEqual(sheets(r), "A")

    def test_transport_item_named_by_position_and_price(self):
        """The order has its own transport item. The freight line prints its position AND its price; because the
        position is found first, step 3 calls it a charge: false gap for purchasing. Without the position it is A."""
        items = [item(), item(no="20", value="50.00", qty="1", price="50.00")]
        history = [hist(), hist(value="50.00", qty="1", no="20")]
        for no in (None, "20"):
            with self.subTest(position=no):
                lines = [line(), line("50.00", "1", no, "freight", unit_price="50.00")]
                self.assertEqual(sheets(run([inv(net="150.00", lines=lines)], items, history)), "A")

    def test_value_limit_carries_the_whole_net(self):
        """SPEC station 5: N, "the whole net: a limit has to carry everything the invoice bills", against the room of a
        limit item. Limit 100.00, services 95.00 + surcharge 10.00 = 105.00: F. (The core once subtracted the charges
        first and said B.)"""
        lines = [line("95.00", None), line("10.00", None, None, "surcharge")]
        limit = item(item_category="limit", qty=None, price=None, gr_required=False)
        self.assertEqual(sheets(run([inv(net="105.00", lines=lines)], [limit])), "F")

    @unittest.expectedFailure
    def test_list_price_and_discount_that_give_the_order_price(self):
        """KNOWN LIMIT, accepted in SPEC section 10 and to be counted on real data; not a fault to repair here.
        Ordered at 10.00 net. The invoice prints 10 x 12.00 and a discount of 20.00: exactly 100.00, correct, and yet
        it goes to B, because a discount never offsets a gap. If this test ever passes, the limit is gone: remove the
        mark and the row in SPEC section 10."""
        lines = [line("120.00", unit_price="12.00"), line("-20.00", None, None, "other")]
        self.assertEqual(sheets(run([inv(lines=lines)], [item()], [hist()])), "A")

    def test_discount_line_that_prints_quantity_one(self):
        """"Discount, 1, -10.00" is a discount, not returned goods; SPEC step 1 calls it a credit note (sheet 0)."""
        lines = [line(), line("-10.00", "1", None, "other")]
        self.assertEqual(sheets(run([inv(net="90.00", lines=lines)], [item()], [hist()])), "A")

    def test_vat_number_with_and_without_country(self):
        """Printed ES1, recorded 1 (or the reverse) is the same number; the last check calls the vendor unknown."""
        self.assertEqual(sheets(run([inv(vendor_vat="1")], [item()], [hist()])), "A")


class Holds(unittest.TestCase):
    def test_one_cent(self):
        for net, sheet in (("100.01", "A"), ("100.02", "B")):
            for lines in ([], [line(net)]):
                self.assertEqual(sheets(run([inv(net=net, lines=lines)], [item()], [hist()])), sheet)

    def test_equal_arrival_uses_doc_id_and_missing_date_is_last(self):
        self.assertEqual(sheets(run([inv("b"), inv("a")], [item()], [hist()])), "FA")
        self.assertEqual(sheets(run([inv("a", at=None), inv("b")], [item()], [hist()])), "FA")

    def test_time_zones_are_compared_as_moments(self):
        docs = [inv("a", at="2026-12-10T10:00:00Z"), inv("b", at="2026-12-10T11:30:00+02:00")]
        self.assertEqual(sheets(run(docs, [item()], [hist()])), "FA")

    def test_duplicates_by_kind_and_status(self):
        for status in ("posted", "paid", "parked", "blocked", "reversed", "returned"):
            for flag in (None, False, True):
                r = run([inv(lines=[line()])], [item()], [hist()], [sap("inv/D1", status=status, is_credit_note=flag)])
                dup = status not in ("reversed", "returned") and flag is not True
                self.assertEqual(r[0]["sheet"], "2" if dup else "A", (status, flag))

    def test_currencies(self):
        items = [item(), item(po="4500000002", currency="USD")]
        both = ["4500000001", "4500000002"]
        for cur in ("EUR", "USD", None):
            self.assertEqual(sheets(run([inv(currency=cur, po_numbers=both)], items, [hist()])), "0")
        self.assertEqual(sheets(run([inv(currency=None)], items, [hist()])), "0")
        self.assertEqual(sheets(run([inv(currency=None)], items, [hist()], missing_currency_blocks_a=False)), "A")

    def test_deleted_and_blocked(self):
        items = [item(deleted=True), item(no="20")]
        self.assertEqual(sheets(run([inv(lines=[line()])], items, [hist()])), "E")
        self.assertEqual(sheets(run([inv()], items, [hist()])), "D")
        self.assertEqual(sheets(run([inv()], [item(deleted=True), item(no="20", blocked=True)], [hist()])), "E")

    def test_files_that_disagree(self):
        for language in ("es", "en"):
            r = run([inv(conflicting_fields=["net_amount", "lines", "a_field_nobody_knows"])], [item()], [hist()],
                    language=language)
            self.assertEqual((r[0]["sheet"], r[0]["station"], r[0]["reason_code"]), ("0", 1, "files_disagree"))
            self.assertEqual(validate_table("results", r), [])

    def test_bank_account_check(self):
        for record, printed, expected in ((["ES11 22"], "es-11.22", "match"), (["ES11 22"], "ES1123", "differs"),
                                          (["ES11 22"], None, "not_printed"), ([], "ES1122", "no_record")):
            v = [dict(VENDORS[0], bank_accounts=record)]
            r = run([inv(vendor_iban=printed)], [item()], [hist()], vendors=v)[0]
            self.assertEqual((r["sheet"], r["evidence"]["bank_account_check"]),
                             ("0" if expected in ("differs", "no_record") else "A", expected))
            r = run([inv(vendor_iban=printed)], [item()], [hist()], vendors=v, bank_mismatch_blocks_a=False)[0]
            self.assertEqual(r["sheet"], "A")

    def test_blocked_by_its_account_takes_nothing_and_still_counts_as_first_copy(self):
        """SPEC station 7 and station 2 (first_sheet)."""
        v = [dict(VENDORS[0], bank_accounts=["ES1122"])]
        docs = [inv("d1", vendor_iban="XX99", invoice_number="F1"), inv("d2", at="2026-12-11T10:00:00"),
                inv("d3", invoice_number="F1", at="2026-12-12T10:00:00")]
        r = run(docs, [item()], [hist()], vendors=v)
        self.assertEqual((sheets(r), r[2]["evidence"]["first_sheet"]), ("0A2", "0"))

    def test_unit_codes(self):
        for unit, sheet in (("H87", "B"), ("ea", "B"), ("KG", "A"), ("BX", "A")):
            doc = inv(lines=[line("100.00", "5", unit=unit)])  # 5 units at 20.00: only quantities show the price
            self.assertEqual(sheets(run([doc], [item()], [hist()])), sheet, unit)

    def test_null_in_every_nullable_position(self):
        """No crash and a valid result with any single nullable field empty, in every table."""
        base = dict(invoices=[inv(lines=[line(unit="EA", unit_price="10.00", po_number="4500000001")])],
                    po_items=[item()], po_history=[hist(), hist("IR", "10.00", "1")],
                    sap_invoices=[sap("X", status="parked", po_number="4500000001"), sap("INV-d1", status="returned")],
                    vendors=VENDORS)
        spec = json.loads((Path(__file__).parents[1] / "contracts" / "tables.json").read_text("utf-8"))
        for name in base:
            for f in spec[name]["fields"]:
                targets = [(f["name"], None)] if f.get("null") else []
                targets += [(f["name"], s["name"]) for s in f.get("fields", []) if s.get("null")]
                for top, sub in targets:
                    t = copy.deepcopy(base)
                    for row in t[name]:
                        for place in (row[top] if sub else [row]):
                            place[sub or top] = None
                    for parked in (False, True):
                        with self.subTest(table=name, field=top, sub=sub, parked=parked):
                            r = classify(t, {**CFG, "count_parked_as_invoiced": parked})
                            self.assertEqual(validate_table("results", r), [])


# ------------------------------------------------------------------ random scenarios

def scenario(rng, hard=False):
    """1-2 POs, 1-3 items each, history at PO price, 1-5 invoices.

    hard=False leaves out what the Findings already show: over-receipts, unpaired charges, lines that do not add up
    to the net and positions without quantity. hard=True puts them in."""
    items, history = [], []
    pos = ["4500000001", "4500000002"][:rng.choice((1, 1, 2))]
    for po in pos:
        for no in ("10", "20", "30")[:rng.choice((1, 1, 2, 3))]:
            q, p = rng.randint(1, 20), rng.randint(1, 50)
            limit = rng.random() < .12
            items.append(item(po, no, f"{q * p}.00", None if limit else str(q), None if limit else f"{p}.00",
                              item_category="limit" if limit else "standard", gr_required=rng.random() < .8,
                              deleted=rng.random() < .06, blocked=rng.random() < .06,
                              requisitioner=rng.choice(("Ana", None))))
            got = rng.choice((0, q, q, rng.randint(0, q), q + 3 if hard else q))
            done = rng.choice((0, 0, rng.randint(0, q)))
            for event, n in (("GR", got), ("IR", done)):
                if n:
                    known = rng.random() < .93
                    history.append(hist(event, f"{n * p}.00", str(n) if known else None, po, no,
                                        f"{event}{len(history)}"))
    docs = []
    for i in range(rng.randint(1, 5)):
        prints = rng.sample(pos, rng.randint(1, len(pos)))
        pool = [x for x in items if x["po_number"] in prints]
        lines = []
        place = hard or rng.random() < .7
        for x in rng.sample(pool, rng.randint(1, len(pool))):
            q, p = int(x["quantity"] or 5), int(D(x["net_price"] or 7))
            n = rng.choice((q, rng.randint(1, q), q + 1))
            amount = n * p + rng.choice((0, 0, 0, -1, 2))
            quantity = str(n) if (rng.random() < .8 or (place and not hard)) else None
            lines.append(line(f"{max(amount, 1)}.00", quantity, x["po_item"] if place else None,
                              unit=rng.choice((None, "ea", "KG" if hard else "EA")),
                              po_number=x["po_number"] if rng.random() < .8 else None))
        if hard and rng.random() < .3:
            lines.append(line("9.00", None, None, rng.choice(("freight", "surcharge"))))
        net = sum(D(ln["amount"]) for ln in lines) + (rng.choice((0, 0, 30)) if hard else 0)
        if rng.random() < .2:
            lines = []
        docs.append(inv(f"d{i}", f"{net}", lines, f"2026-12-{10 + i}T10:00:00", po_numbers=prints))
    return dict(invoices=docs, po_items=items, po_history=history, sap_invoices=[], vendors=VENDORS)


def oracle(t, parked_on=False):
    """Stations 4-7 written from SPEC.md before the rebuilt core was opened. Returns [(sheet, basis, form)].

    Rewritten for the text of 04:05, then 04:23, then 04:33. Corrected against the text after comparing: on
    totals "no gap without the earlier invoice" also holds when the lines would only be unmatched, and with a single
    item every goods line counts as being on that item.

    Own readings where the text leaves a choice: a position printed without PO number must be active on exactly one
    valid PO; an item with no goods or service line has no known IQ; unit prices are compared exactly."""
    hist_of, taken = {}, {}
    for h in t["po_history"]:
        hist_of.setdefault((h["po_number"], h["po_item"]), []).append(h)
    rows = {(x["po_number"], x["po_item"]): x for x in t["po_items"]}
    out = []

    def num(v):
        return None if v is None else D(v)

    def figures(keys, po_list, with_taken=True):
        """key -> room, rni, available, open_qty, rnq, known; including takes and parked."""
        fig = {}
        for k in keys:
            x, hs = rows[k], hist_of.get(k, [])
            f = dict(x=x, ordered=D(x["net_value"]), price=num(x["net_price"]), oq=num(x["quantity"]))
            f["inv"] = sum((D(h["value"]) for h in hs if h["event"] == "IR"), D(0))
            f["rec"] = sum((D(h["value"]) for h in hs if h["event"] != "IR"), D(0))
            f["iq"] = sum((D(h["quantity"] or 0) for h in hs if h["event"] == "IR"), D(0))
            f["rq"] = sum((D(h["quantity"] or 0) for h in hs if h["event"] != "IR"), D(0))
            f["known"] = all(h["quantity"] is not None for h in hs)
            f["free"] = f["ordered"] == 0
            if with_taken:
                for v, q in taken.get(k, []):
                    f["inv"] += v
                    if q is None:
                        f["known"] = False
                    else:
                        f["iq"] += q
            fig[k] = f
        if parked_on:
            for po in po_list:
                amount = sum((D(s["net_amount"] or s["gross_amount"] or 0) for s in t["sap_invoices"]
                              if s["status"] == "parked" and s["po_number"] == po and not s["is_credit_note"]), D(0))
                mine = [f for k, f in fig.items() if k[0] == po]
                rooms = [max(f["ordered"] - f["inv"], D(0)) for f in mine]
                if sum(rooms) > 0:
                    for f, r in zip(mine, rooms):
                        f["inv"] += amount * r / sum(rooms)
        for f in fig.values():
            f["room"] = max(f["ordered"] - f["inv"], D(0))
            f["rni"] = max(f["rec"] - f["inv"], D(0)) if f["x"]["gr_required"] else f["room"]
            f["avail"] = min(f["rni"], f["room"])
            f["open"] = max((f["oq"] or D(0)) - f["iq"], D(0))
            f["rnq"] = max(f["rq"] - f["iq"], D(0)) if f["x"]["gr_required"] else f["open"]
        return fig

    def judge(d):
        N, printed = D(d["net_amount"]), d["po_numbers"]
        live = [k for p in printed for k in sorted(rows) if k[0] == p
                and not rows[k]["deleted"] and not rows[k]["blocked"]]
        if any(all(k[0] != p for k in live) for p in printed):
            return "E", None, None
        for ln in d["lines"]:
            hits = [(p, ln["po_item"]) for p in printed if ln["po_number"] in (None, p) and (p, ln["po_item"]) in rows]
            if hits and not any(h in live for h in hits):
                return "E", None, None
        def words(text):
            return (text or "").strip().lower()

        for ln in d["lines"]:  # a text that only a deleted or blocked item of the printed POs has
            named = [k for k in rows if k[0] in printed and words(ln["text"])
                     and words(rows[k]["item_text"]) == words(ln["text"])]
            if named and not any(k in live for k in named):
                return "E", None, None
        # step 1
        lines = [ln for ln in d["lines"] if ln["amount"] is not None]
        if lines and abs(sum(D(ln["amount"]) for ln in lines) - N) > CENT:
            return "0", None, None
        if any(D(ln["amount"]) < 0 and (ln["po_item"] or ln["kind"] in ("goods", "service")) for ln in lines):
            return "0", None, None
        N -= sum((D(ln["amount"]) for ln in lines if D(ln["amount"]) < 0), D(0))  # what the positive lines bill
        lines = [ln for ln in lines if D(ln["amount"]) >= 0]

        def unit_price(ln):
            if ln["unit_price"] is not None or not D(ln["quantity"] or 0):
                return num(ln["unit_price"])
            return D(ln["amount"]) / D(ln["quantity"])

        def same_unit(ln, k):
            return (ln["unit"] or "EA").upper() == rows[k]["unit"].upper()

        # step 2
        def pair(ln):
            inside = [k for k in live if ln["po_number"] in (None, k[0])]
            here = [k for k in inside if ln["po_item"] and k[1] == ln["po_item"]]
            pool = here if len(here) > 1 else inside
            price = [k for k in pool if None not in (unit_price(ln), rows[k]["net_price"])
                     and unit_price(ln) == D(rows[k]["net_price"])]
            price = price if len(price) == 1 and same_unit(ln, price[0]) else []
            text = [k for k in pool if words(ln["text"]) and words(ln["text"]) == words(rows[k]["item_text"])]
            if len(here) == 1:
                return None if price and price == text != here else here[0], "position"
            if price:
                return price[0] if not text or price[0] in text else None, "price"
            return text[0] if len(text) == 1 else None, "text"

        # step 3
        found_by = [pair(ln) for ln in lines]
        paired = [(k, ln) for (k, _), ln in zip(found_by, lines)]
        own = {id(ln) for (k, how), ln in zip(found_by, lines) if k and how != "position"}  # by price or by text
        positive = [ln for ln in lines if D(ln["amount"]) > 0]
        carrier = d["freight"] == "carrier_invoice" or all(ln["kind"] in ("freight", "surcharge") for ln in positive)
        goods_on = {k or live[0] for k, ln in paired if (k or len(live) == 1)
                    and ln["kind"] not in ("freight", "surcharge")}
        plain = [(k, ln) for k, ln in paired if ln["kind"] not in ("freight", "surcharge")
                 or ln["kind"] == "freight" and (carrier or id(ln) in own and k not in goods_on)]
        core_on = {k or live[0] for k, _ in plain if k or len(live) == 1}
        pairs = [(k, ln) for k, ln in paired if any(ln is c for _, c in plain)
                 or ln["kind"] == "surcharge" and (len(positive) == 1 or id(ln) in own and k not in core_on)]
        charges = sum((D(ln["amount"]) for _, ln in paired if not any(ln is c for _, c in pairs)), D(0))
        n_core = N - charges
        if pairs and all(k for k, _ in pairs):
            basis, touched = "item", list(dict.fromkeys(k for k, _ in pairs))
        elif len(live) == 1:
            basis, touched, pairs = "single_item", live, [(live[0], ln) for _, ln in pairs]
        else:
            basis, touched = "total", live
        fig = figures(live, printed)
        need, IQ = {}, {}
        for k in touched:
            mine = [ln for kk, ln in pairs if kk == k]
            need[k] = n_core if basis == "single_item" else sum((D(ln["amount"]) for ln in mine), D(0))
            counted = [ln for ln in mine if ln["kind"] not in ("freight", "surcharge")]
            IQ[k] = (sum(D(ln["quantity"]) for ln in counted)
                     if counted and all(ln["quantity"] is not None for ln in counted) else None)
        # step 4
        parked_here = parked_on and any(x["status"] == "parked" and x["po_number"] in printed and not x["is_credit_note"]
                                        for x in t["sap_invoices"])
        byq = (basis != "total" and not parked_here
               and all(fig[k]["x"]["item_category"] != "limit" and fig[k]["price"] is not None
                       and fig[k]["known"] and IQ[k] is not None for k in touched)
               and all(same_unit(ln, k) for k, ln in pairs))
        form, T = "quantity" if byq else "value", [fig[k] for k in touched]
        ROOM, AV = sum(f["room"] for f in T), sum(f["avail"] for f in T)
        # station 5
        if byq:
            if any(IQ[k] > fig[k]["open"] or IQ[k] * fig[k]["price"] > fig[k]["room"] + CENT for k in touched):
                return "F", basis, form
        elif basis != "total":
            if any(f["room"] <= CENT and not f["free"] for f in T):
                return "F", basis, form
        elif ROOM <= CENT:
            return "F", basis, form
        if all(f["x"]["item_category"] == "limit" for f in T) and D(d["net_amount"]) > ROOM + CENT:
            return "F", basis, form
        # station 6
        gr = [k for k in touched if fig[k]["x"]["gr_required"]]
        U = sum(fig[k]["room"] - fig[k]["avail"] for k in gr)
        if byq:
            if any(fig[k]["rnq"] < IQ[k] for k in gr):
                return ("D" if sum(fig[k]["rnq"] for k in gr) == 0 else "C"), basis, form
        elif basis != "total":
            gr = [k for k in gr if not fig[k]["free"]]
            open_ = [k for k in gr if fig[k]["rni"] + CENT < need[k]]
            if open_:
                if sum(fig[k]["rni"] for k in gr) <= CENT:
                    return "D", basis, form
                if any(fig[k]["rni"] < fig[k]["room"] - CENT for k in open_):
                    return "C", basis, form
        else:
            R = sum(f["rni"] for f in T)
            if R <= CENT:
                return "D", basis, form
            if n_core > R + CENT and U > CENT:
                return "C", basis, form

        # station 7
        def gap(fg):
            """The gap; None when nothing can be said."""
            if basis == "total":
                av = sum(fg[k]["avail"] for k in touched)
                if n_core > av + CENT:
                    return N - av
                return charges if abs(n_core - av) <= CENT and U <= CENT else None
            out_ = charges
            for k in touched:
                excess = D(0)
                for kk, ln in pairs:
                    if kk == k and None not in (unit_price(ln), fg[k]["price"]) and same_unit(ln, k):
                        over = unit_price(ln) - fg[k]["price"]
                        if over > 0:
                            excess += over * (D(ln["quantity"]) if ln["quantity"] is not None else 10 ** 9)
                fits_ = (IQ[k] * fg[k]["price"]).quantize(CENT, ROUND_HALF_UP) if byq else fg[k]["avail"]
                out_ += max(need[k] - fits_, excess.quantize(CENT, ROUND_HALF_UP), D(0))
            return out_

        g = gap(fig)
        if g is None:
            return "0", basis, form
        if g > CENT:
            untaken = gap(figures(live, printed, False))
            fits = basis == "total" and untaken is None or untaken is not None and untaken <= CENT
            return ("F" if any(taken.get(k) for k in touched) and fits else "B"), basis, form
        for po in set() if parked_on else {k[0] for k in touched}:  # last check: a parked invoice claims the order
            claims = [D(x["net_amount"] or x["gross_amount"]) for x in t["sap_invoices"]
                      if x["status"] == "parked" and x["po_number"] == po and not x["is_credit_note"]]
            takes = sum(fig[k]["avail"] if basis == "total" else need[k] for k in touched if k[0] == po)
            if claims and takes + sum(claims) > sum(f["avail"] for k, f in fig.items() if k[0] == po) + CENT:
                return "0", basis, form
        for k in touched:
            v = fig[k]["avail"] if basis == "total" else N if basis == "single_item" else need[k]
            q = IQ[k] if byq else v / fig[k]["price"] if fig[k]["price"] else None
            if v or q:  # 0.00 on a free item takes nothing
                taken.setdefault(k, []).append((v, q))
        return "A", basis, form

    for i in sorted(range(len(t["invoices"])), key=lambda i: (t["invoices"][i]["received_at"], t["invoices"][i]["doc_id"])):
        out.append((i, judge(t["invoices"][i])))
    return [r for _, r in sorted(out)]


def scenario2(rng):
    """1-2 POs of 1-4 items with equal, nearly equal and free prices; 1-5 invoices of every kind the text names.

    reader_notes carries the truth the core does not use: [how lines are identified, nothing else billed, what is billed]"""
    items, history, parked = [], [], []
    pos = ["4500000001", "4500000002"][:rng.choice((1, 1, 1, 2))]
    for po in pos:
        for no in ("10", "20", "30", "40")[:rng.choice((1, 1, 2, 2, 3, 4))]:
            q, p = rng.randint(1, 12), D(rng.choice(("5.00", "10.00", "10.01", "12.50", "20.00", "33.00", "47.00")))
            kind = rng.random()
            limit = kind < .08
            if .08 <= kind < .14:
                p = D("0.00")
            it = item(po, no, f"{q * p:.2f}" if not limit else "300.00", None if limit else str(q),
                      None if limit else str(p), item_category="limit" if limit else "standard",
                      gr_required=rng.random() < .8, deleted=rng.random() < .04, blocked=rng.random() < .03,
                      item_text=rng.choice(("bolts", "nuts", "pump", None)), requisitioner=rng.choice(("Ana", "Bob", None)))
            items.append(it)
            p = p if not limit else D("30.00")
            got, done = rng.choice((0, q, q, q, rng.randint(0, q), q + 2)), rng.choice((0, 0, 0, rng.randint(0, q)))
            for event, n in (("GR", got), ("IR", done)):
                if n:
                    value = n * p + (rng.choice((0, 0, 3)) if event == "IR" else 0)
                    history.append(hist(event, f"{value:.2f}", str(n) if rng.random() < .93 else None, po, no,
                                        f"{event}{len(history)}"))
        if rng.random() < .2:
            parked.append(sap(f"PK{po}", "60.00", status="parked", po_number=po, net_amount="50.00"))
    docs = []
    for i in range(rng.randint(1, 5)):
        prints = rng.sample(pos, rng.randint(1, len(pos)))
        pool = [x for x in items if x["po_number"] in prints]
        style = rng.choice(("position", "position", "price", "text", "mixed", "bare"))
        carrier, lines, truth = rng.random() < .1, [], []
        for x in rng.sample(pool, rng.randint(1, len(pool))):
            n = rng.randint(1, int(x["quantity"] or 5)) if rng.random() < .6 else int(x["quantity"] or 5)
            n += rng.random() < .05
            p = D(x["net_price"] or "30.00") + rng.choice((0, 0, 0, 0, D("0.01"), D("-0.01"), 2))
            p = max(p, D(0))
            truth.append([x["po_number"], x["po_item"], n, f"{n * p:.2f}"])
            how = rng.choice(("position", "price", "text", "bare")) if style == "mixed" else style
            lines.append(line(f"{n * p:.2f}", str(n) if rng.random() < .85 else None,
                              x["po_item"] if how == "position" else None,
                              "freight" if carrier else rng.choice(("goods", "goods", "goods", "service", "other")),
                              unit_price=f"{p}" if how == "price" or rng.random() < .3 else None,
                              text=(x["item_text"] or "thing") if how == "text" or rng.random() < .3 else "row",
                              unit=rng.choice((None, "ea", "EA", "KG") if rng.random() < .3 else (None, "EA")),
                              po_number=x["po_number"] if rng.random() < .7 else None))
        if rng.random() < .15:
            lines.append(line("9.00", None, rng.choice((None, pool[0]["po_item"])),
                              rng.choice(("freight", "surcharge"))))
        if rng.random() < .05:
            lines.append(line("-4.00", None, None, "other"))
        net = sum((D(ln["amount"]) for ln in lines), D(0)) + rng.choice((0,) * 12 + (15,))
        clean = 0 < net == sum((D(b[3]) for b in truth), D(0))
        if rng.random() < .15:
            lines = []
        docs.append(inv(f"d{i}", f"{max(net, D(1)):.2f}", lines, f"2026-12-{10 + i}T10:00:00", po_numbers=prints,
                        freight="carrier_invoice" if carrier else "none",
                        reader_notes=json.dumps([style if lines else "no lines", clean, truth])))
    return dict(invoices=docs, po_items=items, po_history=history, sap_invoices=parked, vendors=VENDORS)


def available(t):
    """What all items together can still carry: received (or not needing receipt), not invoiced, within the order."""
    out = D(0)
    for x in t["po_items"]:
        rows = [h for h in t["po_history"] if (h["po_number"], h["po_item"]) == (x["po_number"], x["po_item"])]
        done = sum((D(h["value"]) for h in rows if h["event"] == "IR"), D(0))
        got = sum((D(h["value"]) for h in rows if h["event"] != "IR"), D(0))
        room = max(D(x["net_value"]) - done, D(0))
        out += min(room, max(got - done, D(0))) if x["gr_required"] else room
    return out


NOT_WHOLE = "the items do not add up to the net"
NUMBER = re.compile(r"\d[\d,]*\.\d\d(?!\d)")
AMOUNT = re.compile(r"^-?\d+\.\d\d$")


class Properties(unittest.TestCase):
    N = 4000

    def each(self, hard=False):
        rng = random.Random(20261224)
        for n in range(self.N):
            t = scenario(rng, hard)
            state = rng.getstate()
            yield n, rng, t, classify(t, CFG)
            rng.setstate(state)

    def harder(self):
        """(n, parked switch, tables, results) on scenario2, with the switch off and on."""
        rng = random.Random(7)
        for n in range(self.N):
            t = scenario2(rng)
            for parked in (False, True):
                yield n, parked, t, classify(t, {**CFG, "count_parked_as_invoiced": parked})

    def test_sheets_equal_an_independent_reading_of_the_spec(self):
        """Every sheet equals the one of oracle(). The parked switch is compared without its cent rounding: SPEC does
        not say how the shares are rounded, so up to 1 in 1000 scenarios may differ there."""
        differ = 0
        for n, parked, t, r in self.harder():
            mine = "".join(x[0] for x in oracle(t, parked))
            if not parked:
                self.assertEqual(sheets(r), mine, n)
            differ += sheets(r) != mine
        self.assertLessEqual(differ, self.N // 1000)

    def test_three_or_more_invoices_in_every_arrival_order(self):
        rng, seen = random.Random(11), 0
        while seen < 400:
            t = scenario2(rng)
            if not 3 <= len(t["invoices"]) <= 4:
                continue
            seen += 1
            for order in itertools.permutations(range(len(t["invoices"]))):
                docs = [dict(d, received_at=f"2026-12-{10 + k}T10:00:00") for d, k in zip(t["invoices"], order)]
                again = dict(t, invoices=docs)
                r = classify(again, CFG)
                self.assertEqual(sheets(r), "".join(x[0] for x in oracle(again)), (seen, order))
                self.assertEqual([p for p in audit(again, r) if p[1] != NOT_WHOLE], [], (seen, order))

    def test_contract_one_result_pure_and_order_free(self):
        def brief(rows):
            return {x["doc_id"]: (x["sheet"], x["reason_code"], x["reason_text"], x["who_name"]) for x in rows}

        for n, rng, t, r in self.each(True):
            self.assertEqual([x["doc_id"] for x in r], [x["doc_id"] for x in t["invoices"]])
            self.assertEqual(validate_table("results", r), [])
            before = copy.deepcopy(t)
            self.assertEqual(classify(t, CFG), r, n)
            self.assertEqual(t, before)
            mixed = {k: rng.sample(v, len(v)) for k, v in t.items()}
            self.assertEqual(brief(classify(mixed, CFG)), brief(r), n)

    def test_amounts_times_100(self):
        def up(row, *keys):
            row.update({k: str(D(row[k]) * 100) for k in keys if row[k] is not None})

        for n, _, t, r in self.each(True):
            big = copy.deepcopy(t)
            for x in big["po_items"]:
                up(x, "net_value", "net_price")
            for x in big["po_history"]:
                up(x, "value")
            for x in big["invoices"]:
                up(x, "net_amount", "gross_amount")
                for ln in x["lines"]:
                    up(ln, "amount")
            self.assertEqual(sheets(classify(big, CFG)), sheets(r), n)

    def test_reversed_receipt_changes_no_sheet(self):
        for n, rng, t, r in self.each(True):
            x = rng.choice(t["po_items"])
            place = dict(po=x["po_number"], no=x["po_item"])
            more = dict(t, po_history=t["po_history"] + [hist(value="70.00", qty="7", doc="R1", **place),
                                                         hist(value="-70.00", qty="-7", doc="R2", **place)])
            self.assertEqual(sheets(classify(more, CFG)), sheets(r), n)

    def test_evidence_adds_up_and_the_sentence_uses_it(self):
        for n, _, t, r in self.harder():
            for x in r:
                e, text = x["evidence"], x["reason_text"]
                d = {k: D(v) for k, v in e.items() if isinstance(v, str) and AMOUNT.match(v)}
                self.assertNotRegex(text, r"[{}]")
                known = {f"{D(m):,.2f}" for m in re.findall(r'"(-?\d+\.\d\d)"', json.dumps(e))}
                if e.get("taken_by_earlier"):
                    known.add(f"{sum(D(k['value']) for k in e['taken_by_earlier']):,.2f}")
                known |= set(NUMBER.findall(e.get("detail") or ""))
                shown = set(NUMBER.findall(text))
                if x["sheet"] == "F":  # F may speak of some of the touched items only
                    shown -= {s for s in shown if f"includes {s}" in text}
                    if e["match_basis"] != "item":
                        room = max(d["ordered_value"] - d["invoiced_value"], D(0))
                        if e["match_basis"] == "single_item":
                            self.assertEqual(d["room"], room, n)
                self.assertLessEqual(shown, known, (n, text))
                if x["sheet"] == "B" and e["gap"] is not None and e["match_basis"] == "total":
                    self.assertEqual(d["gap"], d["invoice_net"] - d["expected_value"], n)

    def test_money_on_a_never_exceeds_what_each_item_has(self):
        """SPEC, "What every sheet-A document satisfies", recomputed outside the core, item by item, with what the
        earlier A documents of the run took."""
        for n, parked, t, r in self.harder():
            if not parked:
                self.assertEqual([p for p in audit(t, r) if p[1] != NOT_WHOLE], [], n)
                billed = sum((D(x["net_amount"]) for x in r if x["sheet"] == "A"), D(0))
                self.assertLessEqual(billed, sum(D(x["net_value"]) for x in t["po_items"]) + 1, n)

    def test_the_whole_net_of_an_a_document_is_on_its_items(self):
        """What an A document bills on its items adds up to its net. It does not when a freight charge is offset by a
        price below the order: the quantity form then lets the charge through unseen, and nobody takes it."""
        bad = [n for n, parked, t, r in self.harder() if not parked and any(p[1] == NOT_WHOLE for p in audit(t, r))]
        self.assertEqual(bad, [])

    def test_plain_money(self):
        """scenario(): all A documents together bill no more than what is received, not invoiced and ordered."""
        for hard in (False, True):
            for n, _, t, r in self.each(hard):
                billed = sum((D(x["net_amount"]) for x in r if x["sheet"] == "A"), D(0))
                self.assertLessEqual(billed, available(t) + CENT * len(r), n)

    def test_cents_everywhere_never_stop_the_run(self):
        """The core stops the whole run when its sheet-A check fails. One-cent noise on every amount, and other values
        of the config key `cent`, must sort documents, not stop."""
        rng, on_a = random.Random(5), 0
        for n in range(self.N):
            t = scenario2(rng)
            for row, key in ([(x, "net_value") for x in t["po_items"]] + [(h, "value") for h in t["po_history"]]
                             + [(ln, "amount") for d in t["invoices"] for ln in d["lines"]]
                             + [(d, "net_amount") for d in t["invoices"]]):
                row[key] = str(D(row[key]) + rng.choice((0, 0, 0, CENT, -CENT)))
            t["vendors"] = [dict(VENDORS[0], bank_accounts=rng.choice(([], ["ES1122"])))]
            t["sap_invoices"] = t["sap_invoices"] + [sap("LOOKALIKE", "100.00", invoice_date="2026-12-01")]
            for d in t["invoices"]:
                d.update(vendor_iban=rng.choice((None, "ES1122", "XX99")), currency=rng.choice(("EUR", "EUR", None)),
                         invoice_date=rng.choice((None, "2026-12-01")), tax_amount=rng.choice((None, "0.00")),
                         unsure_fields=rng.choice(([], [], ["lines"], ["vendor_iban"])))
                if rng.random() < .3 and d["tax_amount"]:
                    d["net_amount"] = None
                for ln in d["lines"]:
                    if ln["unit_price"]:
                        ln["unit_price"] = str(D(ln["unit_price"]) + rng.choice((0, D("0.004"), D("0.005"), -CENT)))
                    if ln["kind"] in ("freight", "surcharge") and rng.random() < .3 and d["net_amount"]:
                        d["net_amount"] = str(D(d["net_amount"]) - D(ln["amount"]) + CENT)
                        ln["amount"] = "0.01"
            switches = {k: rng.random() < .5 for k in (
                "count_parked_as_invoiced", "bank_mismatch_blocks_a", "possible_duplicate_blocks_a",
                "unsure_fields_block_a", "missing_currency_blocks_a")}
            for cent in ("0", "0.01", "1"):
                r = classify(t, {**CFG, "cent": cent, **switches})
                self.assertEqual(validate_table("results", r), [])
                on_a += sum(x["sheet"] == "A" for x in r)
        self.assertGreater(on_a, 1000)  # so the check was reached; 2,474 when written


def audit(t, results):
    """Problems of the A documents against each item's own figures, from the tables and the lines the core paired."""
    state = {}
    for x in t["po_items"]:
        hs = [h for h in t["po_history"] if (h["po_number"], h["po_item"]) == (x["po_number"], x["po_item"])]
        ir, gr = [h for h in hs if h["event"] == "IR"], [h for h in hs if h["event"] != "IR"]
        state[x["po_number"], x["po_item"]] = [
            x, sum(D(h["value"]) for h in ir), sum(D(h["value"]) for h in gr),
            sum(D(h["quantity"] or 0) for h in ir), sum(D(h["quantity"] or 0) for h in gr)]
    forms, out = oracle(t), []

    def left(k):
        x, inv_, rec, _, _ = state[k]
        room = max(D(x["net_value"]) - inv_, D(0))
        return (min(room, max(rec - inv_, D(0))) if x["gr_required"] else room), room

    for i in sorted(range(len(results)), key=lambda i: (t["invoices"][i]["received_at"], results[i]["doc_id"])):
        r, net = results[i], D(results[i]["net_amount"])
        if r["sheet"] != "A":
            continue
        e = r["evidence"]
        keys = [(b["po_number"], b["po_item"]) for b in e["items"]]
        if e["match_basis"] == "total":
            live = [k for p in t["invoices"][i]["po_numbers"] for k in state
                    if k[0] == p and not state[k][0]["deleted"] and not state[k][0]["blocked"]]
            if net > sum(left(k)[0] for k in live) + CENT:
                out.append((r["doc_id"], "total"))
            for k in live:
                v = min(left(k)[0], net)
                state[k][1] += v
                net -= v
                if D(state[k][0]["net_price"] or 0):
                    state[k][3] += v / D(state[k][0]["net_price"])
            continue
        discounts = -sum(D(ln["amount"] or 0) for ln in t["invoices"][i]["lines"] if D(ln["amount"] or 0) < 0)
        if abs(sum(D(b["value"]) for b in e["items"]) - net - discounts) > CENT:
            out.append((r["doc_id"], NOT_WHOLE))
        for k, b in zip(keys, e["items"]):
            x, value = state[k][0], D(b["value"])
            ok, room = left(k)
            if forms[i][2] == "quantity":
                q = D(b["quantity"])
                if q > D(x["quantity"]) - state[k][3] or x["gr_required"] and q > state[k][4] - state[k][3]:
                    out.append((r["doc_id"], k, "quantity"))
                if q * D(x["net_price"]) > room + CENT:
                    out.append((r["doc_id"], k, "room"))
                state[k][3] += q
            else:
                if value > ok + CENT:
                    out.append((r["doc_id"], k, "value"))
                if D(x["net_price"] or 0):
                    state[k][3] += value / D(x["net_price"])
            state[k][1] += value
    return out


if __name__ == "__main__":
    unittest.main()
