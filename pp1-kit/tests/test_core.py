"""Tests of the decision core. Run from the kit root: python -m unittest tests.test_core -v"""
import contextlib
import io
import json
import string
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from contracts.validate import SPEC, validate_table
from core import cli, reasons
from core.config import make_config
from core.normalize import InputError, clean_id, clean_name, clean_reference
from core.stations import Case, classify

AS_OF = {"as_of": "2026-12-24"}
E_KEYS = ["po_printed", "po_found", "po_vendor_name", "po_company_code", "candidates"]
CD_KEYS = ["match_basis", "ordered_value", "received_value", "invoiced_value", "received_not_invoiced", "invoice_net",
           "missing_value", "missing_quantity", "needs", "requisitioner", "plant", "delivery_date", "days_waiting",
           "parked_on_po"]
EVIDENCE = {
    "0": ["detail", "po_currency"], "1": ["doc_type", "mentions_invoice"],
    "2": ["sap_documents", "first_doc_id", "first_sheet", "vendor_matched_by_reference"],
    "3": ["vendor_open_pos", "is_carrier"],
    "E": E_KEYS, "D": CD_KEYS, "C": CD_KEYS,
    "F": ["match_basis", "ordered_value", "invoiced_value", "room", "invoice_net", "over_by", "over_by_quantity",
          "posted_against_po", "parked_on_po", "requisitioner", "purchasing_group"],
    "B": ["match_basis", "expected_value", "invoice_net", "gap", "gap_explained_by", "unpaired_charges",
          "item_detail", "purchasing_group", "requisitioner", "parked_on_po"],
    "A": ["match_basis", "po_number", "items", "invoice_net", "received_not_invoiced", "room_after", "parked_on_po",
          "paired_by"]}


def make(table, base, over):
    row = {f["name"]: None for f in SPEC[table]["fields"]}
    row.update(base)
    unknown = set(over) - set(row)
    assert not unknown, unknown
    row.update(over)
    return row


def line(amount="1000.00", qty=None, unit_price=None, item=None, po=None, kind="goods", text="line", unit=None):
    return {"text": text, "quantity": qty, "unit": unit, "unit_price": unit_price, "amount": amount, "po_number": po,
            "po_item": item, "kind": kind}


def inv(doc_id="d1", net="1000.00", **over):
    return make("invoices", dict(
        doc_id=doc_id, received_at="2026-12-14T09:00:00", doc_type="invoice", doc_type_confidence=0.99,
        vendor_name="Acme Tools GmbH", vendor_vat="DE111", invoice_number="INV-" + doc_id, currency="EUR",
        net_amount=net, po_numbers=["4500000001"], freight="none", lines=[], unsure_fields=[],
        conflicting_fields=[]), over)


def item(number="10", po="4500000001", value="1000.00", qty="100", unit_price="10.00", **over):
    return make("po_items", dict(
        po_number=po, po_item=number, company_code="ES01", vendor_id="V1", vendor_name="Acme Tools GmbH",
        currency="EUR", item_category="standard", quantity=qty, net_price=unit_price, net_value=value,
        gr_required=True, deleted=False, blocked=False, requisitioner="REQ" + number, purchasing_group="PG1",
        plant="PL1", delivery_date="2026-12-01"), over)


def hist(event, value, qty=None, number="10", po="4500000001", doc="5000000001", **over):
    return make("po_history", dict(po_number=po, po_item=number, event=event, value=value, quantity=qty,
                                   doc_number=doc, posting_date="2026-12-02"), over)


def sap(reference, status="posted", vendor="V1", **over):
    return make("sap_invoices", dict(vendor_id=vendor, reference=reference, status=status, doc_number="5100000001",
                                     posting_date="2026-12-03"), over)


def vendor(vendor_id="V1", name="Acme Tools GmbH", vat="DE111", accounts=(), others=(), **over):
    return make("vendors", dict(vendor_id=vendor_id, name=name, vat=vat, bank_accounts=list(accounts),
                                other_names=list(others), company_codes=[]), over)


def company(code, name, vat=None):
    return {"company_code": code, "name": name, "other_names": [], "vat": vat, "currency": "EUR"}


class CoreTest(unittest.TestCase):
    def run_core(self, invoices, items=(), history=(), saps=(), vendors=None, companies=None, **config):
        tables = {"invoices": invoices if isinstance(invoices, list) else [invoices], "po_items": list(items),
                  "po_history": list(history), "sap_invoices": list(saps),
                  "vendors": [vendor()] if vendors is None else vendors}
        if companies is not None:
            tables["companies"] = companies
        before = json.dumps(tables)
        results = classify(tables, {**AS_OF, **config})
        self.assertEqual(before, json.dumps(tables), "the input was changed")
        self.assertEqual([], validate_table("results", results))
        self.assertEqual([r["doc_id"] for r in tables["invoices"]], [r["doc_id"] for r in results])
        for r in results:
            self.assertEqual([], [k for k in EVIDENCE[r["sheet"]] if k not in r["evidence"]])
            self.assertIsInstance(r["evidence"]["notes"], list)
            if "match_basis" in r["evidence"]:
                self.assertEqual(r["evidence"]["match_basis"] == "item", r["evidence"]["paired_by"] is not None)
            self.assertEqual(r["vendor_id"] is not None, "bank_account_check" in r["evidence"])
            self.assertNotRegex(r["reason_text"], r"None|[{}]")
        return results

    def one(self, sheet, code, *args, **kw):
        r = self.run_core(*args, **kw)[-1]
        self.assertEqual((sheet, code), (r["sheet"], r["reason_code"]), r["reason_text"])
        return r

    def basis(self, r, expected):
        self.assertEqual(expected, r["evidence"]["match_basis"])


class Stations1to4(CoreTest):
    def test_unreadable(self):
        self.one("0", "unreadable", inv(doc_type="unreadable", doc_type_confidence=0.1))

    def test_unsure_type_and_threshold(self):
        r = self.one("0", "unsure_type", inv(doc_type="reminder", doc_type_confidence=0.89))
        self.assertIn("0,89 (mínimo 0,90)", r["evidence"]["detail"])
        r = self.one("0", "unsure_type", inv(doc_type_confidence=0.7), language="en")
        self.assertIn("0.70", r["evidence"]["detail"])
        self.one("1", "not_invoice", inv(doc_type="reminder", doc_type_confidence=0.9))
        self.one("1", "not_invoice", inv(doc_type="reminder", doc_type_confidence=0.5), min_type_confidence=0.5)

    def test_not_invoice(self):
        r = self.one("1", "not_invoice", inv(doc_type="reminder", invoice_number="F-9"))
        self.assertEqual("F-9", r["evidence"]["mentions_invoice"])

    def test_missing_fields(self):
        self.one("0", "missing_fields", inv(invoice_number=None))
        self.one("0", "missing_fields", inv(invoice_number=" - "))
        self.one("0", "missing_fields", inv(net=None))
        self.one("0", "missing_fields", inv(net=None, gross_amount="1210.00"))

    def test_amount_not_positive(self):
        for doc in (inv(net="0.00"), inv(net="-5.00"), inv(net=None, gross_amount="21.00", tax_amount="21.00")):
            r = self.one("0", "missing_fields", doc, [item()])
            self.assertIn("no es positivo", r["evidence"]["detail"])
        self.one("0", "credit_note", inv(net="-5.00", doc_type="credit_note"), [item()])

    def test_same_number_other_doc_type_is_not_repeated(self):
        rows = [inv(d, invoice_number="7", po_numbers=[], doc_type=t)
                for d, t in (("a", "credit_note"), ("b", "invoice"), ("c", "credit_note"), ("d", "invoice"))]
        results = self.run_core(rows)
        self.assertEqual(["3", "3", "2", "2"], [r["sheet"] for r in results])
        self.assertEqual(["a", "b"], [r["evidence"]["first_doc_id"] for r in results[2:]])

    def test_printed_position_deleted(self):
        items = [item(), item("20", blocked=True)]
        gr = [hist("GR", "1000.00", "100")]
        r = self.one("E", "po_deleted_or_blocked", inv(lines=[line(item="20")]), items, gr)
        self.assertEqual([{"po_number": "4500000001", "po_item": "20"}], r["evidence"]["positions"])
        self.assertIn("4500000001 (posición 20)", r["reason_text"])
        self.assertEqual("REQ20", r["who_name"])
        two = [item(po="1", deleted=True), item(po="2")]
        doc = dict(po_numbers=["1", "2"])
        self.one("E", "po_deleted_or_blocked", inv(lines=[line(item="10", po="1")], **doc), two)
        blocked = [item(po="1"), item("20", po="1", blocked=True), item(po="2"), item("20", po="2")]
        self.one("E", "po_deleted_or_blocked", inv(lines=[line(item="20", po="1")], **doc), blocked)
        self.one("D", "nothing_received", inv(lines=[line(item="20")], **doc), blocked)

    def test_printed_position_that_does_not_exist(self):
        gr = [hist("GR", "1000.00", "100")]
        r = self.one("A", "ready", inv(lines=[line(item="99")]), [item()], gr)
        self.assertEqual("single_item", r["evidence"]["match_basis"])
        self.assertTrue(any("99" in n for n in r["evidence"]["notes"]))
        r = self.one("B", "amount_gap", inv(net="1050.00", lines=[line(), line("50.00", item="99", kind="freight")]),
                     [item()], gr)
        self.assertEqual("freight_lines", r["evidence"]["gap_explained_by"])

    def test_files_disagree(self):
        r = self.one("0", "files_disagree", inv(conflicting_fields=["net_amount", "sender"]), [item()])
        self.assertEqual("importe neto, sender", r["evidence"]["detail"])
        self.assertEqual(1, r["station"])
        self.one("0", "files_disagree", inv(conflicting_fields=["lines"], doc_type="credit_note"), [item()])
        self.one("0", "missing_fields", inv(net="0.00", conflicting_fields=["net_amount"]), [item()])
        self.one("1", "not_invoice", inv(doc_type="reminder", conflicting_fields=["net_amount"]))

    def test_row_without_conflicting_fields_is_an_older_table(self):
        old = inv()
        del old["conflicting_fields"]
        self.one("D", "nothing_received", old, [item()])

    def test_bank_account_check(self):
        known, none = [vendor(accounts=["ES12 3456"])], [vendor()]
        for expected, printed, vendors in (("match", "es12-3456", known), ("differs", "ES99", known),
                                           ("not_printed", None, known), ("no_record", "ES99", none)):
            r = self.one("D", "nothing_received", inv(vendor_iban=printed), [item()], vendors=vendors)
            self.assertEqual(expected, r["evidence"]["bank_account_check"])
            self.assertEqual(expected == "differs", any("cuenta bancaria" in n for n in r["evidence"]["notes"]))
        r = self.one("D", "nothing_received", inv(vendor_vat=None, vendor_iban="ES123456"), [item()], vendors=known)
        self.assertEqual(("bank_account", "match"), (r["vendor_found_by"], r["evidence"]["bank_account_check"]))

    def test_who_name_on_sheet_e(self):
        self.assertEqual("REQ10", self.one("E", "po_other_vendor", inv(), [item(vendor_id="V2")])["who_name"])
        self.assertEqual("REQ10", self.one("E", "po_deleted_or_blocked", inv(), [item(deleted=True)])["who_name"])
        r = self.one("E", "po_other_company", inv(buyer_vat="FR1"), [item()], companies=[company("FR01", "X", "FR1")])
        self.assertEqual("REQ10", r["who_name"])
        self.assertIsNone(self.one("E", "po_not_found", inv(po_numbers=["999"]), [item()])["who_name"])

    def test_net_from_gross_and_tax(self):
        r = self.one("A", "ready", inv(net=None, gross_amount="1210.00", tax_amount="210.00"), [item()],
                     [hist("GR", "1000.00", "100")])
        self.assertEqual("1000.00", r["evidence"]["invoice_net"])
        self.assertIsNone(r["net_amount"])

    def test_already_in_sap_paid_first(self):
        r = self.one("2", "already_in_sap", inv(invoice_number="00-12/3"),
                     saps=[sap("123"), sap("0123", "paid", payment_date="2026-12-10", doc_number="51")])
        self.assertEqual(["paid", "posted"], [d["status"] for d in r["evidence"]["sap_documents"]])
        self.assertFalse(r["evidence"]["vendor_matched_by_reference"])
        self.assertIn("documento 51 (pagado el 10/12/2026) y 1 más", r["reason_text"])

    def test_reference_of_another_vendor_is_no_duplicate(self):
        self.one("3", "no_po", inv(po_numbers=[]), saps=[sap("INV-d1", vendor="V2")])

    def test_unknown_vendor_needs_reference_and_gross(self):
        who = dict(vendor_name="Nobody", vendor_vat=None, po_numbers=[])
        r = self.one("2", "already_in_sap", inv(gross_amount="1210.00", **who),
                     saps=[sap("INVd1", gross_amount="1210.01")])
        self.assertTrue(r["evidence"]["vendor_matched_by_reference"])
        self.one("3", "no_po", inv(gross_amount="1210.00", **who), saps=[sap("INVd1", gross_amount="1210.02")])
        self.one("3", "no_po", inv(**who), saps=[sap("INVd1", gross_amount="1210.02")])

    def test_repeated_in_batch_by_time_not_by_position(self):
        rows = [inv("late", invoice_number="7", received_at="2026-12-14T09:00:00+01:00", po_numbers=[]),
                inv("early", invoice_number="07", received_at="2026-12-14T07:30:00Z", po_numbers=[]),
                inv("last", invoice_number="7", received_at=None, po_numbers=[])]
        late, early, last = self.run_core(rows)
        self.assertEqual("3", early["sheet"])
        for r in (late, last):
            self.assertEqual("repeated_in_batch", r["reason_code"])
            self.assertEqual("early", r["evidence"]["first_doc_id"])

    def test_earlier_copy_counts_wherever_it_landed(self):
        gr, known = [hist("GR", "2000.00", "200")], [vendor(accounts=["ES11"])]
        items = [item(value="2000.00", qty="200")]
        for sheet, code, over in (("0", "bank_account_differs", dict(vendor_iban="ES99")),
                                  ("0", "unsure_type", dict(doc_type_confidence=0.5)),
                                  ("0", "files_disagree", dict(conflicting_fields=["lines"])),
                                  ("A", "ready", {})):
            rows = [inv("a", invoice_number="7", **over), inv("b", invoice_number="07")]
            first, later = self.run_core(rows, items, gr, vendors=known)
            self.assertEqual((sheet, code), (first["sheet"], first["reason_code"]))
            self.assertEqual("repeated_in_batch", later["reason_code"])
            self.assertEqual(("a", sheet), (later["evidence"]["first_doc_id"], later["evidence"]["first_sheet"]))

    def test_a_reminder_with_the_number_is_no_copy(self):
        rows = [inv("a", invoice_number="7", doc_type="reminder"), inv("b", invoice_number="7", po_numbers=[])]
        self.assertEqual(["1", "3"], [r["sheet"] for r in self.run_core(rows)])

    def test_no_number_is_no_copy(self):
        rows = [inv("a", invoice_number=None), inv("b", invoice_number="-")]
        self.assertEqual(["0", "0"], [r["sheet"] for r in self.run_core(rows)])

    def test_unknown_vendor_repeated_in_batch(self):
        who = dict(vendor_name="Foo", vendor_vat=None, invoice_number="7", po_numbers=[])
        rows = [inv("a", invoice_number="7", po_numbers=[], gross_amount="1210.00"),
                inv("b", gross_amount="1210.01", **who), inv("c", gross_amount="1210.03", **who),
                inv("d", gross_amount=None, **who), inv("e", net="999.00", gross_amount=None, **who)]
        self.assertEqual(["3", "2", "3", "2", "3"], [r["sheet"] for r in self.run_core(rows)])
        other = [vendor(), vendor("V2", "Other", "ES2")]
        rows = [inv("a", invoice_number="7", po_numbers=[]),
                inv("b", invoice_number="7", po_numbers=[], vendor_vat="ES2")]
        self.assertEqual(["3", "3"], [r["sheet"] for r in self.run_core(rows, vendors=other)])

    def test_unknown_vendor_without_gross_compares_the_net(self):
        who = dict(vendor_name="Nobody", vendor_vat=None, po_numbers=[])
        self.one("2", "already_in_sap", inv(**who), saps=[sap("INVd1", gross_amount="1210.00", net_amount="1000.01")])
        self.one("3", "no_po", inv(**who), saps=[sap("INVd1", gross_amount="1210.00", net_amount="1000.02")])
        self.one("3", "no_po", inv(**who), saps=[sap("INVd1", gross_amount="1000.00")])

    def test_returned_copy_does_not_count(self):
        r = self.one("A", "ready", inv(), [item()], [hist("GR", "1000.00", "100")],
                     [sap("INV-d1", "returned"), sap("INV-d1", "reversed")])
        self.assertEqual(2, len(r["evidence"]["earlier_returned"]))

    def test_credit_note_may_share_the_number(self):
        self.one("3", "no_po", inv(po_numbers=[]), saps=[sap("INV-d1", is_credit_note=True)])
        self.one("2", "already_in_sap", inv(doc_type="credit_note"), saps=[sap("INV-d1", is_credit_note=True)])
        self.one("2", "already_in_sap", inv(doc_type="credit_note"), saps=[sap("INV-d1")])
        self.one("3", "no_po", inv(doc_type="credit_note", po_numbers=[]), saps=[sap("INV-d1", is_credit_note=False)])
        rows = [inv("a", invoice_number="7", po_numbers=[]),
                inv("b", invoice_number="7", po_numbers=[], doc_type="credit_note")]
        self.assertEqual(["3", "3"], [r["sheet"] for r in self.run_core(rows)])

    def test_no_po_shows_open_pos_closest_first(self):
        items = [item(po=p, value=v) for p, v in (("1", "5000"), ("2", "1100"), ("3", "900.00"), ("4", "20"))]
        r = self.one("3", "no_po", inv(po_numbers=[], net="950.00"), items, [hist("IR", "20", po="4")],
                     vendors=[vendor(is_carrier=True)])
        self.assertEqual(["3", "2", "1"], [c["po_number"] for c in r["evidence"]["vendor_open_pos"]])
        self.assertTrue(r["evidence"]["is_carrier"])

    def test_po_not_found(self):
        r = self.one("E", "po_not_found", inv(po_numbers=["999"]), [item()])
        self.assertEqual("4500000001", r["evidence"]["candidates"][0]["po_number"])
        self.assertIsNone(r["evidence"]["po_vendor_name"])
        self.assertEqual("supplier_or_requester", r["who_acts"])

    def test_po_with_spaces_and_zeros_is_found(self):
        self.one("D", "nothing_received", inv(po_numbers=["00 4500 000001"]), [item()])

    def test_po_other_vendor(self):
        items = [item(vendor_id="V2", vendor_name="Other"), item(po="77")]
        r = self.one("E", "po_other_vendor", inv(), items)
        self.assertEqual("Other", r["evidence"]["po_vendor_name"])
        self.assertEqual(["77"], [c["po_number"] for c in r["evidence"]["candidates"]])

    def test_invoicing_party_may_invoice(self):
        self.one("D", "nothing_received", inv(), [item(vendor_id="V2", invoicing_party_id="V1")])

    def test_po_other_company(self):
        both = [company("ES01", "Nuestra SA", "ES1"), company("FR01", "Notre SAS", "FR1")]
        self.one("E", "po_other_company", inv(buyer_vat="FR 1"), [item()], companies=both)
        self.one("E", "po_other_company", inv(buyer_name="NOTRE"), [item()], companies=both)
        self.one("D", "nothing_received", inv(buyer_name="Unknown"), [item()], companies=both)
        self.one("D", "nothing_received", inv(buyer_vat="FR1"), [item()])

    def test_po_deleted_or_blocked(self):
        self.one("E", "po_deleted_or_blocked", inv(), [item(deleted=True), item("20", blocked=True)])

    def test_deleted_item_is_ignored(self):
        r = self.one("D", "nothing_received", inv(), [item(), item("20", deleted=True)])
        self.basis(r, "single_item")
        self.assertEqual("1000.00", r["evidence"]["ordered_value"])

    def test_credit_note(self):
        r = self.one("0", "credit_note", inv(doc_type="credit_note"), [item()])
        self.assertTrue(r["is_credit_note"])
        self.assertEqual(4, r["station"])

    def test_currency(self):
        r = self.one("0", "currency_differs", inv(currency="USD"), [item()])
        self.assertEqual("EUR", r["evidence"]["po_currency"])
        self.one("D", "nothing_received", inv(currency=None), [item()])
        mixed = [item(po="1"), item(po="2", currency="USD")]
        self.one("0", "currency_differs", inv(currency=None, po_numbers=["1", "2"]), mixed)


class RoundThree(CoreTest):
    """Rules of the last rewrite of SPEC section 5."""
    GR = (hist("GR", "1000.00", "100"),)
    ITEMS = (item(item_text="Bolts", value="1000.00"),
             item("20", value="500.00", qty="40", unit_price="12.50", item_text="Paint"))
    ALL = (hist("GR", "1000.00", "100"), hist("GR", "500.00", "40", "20"))

    # station 4
    def test_unknown_vendor_stops_at_station_4(self):
        who = dict(vendor_name="Zeta", vendor_vat="X1", vendor_iban=None)
        r = self.one("0", "vendor_unknown", inv(**who), [item()], self.GR,
                     [sap("INVd1", vendor="V7"), sap("RE-INVd1", "reversed", vendor="V8"), sap("other")])
        self.assertEqual({"name": "Zeta", "vat": "X1", "bank_account": None}, r["evidence"]["printed_vendor"])
        self.assertEqual("Acme Tools GmbH", r["evidence"]["po_vendor_name"])
        self.assertEqual(["INVd1"], [d["reference"] for d in r["evidence"]["possible_duplicates"]])
        self.assertIn("Zeta", r["reason_text"])
        self.one("0", "vendor_unknown", inv(doc_type="credit_note", po_numbers=["999"], **who), [item()])
        self.one("3", "no_po", inv(po_numbers=[], **who))
        self.one("1", "not_invoice", inv(doc_type="reminder", **who))

    def test_every_printed_po_must_be_valid(self):
        items = [item(po="1"), item(po="2", vendor_id="V2", vendor_name="Other"), item(po="3", company_code="FR01"),
                 item(po="4", deleted=True)]
        ours = [company("ES01", "Nuestra", "ES1")]
        def judge(*numbers, code, **over):
            r = self.one("E", code, inv(po_numbers=list(numbers), buyer_vat="ES1", **over), items, companies=ours)
            self.assertEqual(["1"], r["evidence"]["po_found"])
            return r
        r = judge("1", "2", "999", code="po_not_found")
        self.assertEqual((["999"], None), (r["evidence"]["po_numbers_not_found"], r["who_name"]))
        self.assertIn("El pedido 999 no", r["reason_text"])
        self.assertIn("pedido 2: es de otro proveedor", r["evidence"]["notes"])
        r = judge("3", "2", "1", code="po_other_vendor")
        self.assertIn("El pedido 2 es de otro proveedor (Other)", r["reason_text"])
        self.assertEqual("FR01", judge("4", "1", "3", code="po_other_company")["evidence"]["po_company_code"])
        judge("1", "4", code="po_deleted_or_blocked")
        r = judge("1", code="po_not_found", lines=[line(po="998")])
        self.assertEqual(["1", "998"], r["evidence"]["po_printed"])

    # steps 1 to 3
    def test_pairing(self):
        def paired(*lines, sheet="A", code="ready"):
            net = str(sum(Decimal(ln["amount"]) for ln in lines if ln["amount"]))
            return self.one(sheet, code, inv(net=net, lines=list(lines)), self.ITEMS, self.ALL)["evidence"]
        ten = line("10.00", "1", item="10")
        self.assertEqual("position", paired(line("125.00", "10", "12.5", item="20", text="Bolts"))["paired_by"])
        self.assertEqual("price", paired(line("125.00", "10", "12.5"), ten)["paired_by"])
        self.assertEqual("price", paired(line("125.00", "10", "12.5", text="PAINT"), ten)["paired_by"])
        self.assertEqual("text", paired(line("120.00", "10", "12.0", text="paint"), ten)["paired_by"])
        self.assertEqual("item", paired(ten, line(None, "1", text="pallet"))["match_basis"])
        crossed = paired(line("125.00", "10", "12.5", text="bolts"), sheet="0", code="lines_not_matched")
        self.assertTrue(any("bolts" in n for n in crossed["notes"]))

    def test_price_loses_when_the_text_is_that_of_several_other_items(self):
        items = [*self.ITEMS, item("30", unit_price="9.00", item_text="Bolts")]
        doc = inv(net="125.00", lines=[line("125.00", "10", "12.5", text="Bolts")])
        self.one("0", "lines_not_matched", doc, items, self.ALL)

    def test_the_order_has_its_own_transport_item(self):
        items = [item(), item("20", value="50.00", qty="1", unit_price="50.00", item_text="Transport")]
        lines = [line("1000.00", "100", item="10"), line("50.00", kind="freight", text="transport")]
        gr = [*self.GR, hist("GR", "50.00", "1", "20")]
        self.one("A", "ready", inv(net="1050.00", lines=lines), items, gr)
        lines[1]["kind"] = "surcharge"
        self.one("A", "ready", inv(net="1050.00", lines=lines), items, gr)
        both = [*lines, line("10.00", kind="other", text="transport")]
        r = self.one("B", "amount_gap", inv(net="1060.00", lines=both), items, gr)
        self.assertEqual("surcharge", r["evidence"]["unpaired_charges"][0]["kind"])
        lines[1]["text"] = "fuel"
        r = self.one("B", "amount_gap", inv(net="1050.00", lines=lines), items, gr)
        self.assertEqual("surcharge_lines", r["evidence"]["gap_explained_by"])

    # step 4
    def test_free_item_taken_in_value_form(self):
        items = [item(value="2000.00", qty="200"), item("20", value="0.00", qty="5", unit_price="0.00")]
        gr = [hist("GR", "2000.00", "200"), hist("GR", "0.00", "5", "20")]
        first = inv("a", "500.00", lines=[line("500.00", "50", item="10"), line("0.00", None, item="20")])
        dear = inv("b", lines=[line("1000.00", "50", item="10"), line("0.00", "1", item="20")],
                   received_at="2026-12-20T09:00:00")
        self.assertEqual(["A", "B"], [r["sheet"] for r in self.run_core([first, dear], items, gr)])

    def test_limit_item_taken_stays_in_value_form(self):
        items = [item(item_category="limit", qty=None, unit_price=None)]
        docs = [inv("a", "600.00"), inv("b", "400.00", received_at="2026-12-20T09:00:00")]
        self.assertEqual(["A", "A"], [r["sheet"] for r in self.run_core(docs, items, self.GR)])

    # stations 6 and 7
    def test_totals(self):
        def judge(net, history, sheet, code):
            return self.one(sheet, code, inv(net=net), self.ITEMS, history)["evidence"]
        judge("10.00", [], "D", "nothing_received")
        judge("1000.02", self.GR, "C", "partly_received")
        judge("1000.00", self.GR, "0", "lines_not_matched")  # the rest of the order is still open
        judge("1500.00", self.ALL, "A", "ready")
        judge("1499.99", self.ALL, "A", "ready")
        e = judge("1499.98", self.ALL, "0", "lines_not_matched")
        self.assertEqual([("10", "1000.00"), ("20", "500.00")],
                         [(i["po_item"], i["available"]) for i in e["items_available"]])
        self.assertEqual("100.00", judge("1600.00", self.ALL, "B", "amount_gap")["gap"])
        doc = inv(net="1550.00", lines=[line("1500.00", text="things"), line("50.00", kind="freight")])
        r = self.one("B", "amount_gap", doc, self.ITEMS, self.ALL)
        self.assertEqual(("50.00", "freight_lines"), (r["evidence"]["gap"], r["evidence"]["gap_explained_by"]))
        doc = inv(net="100.00", lines=[line("100.00", "4", "25.00", text="things")])
        r = self.one("0", "lines_not_matched", doc, self.ITEMS, self.ALL)
        self.assertEqual([{"text": "things", "quantity": "4", "unit_price": "25.00", "amount": "100.00"}],
                         r["evidence"]["unpaired_lines"])

    def test_gaps_are_never_netted(self):
        doc = inv(net="750.00", lines=[line("300.00", "20", item="10"), line("450.00", "40", item="20")])
        r = self.one("B", "amount_gap", doc, self.ITEMS, self.ALL)
        self.assertEqual(("100.00", "650.00"), (r["evidence"]["gap"], r["evidence"]["expected_value"]))
        doc = inv(net="1000.00", lines=[line("900.00", "100"), line("100.00", kind="freight")])
        r = self.one("B", "amount_gap", doc, [item()], self.GR)
        self.assertEqual("freight_lines", r["evidence"]["gap_explained_by"])

    def test_printed_price_counts_in_the_value_form(self):
        gr = [hist("GR", "1000.00")]  # no quantity: value form
        doc = lambda qty, unit_price: inv(net="100.00", lines=[line("100.00", qty, unit_price, "10")])
        r = self.one("B", "amount_gap", doc("5", "20.00"), [item()], gr)
        self.assertEqual("50.00", r["evidence"]["gap"])
        self.assertEqual(("10.00", "20.00"), tuple(r["evidence"]["item_detail"][0][k]
                                                   for k in ("po_price", "invoice_price")))
        r = self.one("B", "amount_gap", doc(None, "20.00"), [item()], gr)
        self.assertIsNone(r["evidence"]["gap"])
        self.assertIn("no dice la cantidad", r["reason_text"])
        self.one("A", "ready", doc("10", "10.00"), [item()], gr)
        self.one("A", "ready", inv(net="10.00", lines=[line("10.00", "1", "10.001", "10")]), [item()], gr)

    # before sheet A
    def test_last_checks(self):
        known = [vendor(accounts=["ES11"])]
        dated = dict(invoice_date="2026-12-01", gross_amount="1210.00")
        booked = [sap("other", invoice_date="2026-12-01", gross_amount="1210.01")]
        for code, switch, over, words in (
                ("missing_fields", "missing_currency_blocks_a", dict(currency=None), "moneda"),
                ("unsure_reading", "unsure_fields_block_a", dict(unsure_fields=["net_amount", "sender"]),
                 "importe neto"),
                ("possible_duplicate", "possible_duplicate_blocks_a", dated, "la factura other"),
                ("bank_account_differs", "bank_mismatch_blocks_a", dict(vendor_iban="ES99"), "ES99")):
            docs = [inv("a", **over), inv("b", received_at="2026-12-20T09:00:00")]
            stopped, later = self.run_core(docs, [item()], self.GR, booked, known)
            self.assertEqual(("0", code), (stopped["sheet"], stopped["reason_code"]))
            self.assertIn(words, stopped["reason_text"])
            self.assertEqual([], [k for k in EVIDENCE["A"] if k not in stopped["evidence"]])
            self.assertEqual("A", later["sheet"])  # the stopped one took nothing
            self.one("A", "ready", docs[0], [item()], self.GR, booked, known, **{switch: False})
            self.one("D", "nothing_received", docs[0], [item()], (), booked, known)
        self.one("A", "ready", inv(unsure_fields=["sender"]), [item()], self.GR)
        self.one("0", "unsure_reading", inv(unsure_fields=["sender"]), [item()], self.GR, key_fields=["sender"])

    def test_possible_duplicate(self):
        dated = dict(invoice_date="2026-12-01", gross_amount="1210.00")
        for row in (dict(gross_amount="1210.02"), dict(invoice_date="2026-12-02"), dict(status="returned"),
                    dict(is_credit_note=True), dict(vendor_id="V2")):
            booked = [{**sap("other", **dated), **row}]
            self.one("A", "ready", inv(**dated), [item()], self.GR, booked)
        def pair(first, second):
            docs = [inv("a", email_id=first, po_numbers=[], **dated),
                    inv("b", email_id=second, received_at="2026-12-20T09:00:00", **dated)]
            return self.run_core(docs, [item()], self.GR)[1]
        r = pair("m1", "m2")
        self.assertEqual(("possible_duplicate", "a"),
                         (r["reason_code"], r["evidence"]["possible_duplicates"][0]["doc_id"]))
        self.assertEqual("A", pair("m1", "m1")["sheet"])

    def test_reference_with_an_accounts_payable_prefix(self):
        dated = dict(invoice_date="2026-12-01", gross_amount="1210.00")
        for reference in ("RE-INV-d1", "co 00INVd1", "INVd1"):
            for same in (dict(gross_amount="1210.00"), dict(gross_amount="5.00", invoice_date="2026-12-01")):
                self.one("2", "already_in_sap", inv(**dated), saps=[sap(reference, **same)])
        self.one("2", "already_in_sap", inv(invoice_number="RE-1234", **dated), saps=[sap("1234", **dated)])
        old = dict(invoice_date="2024-01-01", gross_amount="999.00")
        for number, booked in (("1234", "CO1234"), ("CO1234", "1234")):
            self.one("3", "no_po", inv(invoice_number=number, po_numbers=[], **dated), saps=[sap(booked, **old)])
        for number, sheet in (("F1", "3"), ("123", "3"), ("0123", "3"), ("1234", "2")):
            docs = inv(invoice_number=number, po_numbers=[], **dated)
            booked = [sap("RE" + number, **dated)]
            self.assertEqual(sheet, self.run_core(docs, saps=booked)[0]["sheet"], number)
        for reference in ("XX-INV-d1", "RE"):
            self.one("3", "no_po", inv(po_numbers=[]), saps=[sap(reference)])
        self.one("2", "already_in_sap", inv(**dated), saps=[sap("XX-INV-d1", **dated)], sap_reference_prefixes=["xx"])
        r = self.one("A", "ready", inv(**dated), [item()], self.GR, [sap("RE-INV-d1", "reversed", **dated)])
        self.assertEqual(1, len(r["evidence"]["earlier_returned"]))


class RoundFour(CoreTest):
    """Rules decided after the third independent review."""
    GR = RoundThree.GR
    ITEMS, ALL = RoundThree.ITEMS, RoundThree.ALL

    def test_discount_line(self):
        doc = lambda *lines, net: inv(net=net, lines=list(lines))
        minus = line("-50.00", kind="other", text="discount")
        r = self.one("A", "ready", doc(line("500.00", "50", item="10"), minus, net="450.00"), self.ITEMS, self.ALL)
        self.basis(r, "item")
        self.assertEqual("500.00", r["evidence"]["items"][0]["value"])
        self.assertIn("descuento de 50,00", " ".join(r["evidence"]["notes"]))
        # it does not pay for a price above the order, nor for more than was received, nor for freight
        dear = doc(line("550.00", "50", item="10"), minus, net="500.00")
        self.assertEqual("50.00", self.one("B", "amount_gap", dear, self.ITEMS, self.ALL)["evidence"]["gap"])
        r = self.one("B", "amount_gap", doc(line("1050.00"), minus, net="1000.00"), [item()], self.GR)
        self.assertIn("sin contar su descuento", r["reason_text"])
        freight = doc(line("1000.00"), line("50.00", kind="freight"), minus, net="1000.00")
        r = self.one("B", "amount_gap", freight, [item()], self.GR)
        self.assertEqual("freight_lines", r["evidence"]["gap_explained_by"])
        self.one("0", "missing_fields", doc(line("500.00"), minus, net="500.00"), [item()], self.GR)
        first = doc(line("600.00", "60"), line("-100.00", kind="other"), net="500.00")
        later = inv("z", "500.00", received_at="2026-12-20T09:00:00")
        results = self.run_core([first, later], [item()], self.GR)
        self.assertEqual("600.00", results[1]["evidence"]["taken_by_earlier"][0]["value"])
        self.assertEqual(["A", "F"], [r["sheet"] for r in results])

    def test_text_of_a_deleted_item(self):
        items = [item(item_text="Bolts"), item("20", item_text="Old Paint", deleted=True)]
        r = self.one("E", "po_deleted_or_blocked", inv(lines=[line(text="old paint")]), items, self.GR)
        self.assertEqual([{"po_number": "4500000001", "po_item": "20"}], r["evidence"]["positions"])
        self.assertEqual("REQ20", r["who_name"])
        self.assertIn("(posición 20)", r["reason_text"])
        self.one("A", "ready", inv(lines=[line(text="bolts")]), items, self.GR)
        active_too = [item(item_text="Old paint"), items[1]]
        self.one("A", "ready", inv(lines=[line(text="old paint")]), active_too, self.GR)
        no_text = [item(), item("20", deleted=True)]
        self.one("A", "ready", inv(lines=[line(text=None)]), no_text, self.GR)

    def test_vat_with_and_without_country_code(self):
        for printed, record in (("ES12345678", "12345678"), ("12345678", "ES-12345678"), ("es 12345678", "ES12345678")):
            r = self.one("A", "ready", inv(vendor_vat=printed), [item()], self.GR, vendors=[vendor(vat=record)])
            self.assertEqual("vat", r["vendor_found_by"])
            twins = [vendor(vat=record), vendor("V2", "Other", vat=record)]  # by name, confirmed by the number
            r = self.one("A", "ready", inv(vendor_vat=printed), [item()], self.GR, vendors=twins)
            self.assertEqual("name", r["vendor_found_by"])
        for printed, record in (("FR12345678", "ES12345678"), ("X12345678", "12345678")):
            doc = inv(vendor_vat=printed)
            self.one("0", "vendor_unknown", doc, [item()], self.GR, vendors=[vendor(vat=record)])

    def test_discount_is_added_back_to_what_is_needed(self):
        lines = [line("1000.00"), line("-50.00", kind="other", text="discount")]
        doc = inv(net="950.00", lines=lines)
        self.one("C", "partly_received", doc, [item()], [hist("GR", "960.00", "96")])
        doc = inv(net="1450.00", lines=[line("1500.00"), lines[1]])
        self.basis(self.one("A", "ready", doc, self.ITEMS, self.ALL), "total")

    def test_only_charges_on_an_order_with_one_item(self):
        lines = [line("20.00", kind="surcharge"), line("30.00", kind="surcharge")]
        self.basis(self.one("B", "amount_gap", inv(net="50.00", lines=lines), [item()], self.GR), "single_item")

    def test_return_line_is_not_a_discount(self):
        goods = line("500.00", "50", item="10")
        for back in (line("-50.00", item="20", kind="other"), line("-50.00", "-5"), line("-50.00", kind="service"),
                     line("-50.00", item="99", kind="other")):
            r = self.one("0", "credit_note", inv(net="450.00", lines=[goods, back]), self.ITEMS, self.ALL)
            self.assertIn("línea de abono", r["reason_text"])
            self.assertIn("línea de abono", r["evidence"]["detail"])
            self.assertFalse(r["is_credit_note"])
        self.one("A", "ready", inv(net="450.00", lines=[goods, line("-50.00", kind="other")]), self.ITEMS, self.ALL)
        rebate = line("-50.00", "1", "50.00", kind="other", text="Discount")  # a quantity alone is no return
        self.one("A", "ready", inv(net="450.00", lines=[goods, rebate]), self.ITEMS, self.ALL)

    def test_no_line_with_an_amount_is_judged_on_the_net(self):
        r = self.one("A", "ready", inv(lines=[line(None, "100", "10", "10")]), [item()], self.GR)
        self.assertIn("ninguna tiene importe", " ".join(r["evidence"]["notes"]))
        self.assertIsNone(r["evidence"]["items"][0]["quantity"])

    def test_unit_price_from_amount_and_quantity(self):
        r = self.one("A", "ready", inv(net="125.00", lines=[line("125.00", "10")]), self.ITEMS, self.ALL)
        self.assertEqual("price", r["evidence"]["paired_by"])
        for history in ([hist("GR", "1000.00")], self.GR):  # value form, quantity form
            for kind in ("goods", "other"):
                doc = inv(net="100.00", lines=[line("100.00", "5", item="10", kind=kind)])
                r = self.one("B", "amount_gap", doc, [item()], history)
                self.assertEqual(("50.00", "20.00"),
                                 (r["evidence"]["gap"], r["evidence"]["item_detail"][0]["invoice_price"]))
        doc = inv(net="100.00", lines=[line("100.00", "5", "10.00", "10")])  # prints 10.00, bills 20.00
        self.one("B", "amount_gap", doc, [item()], [hist("GR", "1000.00")])

    def test_price_and_text_against_the_position(self):
        paint = line("125.00", "10", "12.50", item="10", text="Paint")
        r = self.one("0", "lines_not_matched", inv(net="125.00", lines=[paint]), self.ITEMS, self.ALL)
        self.assertIn("imprime la posición 10", " ".join(r["evidence"]["notes"]))
        for change in (dict(text="thing"), dict(unit_price="12.00", amount="120.00"), dict(po_item="20")):
            ln = {**paint, **change}
            sheet = self.run_core(inv(net=ln["amount"], lines=[ln]), self.ITEMS, self.ALL)[0]
            self.assertEqual("position", sheet["evidence"]["paired_by"])

    def test_a_position_alone_does_not_make_freight_core(self):
        items = [item(), item("20", value="50.00", qty="1", unit_price="50.00", item_text="Transport")]
        gr = [*self.GR, hist("GR", "50.00", "1", "20")]
        def judge(sheet, code, **over):
            lines = [line("1000.00", "100", item="10"), {**line("50.00", item="20", kind="freight"), **over}]
            return self.one(sheet, code, inv(net="1050.00", lines=lines), items, gr)
        judge("B", "amount_gap")
        judge("B", "amount_gap", kind="surcharge")
        for named in (dict(text="transport"), dict(quantity="1"), dict(text="transport", quantity="1")):
            r = judge("A", "ready", **named)  # its own position, and its price or text name it too
            self.assertEqual("position", r["evidence"]["paired_by"])
            judge("B", "amount_gap", kind="surcharge", **named)
            judge("A", "ready", kind="surcharge", **{**named, "po_item": None})
            judge("B", "amount_gap", **{**named, "po_item": "10"})
        judge("A", "ready", po_item=None, text="transport")
        judge("A", "ready", po_item=None, quantity="1")
        other = [line("1000.00", "100", item="10", kind="other"), line("50.00", item="10", kind="freight")]
        self.one("B", "amount_gap", inv(net="1050.00", lines=other), items, gr)

    def test_unsure_tax_counts_when_the_net_comes_from_it(self):
        unsure = dict(gross_amount="1210.00", tax_amount="210.00", unsure_fields=["tax_amount"])
        self.one("0", "unsure_reading", inv(net=None, **unsure), [item()], self.GR)
        self.one("A", "ready", inv(**unsure), [item()], self.GR)

    def test_weak_vendor_match(self):
        for name in ("Acme Tools GmbH", "Acme Iberia"):
            doc = inv(vendor_name=name, vendor_vat="ES999")
            r = self.one("0", "vendor_unknown", doc, [item()], self.GR)
            self.assertEqual(("V1", "ES999"), (r["vendor_id"], r["evidence"]["printed_vendor"]["vat"]))
            self.assertIn("ES999", r["reason_text"])
            self.assertIn("DE111", r["reason_text"])
            self.one("A", "ready", doc, [item()], self.GR, weak_vendor_match_blocks_a=False)
            self.one("A", "ready", inv(vendor_name=name, vendor_vat=None), [item()], self.GR)
        self.one("0", "vendor_unknown", inv(vendor_vat="ES999"), [item()], self.GR, vendors=[vendor(vat=None)])
        shared = [vendor(), vendor("V2", "Other")]  # the number printed is on the record, but on two
        self.one("A", "ready", inv(), [item()], self.GR, vendors=shared)

    def test_same_number_under_another_vendor(self):
        doc = inv(gross_amount="1210.00")
        r = self.one("0", "possible_duplicate", doc, [item()], self.GR, [sap("INV-d1", vendor="V2",
                                                                             gross_amount="1210.00")])
        self.assertEqual("INV-d1", r["evidence"]["possible_duplicates"][0]["reference"])
        self.assertIn("mismo número e importe", r["reason_text"])
        self.one("A", "ready", doc, [item()], self.GR, [sap("INV-d1", vendor="V2", gross_amount="1210.02")])
        doc = inv(invoice_date="2026-12-01")  # no gross: the net is compared
        booked = [sap("X", invoice_date="2026-12-01", gross_amount="1210.00", net_amount="1000.00")]
        self.one("0", "possible_duplicate", doc, [item()], self.GR, booked)

    def test_possible_duplicates_are_shown_on_every_sheet(self):
        dated = dict(invoice_date="2026-12-01", gross_amount="1210.00")
        booked = [sap("OLD-7", **dated)]
        full, ir = [*self.GR, hist("IR", "1000.00", "100", reference="OLD-7")], [hist("GR", "400.00", "40")]
        for sheet, code, over, history in (
                ("F", "po_used_up", {}, full), ("D", "nothing_received", {}, []), ("C", "partly_received", {}, ir),
                ("B", "amount_gap", dict(net="1100.00"), self.GR), ("3", "no_po", dict(po_numbers=[]), []),
                ("E", "po_not_found", dict(po_numbers=["999"]), [])):
            doc = inv(**{**dated, **over})
            r = self.one(sheet, code, doc, [item()], history, booked)
            self.assertEqual(["OLD-7"], [d["reference"] for d in r["evidence"]["possible_duplicates"]])
            self.assertIn("el mismo proveedor, fecha e importe existen con otro número", r["evidence"]["notes"])
            self.assertEqual(sheet == "F", "duplicado de la factura OLD-7" in r["reason_text"])
            clean = self.one(sheet, code, doc, [item()], history)
            self.assertEqual([], clean["evidence"]["possible_duplicates"])
            self.assertNotIn("duplicado", clean["reason_text"])
        r = self.one("F", "po_used_up", inv(**dated), [item()], full, [{**booked[0], "doc_number": None}])
        self.assertIn("duplicado de la factura OLD-7 de SAP:", r["reason_text"])
        self.assertNotIn("possible_duplicates", self.run_core(inv(net=None))[0]["evidence"])
        r = self.one("0", "credit_note", inv(doc_type="credit_note", **dated), [item()], (), booked)
        self.assertEqual([], r["evidence"]["possible_duplicates"])

    def test_parked_on_order(self):
        def parked(net, po="4500000001", **over):
            return [sap("other", "parked", po_number=po, net_amount=net, **over)]
        half = inv(net="500.00")
        self.one("A", "ready", half, [item()], self.GR, parked("500.01"))
        r = self.one("0", "parked_on_order", half, [item()], self.GR, parked("500.02"))
        self.assertEqual(1, r["evidence"]["parked_on_po"]["count"])
        self.one("0", "parked_on_order", half, [item()], self.GR, parked(None))
        self.one("A", "ready", half, [item()], self.GR, parked("900.00", is_credit_note=True))
        self.one("A", "ready", half, [item()], self.GR, parked("900.00"), parked_blocks_a=False)
        two = [item(po="1"), item(po="2")]
        doc = inv(po_numbers=["1", "2"], lines=[line("1000.00", "100", item="10", po="1")])
        gr = [hist("GR", "1000.00", "100", po="1")]
        self.one("A", "ready", doc, two, gr, parked("900.00", po="2"))  # nothing is billed on PO 2
        self.one("0", "parked_on_order", doc, two, gr, parked("900.00", po="1"))

    def test_bank_account(self):
        def check(printed, record, sheet, expected, **config):
            doc, on_record = inv(vendor_iban=printed), [vendor(accounts=record)]
            r = self.run_core(doc, [item()], self.GR, vendors=on_record, **config)[0]
            self.assertEqual((sheet, expected), (r["sheet"], r["evidence"]["bank_account_check"]))
            return r
        iban = "ES91 2100 0418 4502 0005 1332"
        check("2100-0418-4502-0005-1332", [iban], "A", "match")
        check(iban, ["21000418450200051332"], "A", "match")
        check("0051332", [iban], "0", "differs")  # seven characters prove nothing
        r = check(iban, [], "0", "no_record")
        self.assertEqual(("bank_account_differs", []), (r["reason_code"], r["evidence"]["bank_accounts_on_record"]))
        check(iban, [], "A", "no_record", bank_mismatch_blocks_a=False)
        check(None, [], "A", "not_printed")


class VendorFound(CoreTest):
    def found(self, vendors, items=(), **doc):
        r = self.run_core(inv(**doc), items, vendors=vendors)[0]
        return r["vendor_id"], r["vendor_found_by"]

    def test_each_way(self):
        two = [vendor(accounts=["ES12 3456"]), vendor("V2", "Other SL", "ES2", others=["Ótra, S.L."])]
        self.assertEqual(("V1", "vat"), self.found(two, vendor_vat="de-1.1 1"))
        self.assertEqual(("V1", "bank_account"), self.found(two, vendor_vat="X", vendor_iban="es123456"))
        self.assertEqual(("V2", "name"), self.found(two, vendor_vat=None, vendor_name="OTRA sl"))
        self.assertEqual(("V1", "po"), self.found(two, [item()], vendor_vat=None, vendor_name="Acme Iberia"))
        self.assertEqual((None, None), self.found(two, [item()], vendor_vat=None, vendor_name="Acm Iberia"))

    def test_ambiguous_step_tries_the_next(self):
        twins = [vendor(), vendor("V2", "Acme Services")]
        self.assertEqual(("V2", "name"), self.found(twins, vendor_name="ACME services ltd"))
        same = [vendor(), vendor("V2")]
        self.assertEqual((None, None), self.found(same))
        self.assertEqual(("V1", "po"), self.found(same, [item()]))

class Match(CoreTest):
    """Stations 5 to 7 in every match basis."""
    TWO = (item(), item("20", value="500.00", qty="50"))

    # item basis
    def test_item_quantity_form(self):
        doc = inv(lines=[line("600.00", "60", "10", "10"), line("400.00", "40", "10.00", "20")])
        gr = [hist("GR", "1000.00", "100"), hist("GR", "400.00", "40", "20", doc="52")]
        r = self.one("A", "ready", doc, self.TWO, gr)
        self.basis(r, "item")
        self.assertEqual(["60", "40"], [i["quantity"] for i in r["evidence"]["items"]])
        self.assertEqual(["+52"], r["evidence"]["items"][1]["gr_documents"])
        self.assertEqual("500.00", r["evidence"]["room_after"])
        self.basis(self.one("D", "nothing_received", doc, self.TWO), "item")
        r = self.one("C", "partly_received", doc, self.TWO, gr[:1])
        self.assertEqual(("400.00", "40"), (r["evidence"]["missing_value"], r["evidence"]["missing_quantity"]))
        r = self.one("F", "po_used_up", doc, self.TWO, gr + [hist("IR", "500.00", "50", "20", reference="old")])
        self.assertEqual(("500.00", "0.00", "400.00"),
                         tuple(r["evidence"][k] for k in ("ordered_value", "room", "over_by")))
        self.assertEqual("old", r["evidence"]["posted_against_po"][0]["reference"])
        self.assertEqual("REQ20", r["who_name"])

    def test_item_price_gap(self):
        r = self.one("B", "amount_gap", inv(net="1100.00", lines=[line("1100.00", "100", "11.00", "10")]), self.TWO,
                     [hist("GR", "1000.00", "100")])
        self.basis(r, "item")
        self.assertEqual({"po_item": "10", "po_price": "10.00", "invoice_price": "11.00", "quantity": "100"},
                         r["evidence"]["item_detail"][0])
        self.assertEqual(("100.00", "unexplained", "PG1"),
                         (r["evidence"]["gap"], r["evidence"]["gap_explained_by"], r["who_name"]))

    def test_charge_line_beside_goods_adds_amount_not_quantity(self):
        gr = [hist("GR", "1000.00", "100")]
        for quantity in ("1", None):
            lines = [line("1000.00", "100", "10", "10"), line("50.00", quantity, "50", "10", kind="freight")]
            r = self.one("B", "amount_gap", inv(net="1050.00", lines=lines), self.TWO, gr)
            self.basis(r, "item")
            self.assertEqual("50.00", r["evidence"]["gap"])
            self.assertEqual({"po_item": "10", "po_price": "10.00", "invoice_price": "10.00", "quantity": "100"},
                             r["evidence"]["item_detail"][0])

    def test_item_value_form(self):
        doc = inv(lines=[line(item="10")])
        self.basis(self.one("A", "ready", doc, self.TWO, [hist("GR", "1000.00")]), "item")
        self.basis(self.one("C", "partly_received", doc, self.TWO, [hist("GR", "700.00")]), "item")
        self.basis(self.one("D", "nothing_received", doc, self.TWO), "item")
        self.basis(self.one("B", "amount_gap", inv(net="1200.00", lines=[line("1200.00", item="10")]), self.TWO,
                            [hist("GR", "1000.00")]), "item")

    def test_line_without_po_needs_a_single_valid_po(self):
        items = [item(po="1"), item(po="2")]
        doc = dict(po_numbers=["1", "2"])
        self.basis(self.one("D", "nothing_received", inv(lines=[line(item="10")], **doc), items), "total")
        self.basis(self.one("D", "nothing_received", inv(lines=[line(item="10", po="2")], **doc), items), "item")

    # single item
    def test_single_item_quantity_form(self):
        doc = inv(lines=[line("594.00", "60"), line("396.00", "40")], net="990.00")
        r = self.one("A", "ready", doc, [item()], [hist("GR", "1000.00", "100")])
        self.basis(r, "single_item")
        self.assertEqual("100", r["evidence"]["items"][0]["quantity"])
        r = self.one("C", "partly_received", doc, [item()], [hist("GR", "300.00", "30")])
        self.assertEqual("70", r["evidence"]["missing_quantity"])
        self.assertEqual((10, "GR", "REQ10"), (r["evidence"]["days_waiting"], r["evidence"]["needs"], r["who_name"]))
        self.one("D", "nothing_received", doc, [item()])
        r = self.one("F", "po_used_up", doc, [item()], [hist("GR", "1000.00", "100"), hist("IR", "1000.00", "100")])
        self.assertEqual("Pedido 4500000001 agotado: pedido 1.000,00, ya facturado 1.000,00; esta factura (990,00) "
                         "no cabe.", r["reason_text"])

    def test_single_item_value_form(self):
        self.basis(self.one("A", "ready", inv(), [item()], [hist("GR", "1000.00", "100")]), "single_item")
        r = self.one("C", "partly_received", inv(), [item()], [hist("GR", "300.00", "30")])
        self.assertEqual("700.00", r["evidence"]["missing_value"])
        self.assertIsNone(r["evidence"]["missing_quantity"])
        r = self.one("B", "amount_gap", inv(net="1250.00"), [item()], [hist("GR", "1000.00", "100")])
        self.assertEqual(("1000.00", "250.00"), (r["evidence"]["expected_value"], r["evidence"]["gap"]))

    def test_receipt_without_quantity_uses_values(self):
        doc = inv(lines=[line("1000.00", "100", "10")])
        self.one("A", "ready", doc, [item()], [hist("GR", "1000.00")])

    # steps 1 to 3: lines, charges, pairing
    BOTH = (hist("GR", "1000.00", "100"), hist("GR", "500.00", "50", "20"))

    def test_lines_that_do_not_add_up_are_looked_at_by_hand(self):
        gr = [hist("GR", "1000.00", "100")]
        for lines, billed in (([line("900.00", "90", item="10")], "900,00"), ([line("1000.02")], "1.000,02"),
                              ([line("1100.00"), line("-50.00")], "1.050,00")):
            r = self.one("0", "missing_fields", inv(lines=lines), [item()], gr)
            self.assertIn(f"las líneas suman {billed} y el neto es 1.000,00", r["evidence"]["detail"])
            self.assertEqual("ap", r["who_acts"])
        self.one("0", "credit_note", inv(doc_type="credit_note", lines=[line("900.00")]), [item()])

    def test_paired_by_on_every_sheet(self):
        doc = lambda amount: inv(net=amount, lines=[line(amount, "100", "10.00")])
        items = [item(), item("20", value="500.00", qty="50", unit_price="12.50")]
        gr, ir = hist("GR", "1000.00", "100"), hist("IR", "1000.00", "100")
        for sheet, code, amount, history in (("A", "ready", "1000.00", [gr]), ("B", "amount_gap", "1100.00", [gr]),
                                             ("C", "partly_received", "1000.00", [hist("GR", "400.00", "40")]),
                                             ("D", "nothing_received", "1000.00", []),
                                             ("F", "po_used_up", "1000.00", [gr, ir])):
            self.assertEqual("price", self.one(sheet, code, doc(amount), items, history)["evidence"]["paired_by"])

    def test_position_on_two_pos_is_decided_by_price(self):
        items = [item(po="1"), item(po="2", unit_price="20.00", qty="50")]
        doc = inv(lines=[line("1000.00", "50", "20", "10")], po_numbers=["1", "2"])
        r = self.one("A", "ready", doc, items, [hist("GR", "1000.00", "50", po="2")])
        self.assertEqual(("price", "2"), (r["evidence"]["paired_by"], r["evidence"]["po_number"]))

    def test_carrier_invoice_lines_are_core(self):
        freight = [line("1000.00", kind="freight")]
        r = self.one("A", "ready", inv(lines=freight), [item()], [hist("GR", "1000.00", "100")])
        self.basis(r, "single_item")
        containers = [line("1140.00", "4", "285.00", kind="freight"), line("74.10", kind="surcharge")]
        big, gr = [item(value="5000.00", unit_price="285.00")], [hist("GR", "5000.00", "100")]
        for freight in ("carrier_invoice", "freight_lines"):
            r = self.one("B", "amount_gap", inv(net="1214.10", lines=containers, freight=freight), big, gr)
            self.assertEqual(("surcharge_lines", "74.10"), (r["evidence"]["gap_explained_by"], r["evidence"]["gap"]))
        same_position = [dict(ln, po_item="10") for ln in containers]
        r = self.one("B", "amount_gap", inv(net="1214.10", lines=same_position, freight="carrier_invoice"), big, gr)
        self.assertEqual("surcharge_lines", r["evidence"]["gap_explained_by"])
        only = [line("74.10", kind="surcharge")]
        self.one("A", "ready", inv(net="74.10", lines=only, freight="carrier_invoice"), big, gr)
        self.one("B", "amount_gap", inv(net="148.20", lines=only * 2, freight="carrier_invoice"), big, gr)
        mixed = [line("900.00", kind="service"), line("100.00", kind="freight")]
        gr = [hist("GR", "1000.00", "100")]
        self.one("A", "ready", inv(lines=mixed, freight="carrier_invoice"), [item()], gr)
        self.one("B", "amount_gap", inv(lines=mixed), [item()], gr)

    # items stand on their own
    def test_one_item_never_pays_for_another(self):
        doc = inv(net="600.00", lines=[line("300.00", item="10"), line("300.00", item="20")])
        r = self.one("C", "partly_received", doc, self.TWO, self.BOTH[:1])
        self.assertEqual(("300.00", "REQ20"), (r["evidence"]["missing_value"], r["who_name"]))
        doc = inv(net="610.00", lines=[line("10.00", item="10"), line("600.00", item="20")])
        r = self.one("B", "amount_gap", doc, self.TWO, self.BOTH)
        self.assertEqual("510.00", r["evidence"]["expected_value"])

    def test_total_ignores_what_was_received_beyond_the_order(self):
        gr = [hist("GR", "1400.00", "140"), hist("GR", "500.00", "50", "20")]
        r = self.one("B", "amount_gap", inv(net="1600.00"), self.TWO, gr)
        self.assertEqual("1500.00", r["evidence"]["expected_value"])

    def test_quantity_form_needs_the_value_room_too(self):
        history = [hist("GR", "1000.00", "100"), hist("IR", "900.00", "50")]
        r = self.one("F", "po_used_up", inv(net="500.00", lines=[line("500.00", "50")]), [item()], history)
        self.assertEqual(("400.00", "0"), (r["evidence"]["over_by"], r["evidence"]["over_by_quantity"]))
        self.assertNotIn("agotado", r["reason_text"])

    def test_free_item(self):
        items = [item(), item("20", value="0.00", qty="5", unit_price="0.00")]
        lines = lambda amount, qty: [line("1000.00", "100", item="10"), line(amount, qty, item="20")]
        gr = [hist("GR", "1000.00", "100"), hist("GR", "0.00", "5", "20")]
        self.one("A", "ready", inv(lines=lines("0.00", "5")), items, gr)
        self.one("A", "ready", inv(lines=lines("0.00", None)), items, gr)
        self.one("B", "amount_gap", inv(net="1050.00", lines=lines("50.00", "5")), items, gr)
        self.one("B", "amount_gap", inv(net="1050.00", lines=lines("50.00", None)), items, gr)
        self.one("B", "amount_gap", inv(net="50.00", lines=[line("50.00", item="20")]), items, gr)

    def test_missing_value_is_never_more_than_can_be_received(self):
        r = self.one("C", "partly_received", inv(net="5000.00"), [item()], [hist("GR", "400.00", "40")])
        self.assertEqual("600.00", r["evidence"]["missing_value"])

    def test_receipts_and_reversals_carry_their_sign(self):
        gr = [hist("GR", "1000.00", "100", doc="1"), hist("GR", "-1000.00", "-100", doc="2"),
              hist("GR", "1000.00", "100", doc="3")]
        r = self.one("A", "ready", inv(), [item()], gr)
        self.assertEqual(["+1", "-2", "+3"], r["evidence"]["items"][0]["gr_documents"])

    def test_a_cent_in_the_lines_does_not_hide_a_shortage(self):
        lines = [line("500.00", item="10"), line("500.01", item="20")]
        gr = [hist("GR", "1000.00", "100"), hist("GR", "499.99", "49", "20")]
        items = [item(), item("20", value="499.99", qty="50")]
        self.one("B", "amount_gap", inv(lines=lines), items, gr)

    def test_a_without_proof_stops_the_run(self):
        original = Case.station_6_is_received
        Case.station_6_is_received = lambda case: None
        try:
            with self.assertRaisesRegex(InputError, "document d1.*without proof"):
                self.run_core(inv(lines=[line("1000.00", "100")]), [item()])
        finally:
            Case.station_6_is_received = original

    # more than ordered
    def test_quantity_over_the_order_is_used_up(self):
        gr = [hist("GR", "1200.00", "120")]
        r = self.one("F", "po_used_up", inv(net="1200.00", lines=[line("1200.00", "120", "10")]), [item()], gr)
        self.assertEqual(("20", "200.00"), (r["evidence"]["over_by_quantity"], r["evidence"]["over_by"]))
        self.assertIn("posición 10: cantidad facturada 120, quedan por facturar 100", r["evidence"]["notes"])
        self.assertNotIn("agotado", r["reason_text"])
        exact = inv(lines=[line("1000.00", "100", "10")])
        self.one("A", "ready", exact, [item()], gr)
        self.one("F", "po_used_up", exact, [item()], gr + [hist("IR", "10.00", "1")])
        self.one("F", "po_used_up", exact, [item(gr_required=False)], [hist("IR", "10.00", "1")])
        two = inv(lines=[line("400.00", "40", "10", "10"), line("600.00", "60", "10", "20")])
        r = self.one("F", "po_used_up", two, self.TWO)
        self.assertEqual(("10", "REQ20", "100.00"),
                         (r["evidence"]["over_by_quantity"], r["who_name"], r["evidence"]["over_by"]))

    def test_value_over_the_order_is_a_gap(self):
        r = self.one("B", "amount_gap", inv(net="1200.00"), [item()], [hist("GR", "1200.00", "120")])
        self.assertEqual(("1000.00", "200.00"), (r["evidence"]["expected_value"], r["evidence"]["gap"]))
        self.one("A", "ready", inv(), [item()], [hist("GR", "1200.00", "120")])

    def test_quantity_without_unit_price(self):
        doc = inv(lines=[line("600.00", "60"), line("400.00", "40", "11.00")])
        r = self.one("C", "partly_received", doc, [item()], [hist("GR", "300.00", "30")])
        self.assertEqual("70", r["evidence"]["missing_quantity"])

    def test_other_unit_uses_values(self):
        gr = [hist("GR", "1000.00", "100")]
        bags = [line("1000.00", "4", "250.00", unit="bag")]
        dearer = [line("1100.00", "4", "275.00", unit="bag")]
        r = self.one("A", "ready", inv(lines=bags), [item(unit="KG")], gr)
        self.assertTrue(any("bag" in n for n in r["evidence"]["notes"]))
        self.assertEqual("1000.00", self.one("B", "amount_gap", inv(net="1100.00", lines=dearer), [item(unit="KG")],
                                              gr)["evidence"]["expected_value"])
        for unit, po_unit in (("kg", "KG"), (None, "KG"), ("bag", None)):
            same = [line("1000.00", "101", "10", unit=unit)]
            self.one("F", "po_used_up", inv(lines=same), [item(unit=po_unit)], gr)

    def test_equivalent_unit_codes(self):
        gr = [hist("GR", "1000.00", "100")]
        def form(printed, ordered, **config):
            doc = inv(lines=[line("1000.00", "100", unit=printed)])
            return self.one("A", "ready", doc, [item(unit=ordered)], gr, **config)["evidence"]["notes"]
        for printed, ordered in (("H87", "EA"), ("c62", "ST"), ("KGM", "KG"), ("XX", "xx"), ("TNE", "to")):
            self.assertEqual([], form(printed, ordered))
        for printed, ordered in (("H87", "KG"), ("XX", "EA"), ("G", "KG"), ("UD", "EA")):
            self.assertIn(printed, " ".join(form(printed, ordered)))
        self.assertEqual([], form("UD", "EA", unit_synonyms=[["ud", "H87"], ["XX", "YY"]]))
        self.assertEqual([], form("XX", "YY", unit_synonyms=[["ud", "H87"], ["XX", "YY"]]))
        over = inv(net="1010.00", lines=[line("1010.00", "101", unit="H87")])
        self.one("F", "po_used_up", over, [item(unit="EA")], gr)  # compared by quantity

    def test_bank_mismatch_keeps_it_off_sheet_a(self):
        gr, known = [hist("GR", "1000.00", "100")], [vendor(accounts=["ES11 22"])]
        first, second = (inv(d, vendor_iban=iban, received_at=f"2026-12-1{n}T09:00:00")
                         for n, (d, iban) in enumerate((("a", "ES99 00"), ("b", "ES1122"))))
        blocked, ready = self.run_core([first, second], [item()], gr, vendors=known)
        self.assertEqual(("0", "bank_account_differs", 7),
                         (blocked["sheet"], blocked["reason_code"], blocked["station"]))
        self.assertEqual("A", ready["sheet"])  # the blocked one took nothing
        self.assertNotIn("taken_by_earlier", ready["evidence"])
        self.assertEqual(("ES99 00", ["ES11 22"]), (blocked["evidence"]["bank_account_printed"],
                                                    blocked["evidence"]["bank_accounts_on_record"]))
        self.assertEqual([], [k for k in EVIDENCE["A"] if k not in blocked["evidence"]])
        self.assertIn("(ES99 00) no está en la ficha del proveedor", blocked["reason_text"])
        kw = dict(vendors=known, bank_mismatch_blocks_a=False)
        r = self.one("A", "ready", first, [item()], gr, **kw)
        self.assertEqual("differs", r["evidence"]["bank_account_check"])
        self.one("D", "nothing_received", first, [item()], vendors=known)

    def test_limit_too_small_is_used_up(self):
        items = [item(item_category="limit", qty=None, unit_price=None, value="5000.00")]
        past = [hist("SES", "5000.00"), hist("IR", "4300.00")]
        r = self.one("F", "po_used_up", inv(net="1215.00"), items, past)
        self.assertEqual(("700.00", "515.00"), (r["evidence"]["room"], r["evidence"]["over_by"]))
        self.assertNotIn("agotado", r["reason_text"])
        self.one("A", "ready", inv(net="700.01"), items, past)
        self.one("F", "po_used_up", inv(net="700.02"), items, past)
        lines = [line("700.00", kind="service"), line("15.00", kind="freight")]
        # SPEC station 5: a limit has to carry the whole net, charges included (decided 2026-12-24 after review)
        self.one("F", "po_used_up", inv(net="715.00", lines=lines), items, past)
        self.one("B", "amount_gap", inv(net="1215.00"), [item(value="5000.00")], past)

    def test_items_are_never_netted(self):
        r = self.one("B", "amount_gap", inv(net="600.00"), self.TWO, [
            hist("GR", "1000.00", "100"), hist("GR", "500.00", "50", "20"), hist("IR", "1300.00", "130")])
        self.assertEqual("500.00", r["evidence"]["expected_value"])

    # total
    def test_total(self):
        self.basis(self.one("D", "nothing_received", inv(), self.TWO), "total")
        self.basis(self.one("C", "partly_received", inv(), self.TWO, [hist("GR", "400.00", "40", "20")]), "total")
        r = self.one("C", "partly_received", inv(net="1200.00"), self.TWO, [hist("GR", "1000.00", "100")])
        self.assertEqual(("200.00", "REQ20"), (r["evidence"]["missing_value"], r["who_name"]))
        r = self.one("A", "ready", inv(net="1500.00"), self.TWO, self.BOTH, language="en")
        self.basis(r, "total")
        self.assertIsNone(r["evidence"]["paired_by"])
        self.assertIn("PO has 2 active items; compared on totals", r["evidence"]["notes"])
        full = [hist("GR", "1000.00", "100"), hist("GR", "500.00", "50", "20")]
        self.basis(self.one("B", "amount_gap", inv(net="1600.00"), self.TWO, full), "total")
        self.basis(self.one("F", "po_used_up", inv(), self.TWO,
                            [hist("IR", "1000.00", "100"), hist("IR", "500.00", "50", "20")]), "total")

    def test_several_pos_together(self):
        items = [item(po="1", value="600.00"), item(po="2", value="400.00")]
        gr = [hist("GR", "600.00", po="1"), hist("GR", "400.00", po="2")]
        r = self.one("A", "ready", inv(po_numbers=["1", "2", "2"]), items, gr)
        self.assertEqual("1, 2", r["evidence"]["po_number"])
        self.one("C", "partly_received", inv(po_numbers=["1", "2"]), items, gr[:1])

    # special items
    def test_service_po(self):
        items = [item(item_category="service", qty="1", unit_price="1000.00")]
        doc = inv(lines=[line("1000.00", "1", "1000.00", kind="service")])
        r = self.one("D", "nothing_received", doc, items)
        self.assertEqual("SES", r["evidence"]["needs"])
        self.assertIn("hoja de servicios", r["reason_text"])
        self.one("A", "ready", doc, items, [hist("SES", "1000.00", "1")])

    def test_limit_item_uses_values(self):
        items = [item(item_category="limit", qty=None, unit_price=None, value="5000.00")]
        doc = inv(lines=[line("1000.00", "1", "1000.00", kind="service")])
        self.one("A", "ready", doc, items, [hist("SES", "1000.00")])
        self.one("C", "partly_received", doc, items, [hist("SES", "400.00")])
        self.one("D", "nothing_received", doc, items)

    def test_no_receipt_required(self):
        items = [item(gr_required=False)]
        self.one("A", "ready", inv(), items)
        self.one("A", "ready", inv(lines=[line("1000.00", "100", "10")]), items)
        r = self.one("B", "amount_gap", inv(net="1000.02"), items)
        self.assertEqual("1000.00", r["evidence"]["expected_value"])
        self.one("F", "po_used_up", inv(), items, [hist("IR", "1000.00", "100")])

    def test_partial_billing_is_ready(self):
        r = self.one("A", "ready", inv(net="250.00"), [item()], [hist("GR", "1000.00", "100")])
        self.assertEqual("750.00", r["evidence"]["room_after"])
        self.one("A", "ready", inv(net="250.00", lines=[line("250.00", "25", "10")]), [item()],
                 [hist("GR", "1000.00", "100")])

    def test_reversals_cancel(self):
        gr = [hist("GR", "1000.00", "100"), hist("GR", "-1000.00", "-100", doc="5000000002")]
        self.one("D", "nothing_received", inv(), [item()], gr)
        ir = [hist("GR", "1000.00", "100"), hist("IR", "1000.00", "100"), hist("IR", "-1000.00", "-100")]
        self.one("A", "ready", inv(), [item()], ir)

    # freight
    def test_freight_explains_the_gap(self):
        gr = [hist("GR", "1000.00", "100")]
        goods, freight = line("1000.00", "100", "10"), line("50.00", kind="freight", text="Porte")
        for lines in ([goods, freight], [line("1000.00"), freight]):
            r = self.one("B", "amount_gap", inv(net="1050.00", lines=lines, freight="freight_lines"), [item()], gr)
            self.assertEqual("freight_lines", r["evidence"]["gap_explained_by"])
            self.assertEqual([{"text": "Porte", "amount": "50.00", "kind": "freight"}],
                             r["evidence"]["unpaired_charges"])
        dearer = line("1030.00", "100", "10.30")
        r = self.one("B", "amount_gap", inv(net="1080.00", lines=[dearer, freight]), [item()], gr)
        self.assertEqual("unexplained", r["evidence"]["gap_explained_by"])
        self.assertIn("transporte", r["reason_text"])
        r = self.one("B", "amount_gap", inv(net="1080.00", lines=[line("1080.00", "100")]), [item()], gr)
        self.assertEqual("unexplained", r["evidence"]["gap_explained_by"])
        self.assertNotRegex(r["reason_text"], "transporte|recargo")
        surcharge = line("30.00", kind="surcharge")
        r = self.one("B", "amount_gap", inv(net="1080.00", lines=[goods, freight, surcharge]), [item()], gr)
        self.assertEqual("freight_and_surcharge_lines", r["evidence"]["gap_explained_by"])
        r = self.one("B", "amount_gap", inv(net="1030.00", lines=[goods, surcharge]), [item()], gr)
        self.assertEqual("surcharge_lines", r["evidence"]["gap_explained_by"])

    def test_freight_does_not_make_it_partly_received(self):
        lines = [line("500.00"), line("50.00", kind="freight")]
        r = self.one("B", "amount_gap", inv(net="550.00", lines=lines), [item()], [hist("GR", "500.00", "50")])
        self.assertEqual("freight_lines", r["evidence"]["gap_explained_by"])

    # cents
    def test_cents(self):
        gr = [hist("GR", "1000.00", "100")]
        for lines in ([], [line("1000.01", "100")]):
            self.one("A", "ready", inv(net="1000.01", lines=lines), [item()], gr)
        for lines in ([], [line("1000.02", "100")]):
            self.one("B", "amount_gap", inv(net="1000.02", lines=lines), [item()], gr)
        self.one("F", "po_used_up", inv(), [item()], gr + [hist("IR", "999.99", "99")])
        self.one("A", "ready", inv(net="0.02"), [item()], gr + [hist("IR", "999.98", "99")])

    # parked
    def test_parked_switch(self):
        gr, off = [hist("GR", "1000.00", "100")], dict(parked_blocks_a=False)
        parked = [sap("other", "parked", po_number="4500000001", net_amount="1000.00", gross_amount="1210.00")]
        r = self.one("A", "ready", inv(), [item()], gr, parked, **off)
        self.assertEqual((1, "1000.00"),
                         (r["evidence"]["parked_on_po"]["count"], r["evidence"]["parked_on_po"]["total"]))
        self.assertEqual([{"reference": "other", "doc_number": "5100000001", "net_amount": "1000.00",
                           "gross_amount": "1210.00", "currency": None}], r["evidence"]["parked_on_po"]["documents"])
        self.one("F", "po_used_up", inv(), [item()], gr, parked, count_parked_as_invoiced=True)
        half = [sap("other", "parked", po_number="4500000001", net_amount="500.00")]
        by_quantity = inv(lines=[line("1000.00", "100")])
        self.one("A", "ready", by_quantity, [item()], gr, half, **off)
        self.one("B", "amount_gap", by_quantity, [item()], gr, half, count_parked_as_invoiced=True)

    def test_parked_is_spread_in_whole_cents(self):
        items = [item(str(n), value="100.00") for n in (10, 20, 30)]
        gr = [hist("GR", "100.00", number=str(n)) for n in (10, 20, 30)]
        parked = [sap("other", "parked", po_number="4500000001", net_amount="100.00")]
        kw = dict(count_parked_as_invoiced=True)
        self.one("A", "ready", inv(net="200.01"), items, gr, parked, **kw)
        r = self.one("B", "amount_gap", inv(net="200.02"), items, gr, parked, **kw)
        self.assertEqual("200.00", r["evidence"]["expected_value"])


class SameRun(CoreTest):
    """Several invoices on one PO in the same run."""
    GR = (hist("GR", "1000.00", "100"),)

    def pair(self, lines=lambda net, qty: [], **over):
        docs = []
        for doc_id, day in (("x", "14"), ("y", "13")):
            docs.append(inv(doc_id, received_at=f"2026-12-{day}T09:00:00", lines=lines("1000.00", "100"), **over))
        return docs

    def test_the_older_takes_the_receipt_in_both_orders(self):
        by_quantity = lambda net, qty: [line(net, qty, "10")]
        for lines in (lambda net, qty: [], by_quantity):
            x, y = self.pair(lines)
            for docs in ([x, y], [y, x]):
                r = {row["doc_id"]: row for row in self.run_core(docs, [item()], self.GR)}
                self.assertEqual(("A", "F"), (r["y"]["sheet"], r["x"]["sheet"]))
                self.assertEqual([{"doc_id": "y", "value": "1000.00"}], r["x"]["evidence"]["taken_by_earlier"])
                self.assertNotIn("taken_by_earlier", r["y"]["evidence"])
                self.assertIn("ya facturado 1.000,00 (incluye 1.000,00 de facturas anteriores", r["x"]["reason_text"])
                self.assertIn("una factura anterior de esta tanda se lleva parte de la entrada",
                              r["x"]["evidence"]["notes"])
        x, y = ({**d, "received_at": "2026-12-14T09:00:00"} for d in self.pair())
        self.assertEqual(["A", "F"], [r["sheet"] for r in self.run_core([x, y], [item()], self.GR)])

    def docs(self, nets, with_lines, **over):
        return [inv(f"d{n}", f"{net}.00", received_at=f"2026-12-{10 + n}T09:00:00",
                    lines=[line(f"{net}.00", str(net // 10), "10")] if with_lines else [], **over)
                for n, net in enumerate(nets)]

    def test_the_third_still_fits(self):
        for with_lines in (True, False):
            results = self.run_core(self.docs([500, 300, 200, 100], with_lines), [item()], self.GR)
            self.assertEqual(["A", "A", "A", "F"], [r["sheet"] for r in results])
            self.assertEqual(["500.00", "300.00"], [t["value"] for t in results[2]["evidence"]["taken_by_earlier"]])

    def test_only_sheet_a_takes(self):
        for with_lines in (True, False):
            results = self.run_core(self.docs([800, 500], with_lines), [item()], [hist("GR", "500.00", "50")])
            self.assertEqual(["C", "A"], [r["sheet"] for r in results])
            self.assertNotIn("taken_by_earlier", results[1]["evidence"])

    def test_value_form_then_quantity_form(self):
        docs = self.docs([600], False) + self.docs([0, 600], True)[1:]
        results = self.run_core(docs, [item(value="2000.00", qty="200")], self.GR)
        self.assertEqual(["A", "C"], [r["sheet"] for r in results])
        self.assertEqual(("400.00", "20"), tuple(results[1]["evidence"][k]
                                                 for k in ("received_not_invoiced", "missing_quantity")))
        dearer = inv("z", "440.00", received_at="2026-12-20T09:00:00", lines=[line("440.00", "40", "11.00")])
        results = self.run_core([*self.docs([300], False), dearer], [item(value="2000.00", qty="200")], self.GR)
        self.assertEqual(["A", "B"], [r["sheet"] for r in results])  # the price gap stays visible
        self.assertEqual("40.00", results[1]["evidence"]["gap"])

    def test_derived_quantity_has_no_rounding_noise(self):
        third = item(value="100.00", qty="3", unit_price="33.333")
        docs = [inv("a", "33.33"), inv("b", "66.67", received_at="2026-12-20T09:00:00", lines=[line("66.67", "2")])]
        results = self.run_core(docs, [third], [hist("GR", "100.00", "3")])
        self.assertEqual(["A", "A"], [r["sheet"] for r in results])

    def test_a_real_gap_stays_a_gap_after_an_earlier_invoice(self):
        docs = [*self.docs([400], False), inv("z", "1100.00", received_at="2026-12-20T09:00:00")]
        self.assertEqual(["A", "B"], [r["sheet"] for r in self.run_core(docs, [item()], self.GR)])

    def test_two_carrier_invoices_do_not_share_one_receipt(self):
        x, y = self.pair(lambda net, qty: [line(net, kind="freight")])
        self.assertEqual(["F", "A"], [r["sheet"] for r in self.run_core([x, y], [item()], self.GR)])

    def test_total_takes_everything_available(self):
        items = [item(value="300.00", qty="30"), item("20", value="500.00", qty="50")]
        gr = [hist("GR", "300.00", "30"), hist("GR", "500.00", "50", "20")]
        on_20 = inv("z", "500.00", received_at="2026-12-20T09:00:00", lines=[line("500.00", item="20")])
        results = self.run_core([*self.docs([800], False), on_20], items, gr)
        self.assertEqual(["A", "F"], [r["sheet"] for r in results])
        self.assertEqual([{"doc_id": "d0", "value": "500.00"}], results[1]["evidence"]["taken_by_earlier"])

    def test_no_gap_without_the_earlier_invoice_is_f(self):
        docs = [*self.docs([400], False), inv("z", "1000.00", received_at="2026-12-20T09:00:00")]
        late = self.run_core(docs, [item()], self.GR)[1]
        self.assertEqual(("F", 7, "400.00"), (late["sheet"], late["station"], late["evidence"]["over_by"]))
        self.assertIn("una factura anterior de esta tanda ha usado el pedido", late["evidence"]["notes"])
        self.assertIn("(incluye 400,00 de", late["reason_text"])

    def test_candidates_show_the_room_left(self):
        docs = [inv("p", "1.00", po_numbers=[], received_at="2026-12-01T09:00:00"), *self.docs([400], False),
                inv("q", "1.00", po_numbers=[], received_at="2026-12-20T09:00:00")]
        first, _, last = self.run_core(docs, [item()], self.GR)
        self.assertEqual(["1000.00", "600.00"],
                         [r["evidence"]["vendor_open_pos"][0]["room"] for r in (first, last)])


class InputAndOutput(CoreTest):
    def fails(self, words, tables=None, config=None):
        base = {"invoices": [inv()], "po_items": [item()], "po_history": [], "sap_invoices": [], "vendors": [vendor()]}
        with self.assertRaises(InputError) as caught:
            classify({**base, **(tables or {})}, config)
        for word in words:
            self.assertIn(word, str(caught.exception))

    def test_bad_input_names_table_row_and_field(self):
        self.fails(["invoices[0].net_amount"], {"invoices": [inv(net=10.0)]})
        self.fails(["invoices[0].invoice_date"], {"invoices": [inv(invoice_date="2026-02-30")]})
        self.fails(["po_items[1].vendor_id"], {"po_items": [item(), item("20", vendor_id="V9")]})
        self.fails(["po_items[1].po_item"], {"po_items": [item(), item("0010")]})
        self.fails(["leading zeros"], {"po_items": [item(), item(po="04500000001")]})
        self.fails(["po_history[0].value"], {"po_history": [hist("GR", None)]})
        self.fails(["vendors"], {"vendors": None})
        self.fails(["extra"], {"extra": []})

    def test_config(self):
        self.fails(["tolerance", "known"], config={"tolerance": 5})
        self.fails(["config.as_of"], config={"as_of": "24/12/2026"})
        self.fails(["config.cent"], config={"cent": "x"})
        self.fails(["config.language"], config={"language": "fr"})
        self.fails(["config.min_type_confidence"], config={"min_type_confidence": True})
        self.fails(["config.bank_mismatch_blocks_a"], config={"bank_mismatch_blocks_a": "no"})
        self.fails(["config.key_fields", "colour"], config={"key_fields": ["colour"]})
        self.fails(["config.sap_reference_prefixes"], config={"sap_reference_prefixes": ["-"]})
        self.fails(["config.sap_reference_prefixes"], config={"sap_reference_prefixes": "RE"})
        for wrong in ("EA", [["EA", 1]], [[]], ["EA"]):
            self.fails(["config.unit_synonyms"], config={"unit_synonyms": wrong})
        self.assertEqual(Decimal("0.01"), make_config().cent)

    def test_cleaning(self):
        self.assertEqual("AB12", clean_reference("00ab-1 2/_."))
        self.assertEqual("ES12", clean_id("es 1-2."))
        self.assertEqual("muller sohne", clean_name("Müller & Söhne GmbH & Co. KG"))
        for name in ("Acme B.V.", "ACME BV", "Acme, bv", "Acme B. V.", "acme S A"):
            self.assertEqual("acme", clean_name(name))

    def test_initials_and_legal_forms(self):
        for name in ("Nordhavn A/S", "Nordhavn AS", "NORDHAVN a.s.", "Nordhavn S.p.A.", "Nordhavn SpA"):
            self.assertEqual("nordhavn", clean_name(name))
        self.assertEqual("lopez y cia", clean_name("López S.A. y Cía"))
        self.assertEqual("s a acme", clean_name("S A Acme"))
        self.assertEqual("acme x y", clean_name("Acme X Y"))

    def test_labels_have_the_same_keys_and_fields(self):
        def shape(node):
            if isinstance(node, dict):
                return {k: shape(v) for k, v in node.items()}
            return sorted(name for _, name, _, _ in string.Formatter().parse(node) if name)
        self.assertEqual(shape(reasons.LABELS["es"]), shape(reasons.LABELS["en"]))
        codes = next(f["values"] for f in SPEC["results"]["fields"] if f["name"] == "reason_code")
        self.assertEqual(set(codes), set(reasons.LABELS["es"]["reasons"]))

    def test_amount_format(self):
        self.assertEqual("-1.234.567,80", reasons.format_amount("-1234567.80", "es"))
        self.assertEqual("10,000.00", reasons.format_amount("10000.00", "en"))

    def test_cli_and_same_output_twice(self):
        tables = {"invoices": [inv(), inv("d2", vendor_name="Ñandú", vendor_vat=None)], "po_items": [item()],
                  "po_history": [hist("GR", "1000.00", "100")], "sap_invoices": [], "vendors": [vendor()]}
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name, rows in tables.items():
                (folder / f"{name}.json").write_text(json.dumps(rows), encoding="utf-8")
            (folder / "cfg.json").write_text(json.dumps({**AS_OF, "language": "en"}), encoding="utf-8")
            out, err = io.StringIO(), io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
            args = ["--tables", tmp, "--config", str(folder / "cfg.json"), "--out"]
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.assertEqual(0, cli.main([*args, str(folder / "r1.json")]))
                self.assertEqual(0, cli.main([*args, str(folder / "r2.json")]))
                old = [{k: v for k, v in row.items() if k != "conflicting_fields"} for row in tables["invoices"]]
                (folder / "invoices.json").write_text(json.dumps(old), encoding="utf-8")
                self.assertEqual(2, cli.main([*args, str(folder / "r3.json")]))
                (folder / "invoices.json").write_text(json.dumps(tables["invoices"]), encoding="utf-8")
                (folder / "vendors.json").write_text("[{}]", encoding="utf-8")
                self.assertEqual(2, cli.main([*args, str(folder / "r3.json")]))
            self.assertEqual((folder / "r1.json").read_bytes(), (folder / "r2.json").read_bytes())
            self.assertFalse((folder / "r3.json").exists())
            err.seek(0)
            self.assertIn("vendors[0]: field vendor_id is missing", err.read())
            self.assertIn("A: 1\n", out.getvalue())
            self.assertIn("0: 1\n", out.getvalue())  # the supplier of the second one is unknown


if __name__ == "__main__":
    unittest.main()
