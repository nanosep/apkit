"""The lab World as contract tables: valid, complete, and equal to the World to the cent.

    python -m unittest tests.test_lab_adapter
"""
import json
import os
import tempfile
import unittest
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from adapters.lab.world_to_tables import main
from contracts.validate import validate_table

DEFAULT = Path(__file__).resolve().parents[4] / "pp1_lab" / "world" / "world.json"
WORLD = Path(os.environ.get("PP1_WORLD", DEFAULT))
TABLES = ("po_items", "po_history", "sap_invoices", "vendors", "companies")
CENT = Decimal("0.01")


@unittest.skipUnless(WORLD.exists(), "the lab World is not on this computer (set PP1_WORLD)")
class LabAdapter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.world = json.loads(WORLD.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as folder:
            assert main(["--world", str(WORLD), "--out", folder]) == 0
            cls.t = {n: json.loads((Path(folder) / f"{n}.json").read_text(encoding="utf-8")) for n in TABLES}
        cls.value, cls.quantity = defaultdict(Decimal), defaultdict(Decimal)
        for h in cls.t["po_history"]:
            kind = "invoiced" if h["event"] == "IR" else "received"
            key = (h["po_number"], h["po_item"], kind)
            cls.value[key] += Decimal(h["value"])
            cls.quantity[key] += Decimal(h["quantity"] or 0)

    def lines(self):
        for po in self.world["purchase_orders"]:
            for line in po["lines"]:
                yield po, line

    def test_tables_validate(self):
        for name in TABLES:
            self.assertEqual(validate_table(name, self.t[name]), [], name)

    def test_no_row_lost(self):
        self.assertEqual(len(self.t["po_items"]), sum(1 for _ in self.lines()))
        for name, source in (("sap_invoices", "invoice_register"), ("vendors", "vendors"),
                             ("companies", "company_codes")):
            self.assertEqual(len(self.t[name]), len(self.world[source]), name)
        self.assertEqual({(i["po_number"], i["po_item"]) for i in self.t["po_items"]},
                         {(p["po_number"], str(l["line"])) for p, l in self.lines()})

    def test_every_line_reconciles(self):
        withheld = []
        for po, line in self.lines():
            key, price = (po["po_number"], str(line["line"])), Decimal(line["unit_price"])
            received = Decimal(line["received_quantity"])
            if po["kind"] == "service" and line["service_entry_accepted"] is not True:
                if received:
                    withheld.append(po["po_number"])
                received = Decimal(0)
            for kind, quantity in (("received", received), ("invoiced", Decimal(line["invoiced_quantity"]))):
                self.assertLessEqual(abs(self.value[(*key, kind)] - quantity * price), CENT / 2, (key, kind))
                if po["value_limit"] is None:
                    self.assertEqual(self.quantity[(*key, kind)], quantity, (key, kind))
        # The one line where the World counts work as done but its entry sheet is not accepted.
        self.assertEqual(withheld, ["4500038037"])

    def test_invoiced_to_date_differs_only_by_posted_credit_notes(self):
        credits = defaultdict(int)
        for e in self.world["invoice_register"]:
            if e["kind"] == "credit_note" and e["status"] in ("posted", "paid") and e["po_number"]:
                credits[e["po_number"]] += 1
        for po in self.world["purchase_orders"]:
            invoiced = sum(self.value[(po["po_number"], str(l["line"]), "invoiced")] for l in po["lines"])
            gap = invoiced - Decimal(po["invoiced_to_date"])
            if credits[po["po_number"]]:
                self.assertGreater(gap, 0, po["po_number"])
            else:
                self.assertLessEqual(abs(gap), CENT, po["po_number"])

    def test_every_invoice_row_names_a_booked_invoice(self):
        booked = {(e["po_number"], e["invoice_number"]) for e in self.world["invoice_register"]
                  if e["status"] in ("posted", "paid") and e["kind"] == "invoice"}
        for h in self.t["po_history"]:
            if h["event"] == "IR":
                self.assertIn((h["po_number"], h["reference"]), booked)


if __name__ == "__main__":
    unittest.main()
