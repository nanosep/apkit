"""python -m unittest tests.test_work_adapters -v     (invented data only)"""
import contextlib
import datetime as dt
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "adapters" / "work"), str(ROOT / "tools")]
import discover  # noqa: E402
import sap_guard as sg  # noqa: E402
import table_from_export as tfe  # noqa: E402
from contracts.validate import validate_table  # noqa: E402

MAPPINGS = ROOT / "adapters" / "work" / "mappings"


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="work adapters "))  # a space in the path on purpose
        self.addCleanup(shutil.rmtree, self.dir, True)

    def text(self, name, content, encoding="utf-8"):
        path = self.dir / name
        path.write_bytes(content.encode(encoding))
        return path

    def xlsx(self, name, rows):
        book = openpyxl.Workbook()
        for r in rows:
            book.active.append(r)
        book.save(self.dir / name)
        return self.dir / name


HISTORY = {"table": "po_history", "row_key": ["po_number", "po_item"], "fields": {
    "po_number": {"from": ["EBELN", "Documento de compras"], "transform": "strip_zeros"},
    "po_item": {"from": ["EBELP", "Posición"], "transform": "strip_zeros"},
    "event": {"from": ["VGABE", "Clase"], "lookup": {"1": "GR", "2": "IR"}},
    "doc_number": {"from": ["BELNR", "Documento"], "optional": True},
    "posting_date": {"from": ["BUDAT", "Fecha contab."]},
    "quantity": {"from": ["MENGE", "Cantidad"]},
    "value": {"from": ["WRBTR", "Importe"]},
    "reference": {"from": ["XBLNR", "Referencia"], "optional": True}}}
HEAD = ["EBELN", "EBELP", "VGABE", "BUDAT", "MENGE", "WRBTR"]


class Values(unittest.TestCase):
    def test_numbers(self):
        for text, style, want in [("1.234,56", "eu", "1234.56"), ("1,234.56", "us", "1234.56"), ("1 234,56", "eu", "1234.56"),
                                  ("1\u00a0234,56", "eu", "1234.56"), ("1'234.56", "us", "1234.56"), ("123,45-", "eu", "-123.45"),
                                  ("-123.45", "us", "-123.45"), ("1.000", "eu", "1000"), ("1.000", "us", "1"),
                                  ("12", None, "12"), ("0,00-", "eu", "0"), (1234.5, None, "1234.50"), (0.0001, None, "0.0001"),
                                  ("1.234.567,8", "eu", "1234567.80"), ("", "eu", None)]:
            with self.subTest(text=text, style=style):
                n = tfe.parse_number(text, style)
                self.assertEqual(None if n is None else tfe.decimal_text(n), want)
        for text, style in [("1.234", None), ("1,234.56", "eu"), ("1.234,56", "us"), ("abc", "eu"), ("12,34,5", "eu"), ("-", "eu")]:
            with self.subTest(bad=text), self.assertRaises(tfe.CellError):
                tfe.parse_number(text, style)

    def test_dates(self):
        for value, style, want in [("31.12.2026", None, "2026-12-31"), ("12/31/2026", "mdy", "2026-12-31"),
                                   ("03/04/2026", "dmy", "2026-04-03"), ("2026-12-31", None, "2026-12-31"),
                                   ("20261231", None, "2026-12-31"), (46387, None, "2026-12-31"), ("46387", None, "2026-12-31"),
                                   (dt.datetime(2026, 12, 31), None, "2026-12-31"), ("00.00.0000", None, None),
                                   ("00/00/0000", None, None), ("", None, None)]:
            with self.subTest(value=value):
                self.assertEqual(tfe.parse_date(value, style), want)
        for value in ("03/04/2026", "31.02.2026", "soon"):
            with self.subTest(bad=value), self.assertRaises(tfe.CellError):
                tfe.parse_date(value, None)

    def test_flags_and_ids(self):
        self.assertEqual([tfe.parse_flag(v) for v in ("X", "", None, True, "Sí")], [True, False, False, True, True])
        with self.assertRaises(tfe.CellError):
            tfe.parse_flag("L")
        self.assertEqual([tfe.strip_zeros(v) for v in ("00010", "0000", "V001")], ["10", "0", "V001"])
        with self.assertRaises(tfe.CellError):
            tfe.strip_zeros("4,5E+09")


class Files(Case):
    WANT = [("4500000001", "10", "GR", "2026-12-31", "1234.50", "10000"), ("4500000001", "10", "GR", "2026-01-15", "-2", "-123.45")]

    def check(self, path, **extra):
        loader = tfe.load_table({**HISTORY, **extra}, path)
        self.assertEqual(loader.problems, [])
        self.assertEqual([tuple(r[k] for k in ("po_number", "po_item", "event", "posting_date", "quantity", "value"))
                          for r in loader.rows], self.WANT)
        return loader

    def test_xlsx_with_titles_and_real_numbers(self):
        self.check(self.xlsx("a b.xlsx", [["Purchase order history"], [], HEAD,
                                          [4500000001, 10, 1, dt.datetime(2026, 12, 31), 1234.5, 10000],
                                          ["4500000001", "00010", "1", 46037, -2, -123.45],
                                          [None, None, None, None, None, 9876.55]]))

    def test_csv_german_and_american(self):
        self.check(self.text("eu.csv", ";".join(HEAD) + "\n4500000001;00010;1;31.12.2026;1.234,500;10.000,00\n"
                             "4500000001;00010;1;15.01.2026;2,000-;123,45-\n", "cp1252"))
        self.check(self.text("us.csv", ",".join(HEAD) + '\n4500000001,00010,1,12/31/2026,"1,234.500","10,000.00"\n'
                             "4500000001,00010,1,01/15/2026,2.000-,123.45-\n"))

    def test_tab_text_utf16_french_grouping_and_other_language(self):
        head = ["Documento de compras", "POSICION", "Clase", "Fecha contab.", "Cantidad", "Importe"]
        path = self.text("t.txt", "Historial de pedidos\r\n\r\n" + "\t".join(head) + "\r\n"
                         "4500000001\t10\t1\t31.12.2026\t1 234,500\t10 000,00\r\n"
                         "4500000001\t10\t1\t15.01.2026\t2,000-\t123,45-\r\n", "utf-16")
        self.assertEqual(self.check(path).sheets["main"].header_row, 3)

    def test_bordered_list_with_everything(self):
        line = "| {:<10} | {:<5} | {:<5} | {:<10} | {:>10} | {:>12} | {:<10} |".format
        rule, head = "-" * 82, line(*HEAD, "XBLNR")
        path = self.text("list.txt", "\r\n".join([
            "31.12.2026            Dynamic List Display            1", rule, "| Purchase order history" + " " * 57 + "|", rule, head, rule,
            line("4500000001", "00010", "1", "31.12.2026", "1.234,500", "10.000,00", "A|B"),
            line("*", "", "", "", "", "10.000,00", ""), rule,
            "31.12.2026            Dynamic List Display            2", rule, head, rule,
            line("4500000001", "00010", "1", "15.01.2026", "2,000-", "123,45-", ""),
            line("**", "", "", "", "", "9.876,55", ""), rule]))
        loader = self.check(path)
        self.assertEqual(loader.rows[0]["reference"], "A|B")
        self.assertEqual(sum(loader.skipped.values()), 3)  # two totals, one repeated header

    def test_total_lines_do_not_swallow_data(self):
        path = self.text("t.txt", "\t".join(HEAD + ["XBLNR"]) + "\n1\t10\t1\t31.12.2026\t1\t5,00\tTotal care\nTotal 1\t\t\t\t\t5,00\n"
                         "2\t\t1\t31.12.2026\t1\t5,00\tlost item\n")
        loader = tfe.load_table(HISTORY, path)
        self.assertEqual(len(loader.rows), 1)
        self.assertEqual(len(loader.problems), 1)
        self.assertIn("t.txt, row 4, column 'EBELP'", loader.problems[0])


class Honesty(Case):
    def history(self, *rows, head=HEAD):
        return self.text("h.txt", "\n".join("\t".join(r) for r in (head, *rows)))

    def test_errors_name_file_row_column(self):
        loader = tfe.load_table(HISTORY, self.history(["1", "10", "7", "31.12.2026", "x1", "5,00"]))
        self.assertIn("h.txt, row 2, column 'VGABE' (field event): value '7' is not in the lookup", loader.problems[0])
        self.assertIn("h.txt, row 2, column 'MENGE'", loader.problems[1])
        with self.assertRaises(tfe.LoadError):
            tfe.write_table(loader, self.dir / "out.json")
        self.assertFalse((self.dir / "out.json").exists())

    def test_missing_column_and_no_header(self):
        loader = tfe.load_table(HISTORY, self.history(["1", "10", "1", "31.12.2026", "1"], head=HEAD[:5]))
        self.assertEqual(len(loader.problems), 1)
        self.assertIn("no column for value", loader.problems[0])
        self.assertIn("NOT FOUND", loader.report())
        with self.assertRaisesRegex(tfe.LoadError, "no header row"):
            tfe.load_table(HISTORY, self.text("n.txt", "a\tb\n1\t2\n"))

    def test_ambiguous_and_mixed_formats_stop(self):
        loader = tfe.load_table(HISTORY, self.history(["1", "10", "1", "31.12.2026", "1.000", "2.000"]))
        self.assertIn("two ways", loader.problems[0])
        loader = tfe.load_table({**HISTORY, "number_format": "us"}, self.history(["1", "10", "1", "31.12.2026", "1.000", "2.000"]))
        self.assertEqual((loader.problems, loader.rows[0]["value"]), ([], "2"))
        loader = tfe.load_table(HISTORY, self.history(["1", "10", "1", "31.12.2026", "1", "2,50"], ["1", "10", "1", "31.12.2026", "1", "2.50"]))
        self.assertIn("more than one way", loader.problems[0])

    def test_same_title_twice(self):
        head = HEAD + ["WRBTR"]
        path = self.history(["1", "10", "1", "31.12.2026", "1", "2,50", "9,90"], head=head)
        with self.assertRaisesRegex(tfe.LoadError, "WRBTR#1"):
            tfe.load_table(HISTORY, path)
        mapping = {**HISTORY, "fields": {**HISTORY["fields"], "value": {"from": ["WRBTR#2"]}}}
        self.assertEqual(tfe.load_table(mapping, path).rows[0]["value"], "9.90")

    def test_mapping_typos(self):
        for bad in ({**HISTORY, "row_keys": []}, {**HISTORY, "fields": {**HISTORY["fields"], "value": {"form": ["x"]}}},
                    {**HISTORY, "fields": {"value": {"from": ["x"]}}}):
            with self.assertRaises(tfe.LoadError):
                tfe.load_mapping(bad)

    def test_unusable_files(self):
        old = self.dir / "old.xls"
        old.write_bytes(b"\xd0\xcf\x11\xe0rest")
        for path, words in ((old, "save it as .xlsx"), (self.text("w.xls", "<html>"), "web page"), (self.dir / "no.txt", "not found")):
            with self.assertRaisesRegex(tfe.LoadError, words):
                tfe.load_table(HISTORY, path)

    def test_split_concat_transforms(self):
        mapping = json.loads((MAPPINGS / "vendors.list.json").read_text(encoding="utf-8"))
        path = self.text("v.csv", "LIFNR;NAME1;NAME2;STCEG;BUKRS;IBAN\n00100;Acme;GmbH;DE1;1000;DE01\n00100;Acme;GmbH;DE1;2000;DE02\n")
        loader = tfe.load_table(mapping, path)
        self.assertEqual(loader.problems, [])
        self.assertEqual(loader.rows, [{"vendor_id": "100", "name": "Acme", "other_names": ["Acme GmbH"], "vat": "DE1",
                                        "bank_accounts": ["DE01", "DE02"], "company_codes": ["1000", "2000"], "is_carrier": None}])

    def test_command_line(self):
        export, mapping, out = self.history(["1", "10", "1", "31.12.2026", "1", "2,50"]), self.dir / "m.json", self.dir / "o ut.json"
        args = ["--mapping", str(mapping), "--export", str(export)]

        def call(*more):
            with contextlib.redirect_stdout(io.StringIO()) as shown, contextlib.redirect_stderr(shown):
                code = tfe.main([*args, *more])
            return code, shown.getvalue()
        mapping.write_text(json.dumps({**HISTORY, "status": "TEMPLATE"}), encoding="utf-8")
        code, shown = call("--dry-run")
        self.assertEqual(code, 0)
        for words in ("header in row 1", "MENGE", "not found (optional)", '"value": "2.50"', "Problems: none"):
            self.assertIn(words, shown)
        self.assertNotIn("2.50", call("--dry-run", "--rows", "0")[1])
        self.assertEqual(call("--out", str(out))[0], 2)  # still a template
        self.assertFalse(out.exists())
        mapping.write_text(json.dumps({**HISTORY, "status": "CONFIRMED"}), encoding="utf-8")
        self.assertEqual(call("--out", str(out))[0], 0)
        self.assertEqual(validate_table("po_history", json.loads(out.read_text(encoding="utf-8"))), [])
        self.assertEqual(call("--out", str(out), "--append")[0], 2)  # the same export twice
        self.assertEqual(len(json.loads(out.read_text(encoding="utf-8"))), 1)


# One tiny export per template, by SAP field name (always the first alternative in the mapping).
ITEM = {"EBELN": "4500000001", "EBELP": "00010", "BUKRS": "1000", "LIFNR": "0000100234", "NAME1": "Acme", "LIFRE": "0000100234",
        "WAERS": "EUR", "TXZ01": "Pump", "PSTYP": "0", "MENGE": "2.000,000", "MEINS": "PC", "NETPR": "50,00", "PEINH": "1.000",
        "BPUMZ": "1", "BPUMN": "1", "NETWR": "100,00", "WEBRE": "X", "WEPOS": "X", "LOEKZ": "", "ELIKZ": "", "EREKZ": "X",
        "AFNAM": "R1", "EKGRP": "G01", "WERKS": "P1", "EINDT": "31.12.2026", "BEDAT": "01.12.2026"}
ITEMS = [ITEM, {**ITEM, "EBELP": "00020", "PSTYP": "9", "LOEKZ": "S", "WEBRE": "", "WEPOS": "", "LIFRE": "0000100999"},
         {**ITEM, "EBELP": "00030", "PSTYP": "1", "LOEKZ": "L", "MENGE": "", "NETPR": "", "EINDT": "00.00.0000"}]
EVENT = {"EBELN": "4500000001", "EBELP": "00010", "VGABE": "1", "BEWTP": "E", "BELNR": "5000000001", "BUDAT": "31.12.2026",
         "MENGE": "10,000", "WRBTR": "1.000,00", "SHKZG": "S", "XBLNR": ""}
EVENTS = [EVENT, {**EVENT, "SHKZG": "H", "MENGE": "4,000", "WRBTR": "400,00"},
          {**EVENT, "VGABE": "2", "BEWTP": "Q", "XBLNR": "INV-1"}, {**EVENT, "VGABE": "3", "BEWTP": "N", "WRBTR": "5,00"},
          {**EVENT, "VGABE": "9", "BEWTP": "D"}, {**EVENT, "VGABE": "P", "BEWTP": "T"}]
BILL = {"LIFNR": "0000100234", "XBLNR": "INV-1", "BELNR": "5100000001", "GJAHR": "2026", "BUKRS": "1000", "BLDAT": "01.12.2026",
        "BUDAT": "02.12.2026", "RMWWR": "1.210,00", "WAERS": "EUR", "RBSTAT": "5", "STBLG": "", "ZLSPR": "", "XRECH": "X"}
BILLS = [BILL, {**BILL, "BELNR": "5100000002", "RBSTAT": "A"}, {**BILL, "BELNR": "5100000003", "STBLG": "5100000009"},
         {**BILL, "BELNR": "5100000004", "ZLSPR": "R", "XRECH": ""}, {**BILL, "BELNR": "5100000005", "RBSTAT": "2"}]
LINE = {"LIFNR": "0000100234", "XBLNR": "INV-1", "BELNR": "1900000001", "GJAHR": "2026", "BUKRS": "1000", "BLART": "RE",
        "BLDAT": "01.12.2026", "BUDAT": "02.12.2026", "WRBTR": "1.210,00-", "WAERS": "EUR", "SHKZG": "H", "AUGBL": "", "AUGDT": "",
        "STBLG": "", "ZLSPR": "", "BSTAT": "", "EBELN": ""}
LINES = [LINE, {**LINE, "BELNR": "2", "AUGBL": "20001", "AUGDT": "20.12.2026"}, {**LINE, "BELNR": "3", "BLART": "KZ"},
         {**LINE, "BELNR": "4", "BLART": "KG", "SHKZG": "S", "WRBTR": "10,00", "ZLSPR": "A"}, {**LINE, "BELNR": "5", "STBLG": "9"},
         {**LINE, "BELNR": "6", "BSTAT": "V"}]
VENDOR = {"LIFNR": "0000100234", "NAME1": "Acme", "NAME2": "GmbH", "STCEG": "DE1", "BUKRS": "1000", "IBAN": "DE01", "BANKN": "77"}
RSEG = [{"BELNR": "5100000001", "GJAHR": "2026", "EBELN": po, "WRBTR": amount, "SHKZG": "S"}
        for po, amount in (("4500000001", "400,00"), ("4500000001", "100,00"), ("4500000002", "500,00"))]


def only(rows, *names):
    return [{n: r[n] for n in names} for r in rows]


class Templates(Case):
    FILES = {
        "po_items.me2n": (ITEMS, {}),
        "po_items.ekpo_ekko": (
            only(ITEMS, *[k for k in ITEM if k not in ("LIFNR", "NAME1", "LIFRE", "WAERS", "EKGRP", "EINDT", "BEDAT")]),
            {"ekko": only(ITEMS[:1], "EBELN", "LIFNR", "LIFRE", "WAERS", "EKGRP", "BEDAT"),
             "eket": [{"EBELN": "4500000001", "EBELP": "00010", "EINDT": d} for d in ("31.12.2026", "15.12.2026")]}),
        "po_history.ekbe": (EVENTS, {}), "po_history.me80fn": (EVENTS, {}),
        "sap_invoices.mir5": (BILLS, {}), "sap_invoices.rbkp_rseg": (BILLS, {"rseg": RSEG}), "sap_invoices.fbl1n": (LINES, {}),
        "vendors.lfa1_lfb1_lfbk": (only([VENDOR], "LIFNR", "NAME1", "NAME2", "STCEG"),
                                   {"lfb1": only([VENDOR, {**VENDOR, "BUKRS": "2000"}], "LIFNR", "BUKRS"),
                                    "lfbk": only([VENDOR], "LIFNR", "IBAN", "BANKN")}),
        "vendors.list": ([VENDOR], {}),
        "companies.t001": ([{"BUKRS": "0010", "BUTXT": "Ours", "STCEG": "ES1", "WAERS": "EUR"}], {})}

    def file(self, name, rows):
        head = list(rows[0])
        return self.text(name + ".txt", "\n".join("\t".join(r) for r in [head] + [[r[h] for h in head] for r in rows]))

    def load(self, name, without=()):
        rows, joins = self.FILES[name]
        loader = tfe.load_table(MAPPINGS / f"{name}.json", self.file("main", rows),
                                {n: self.file(n, r) for n, r in joins.items() if n not in without})
        self.assertEqual(loader.problems, [], name)
        self.assertEqual(validate_table(loader.table, loader.rows), [])
        return loader

    def test_every_template_is_tested_marked_and_uses_sap_names_first(self):
        self.assertEqual({p.stem for p in MAPPINGS.glob("*.json")}, set(self.FILES))
        for path in MAPPINGS.glob("*.json"):
            mapping = json.loads(path.read_text(encoding="utf-8"))
            self.assertTrue(mapping["status"].startswith("TEMPLATE: column names to be confirmed on the work computer"))
            self.assertTrue(mapping["_feeds"] and mapping["_selection"] and mapping["_columns_needed"])
            self.assertTrue(all(a["assume"] and a["check"] for a in mapping["_assumptions"]))
            loader = self.load(path.stem)
            for used_for, items in loader.matched.items():
                for alternatives, _, title, _ in items:
                    first = alternatives[0].split(":")[-1]
                    self.assertEqual(title, first, f"{path.stem} {used_for}")

    def test_po_items(self):
        for name in ("po_items.me2n", "po_items.ekpo_ekko"):
            loader = self.load(name)
            a, b, c = loader.rows
            self.assertEqual((a["vendor_id"], a["quantity"], a["net_price"], a["net_value"]), ("100234", "2000", "0.05", "100"))
            self.assertEqual([r["item_category"] for r in loader.rows], ["standard", "service", "limit"])
            self.assertEqual([(r["gr_required"], r["deleted"], r["blocked"]) for r in loader.rows],
                             [(True, False, False), (False, False, True), (True, True, False)])
            self.assertEqual((a["final_invoice"], a["delivery_completed"], a["invoicing_party_id"]), (True, False, None))
            self.assertEqual((c["quantity"], c["net_price"]), (None, None))
            self.assertFalse([w for w in loader.warnings if "net_price" in w])
        self.assertEqual(a["delivery_date"], "2026-12-15")
        self.assertEqual(self.load("po_items.me2n").rows[1]["invoicing_party_id"], "100999")
        self.load("po_items.ekpo_ekko", without=("eket",))
        with self.assertRaisesRegex(tfe.LoadError, "--join ekko"):
            self.load("po_items.ekpo_ekko", without=("ekko",))

    def test_price_unit_warning_and_combined_vendor_column(self):
        row = {("Vendor/supplying plant" if k == "LIFNR" else k): v for k, v in ITEM.items() if k not in ("NAME1", "PEINH")}
        row.update({"Vendor/supplying plant": "100234     ACME GMBH", "Price Unit": "1"})
        loader = tfe.load_table(MAPPINGS / "po_items.me2n.json", self.file("m", [row]))
        self.assertEqual((loader.rows[0]["vendor_id"], loader.rows[0]["vendor_name"]), ("100234", "ACME GMBH"))
        self.assertTrue([w for w in loader.warnings if "quantity x price" in w])

    def test_join_without_partner_is_a_problem(self):
        rows, joins = self.FILES["po_items.ekpo_ekko"]
        loader = tfe.load_table(MAPPINGS / "po_items.ekpo_ekko.json", self.file("main", [{**rows[0], "EBELN": "4500000777"}]),
                                {"ekko": self.file("ekko", joins["ekko"])})
        self.assertIn("main.txt, row 2: no row in ekko.txt for 4500000777", loader.problems[0])

    def test_history(self):
        for name in ("po_history.ekbe", "po_history.me80fn"):
            loader = self.load(name)
            self.assertEqual([(r["event"], r["quantity"], r["value"]) for r in loader.rows],
                             [("GR", "10", "1000"), ("GR", "-4", "-400"), ("IR", "10", "1000"), ("IR", None, "5")])
            self.assertEqual(sum(loader.skipped.values()), 2)

    def test_invoices(self):
        want = ["posted", "parked", "reversed", "blocked"]
        loader = self.load("sap_invoices.mir5")
        self.assertEqual([r["status"] for r in loader.rows], want)
        self.assertEqual([r["is_credit_note"] for r in loader.rows], [False, False, False, True])
        rows = self.load("sap_invoices.rbkp_rseg").rows
        self.assertEqual([(r["po_number"], r["net_amount"]) for r in rows[:3]],
                         [("4500000001", "500"), ("4500000002", "500"), (None, None)])
        rows = self.load("sap_invoices.fbl1n").rows
        self.assertEqual([r["status"] for r in rows], ["posted", "paid", "blocked", "reversed", "parked"])
        self.assertEqual((rows[0]["gross_amount"], rows[1]["payment_date"], rows[2]["is_credit_note"]), ("1210", "2026-12-20", True))

    def test_vendors_and_companies(self):
        row = self.load("vendors.lfa1_lfb1_lfbk").rows[0]
        self.assertEqual((row["bank_accounts"], row["company_codes"]), (["DE01", "77"], ["1000", "2000"]))
        self.assertEqual(self.load("vendors.lfa1_lfb1_lfbk", without=("lfb1", "lfbk")).rows[0]["bank_accounts"], [])
        self.assertEqual(self.load("companies.t001").rows[0]["company_code"], "0010")


class Control:
    def __init__(self, session, name):
        self.session, self.name, self.Text, self.Changeable = session, name, "", False

    def sendVKey(self, key):
        self.session.keys.append(key)
        code = self.session.findById("wnd[0]/tbar[0]/okcd").Text
        if key == 0 and code.startswith("/n"):
            self.session.Info.Transaction = self.session.lands_in or code[2:]

    def Select(self):
        pass

    def press(self):
        s = self.session
        s.pressed.append(self.name)
        target = Path(s.findById("wnd[1]/usr/ctxtDY_PATH").Text or ".") / (s.findById("wnd[1]/usr/ctxtDY_FILENAME").Text or "?")
        if target.name != "?":
            target.write_text("|list|", encoding="utf-8")


class FakeSession:
    def __init__(self, title="", save_on=False, lands_in=None):
        self.controls, self.keys, self.pressed, self.lands_in = {}, [], [], lands_in
        self.Info = type("Info", (), {"Transaction": "SESSION_MANAGER"})()
        self.findById("wnd[0]").Text = title
        self.findById("wnd[0]/tbar[0]/btn[11]").Changeable = save_on

    def findById(self, name):
        return self.controls.setdefault(name, Control(self, name))


class Guard(Case):
    def session(self, **kw):
        self.log, fake = self.dir / "run.log", FakeSession(**kw)
        return fake, sg.GuardedSession(fake, sg.SapGuard(self.log))

    def refused(self, call, *args):
        with self.assertRaises(sg.GuardRefused):
            call(*args)
        self.assertIn("REFUSED", self.log.read_text(encoding="utf-8").splitlines()[-1])

    def test_a_whole_run_is_logged(self):
        fake, s = self.session()
        s.start("/nME2N")
        s.fill({"wnd[0]/usr/ctxtEN_EBELN-LOW": "4500000001", "wnd[0]/usr/chkP_X": True})
        s.execute()
        self.assertTrue(s.export(self.dir / "me2n.txt").exists())
        log = self.log.read_text(encoding="utf-8")
        steps = [r.split("\t")[2].split(" ")[0] for r in log.splitlines()]
        self.assertEqual(steps, ["start", "fill", "fill", "execute", "export", "exported"])
        self.assertIn("4500000001", log)
        self.assertEqual(fake.keys, [0, 8, 0])
        self.assertNotIn("wnd[1]/tbar[0]/btn[11]", fake.pressed)
        self.refused(s.export, self.dir / "me2n.txt")  # never overwrites
        self.refused(s.execute)  # F8 only once
        self.refused(s.fill, {"wnd[0]/usr/ctxtX": "1"})

    def test_every_allowed_one_passes(self):
        for code in sg.ALLOWED_TRANSACTIONS:
            fake, s = self.session()
            s.start(code)
            self.assertEqual(fake.Info.Transaction, code)

    def test_denied_unknown_and_disguised_are_refused(self):
        codes = [*sg.DENIED_TRANSACTIONS, *("/n" + c for c in sg.DENIED_TRANSACTIONS), "ZPOST", "MIR4", "/oME2N", "/n", "/nex", "",
                 "ME2N;MIRO", "/*ME22N BAPI=1", "=SAVE", "&SAP_EDIT", "ME2N MIRO", "/n/nMIRO", "ME23N\nMIRO"]
        for code in codes:
            with self.subTest(code=code):
                fake, s = self.session()
                self.refused(s.start, code)
                self.assertEqual(fake.keys, [])
                self.assertIsNone(s.transaction)
        self.assertFalse(set(sg.DENIED_TRANSACTIONS) & set(sg.ALLOWED_TRANSACTIONS))

    def test_save_and_other_keys(self):
        fake, s = self.session()
        self.refused(s.press, 11)
        s.start("ME2N")
        for key in (11, 0, 2, 7, 12, 35):
            self.refused(s.press, key)
        self.assertEqual(fake.keys, [0])

    def test_nothing_before_start_and_no_document_actions(self):
        _, s = self.session()
        self.refused(s.execute)
        self.refused(s.fill, {"wnd[0]/usr/ctxtX": "1"})
        s.start("ME23N")
        self.refused(s.execute)
        self.refused(s.fill, {"wnd[0]/usr/ctxtX": "1"})

    def test_fields_outside_the_selection_screen(self):
        _, s = self.session()
        s.start("ME2N")
        for field in ("wnd[0]/tbar[0]/okcd", "wnd[0]/usr/btnPOST", "wnd[1]/usr/ctxtX", "wnd[0]/usr/../tbar[0]/okcd"):
            self.refused(s.fill, {field: "/nMIRO"})

    def test_tables(self):
        _, s = self.session()
        s.start("SE16N")
        self.refused(s.fill, {"wnd[0]/usr/ctxtGD-TAB": "PA0008"})
        self.refused(s.fill, {"wnd[0]/usr/chkGD-EDIT": True})
        self.refused(s.execute)  # no table named
        s.fill({"wnd[0]/usr/ctxtGD-TAB": "EKPO"})
        s.execute()

    def test_display_mode_and_wrong_place(self):
        for kw in ({"title": "Change Purchase Order"}, {"title": "Pedido", "save_on": True}, {"lands_in": "ME22N"}):
            _, s = self.session(**kw)
            self.refused(s.start, "ME23N")
            self.assertIsNone(s.transaction)
        fake, s = self.session()
        s.start("ME2N")
        fake.Info.Transaction = "MIRO"  # someone moved the window meanwhile
        self.refused(s.execute)

    def test_no_other_file_talks_to_sap(self):
        for folder in ("adapters", "core", "reader", "tools", "demo"):
            for path in (ROOT / folder).rglob("*.py"):
                if path.name not in ("sap_guard.py", "discover.py"):
                    found = re.search(r"SAPGUI|findById|sendVKey|okcd|pyrfc|BAPI_", path.read_text(encoding="utf-8"))
                    self.assertIsNone(found, path)


class Discover(Case):
    def test_runs_and_writes_both(self):
        out = self.dir / "sub folder" / "REPORT.md"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(discover.main(["--out", str(out)]), 0)
        data = json.loads((out.parent / "discovery.json").read_text(encoding="utf-8"))
        report = out.read_text(encoding="utf-8")
        self.assertEqual([p["id"] for p in data["probes"]], [p[0] for p in discover.PROBES])
        for p in data["probes"]:
            self.assertTrue(p["ok"], p)
            self.assertIn("## " + p["title"], report)
        self.assertNotIn(str(Path.home()).lower(), report.lower())

    def test_one_failure_does_not_stop_the_rest_and_secrets_are_hidden(self):
        def broken():
            raise RuntimeError("password=hunter2")
        r = discover.discover([("a", "A", broken), ("b", "B", lambda: (["pwd=hunter2 http://u:hunter2@proxy"], "high", ""))])
        self.assertEqual([x["ok"] for x in r], [False, True])
        self.assertNotIn("hunter2", json.dumps(r))


if __name__ == "__main__":
    unittest.main()
