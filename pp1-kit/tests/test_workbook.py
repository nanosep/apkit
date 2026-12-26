"""Tests of the workbook writer. Run from the kit root: python -m unittest tests.test_workbook -v"""
import copy
import datetime as dt
import json
import subprocess
import sys
import tempfile
import time
import unittest
from collections import Counter
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook

from contracts.validate import SPEC, validate_table
from core.preview_html import write_preview
from core.workbook import LABELS, OWN, SHEET_WHO, write_workbook

ROOT = Path(__file__).resolve().parent.parent
AS_OF = "2026-12-24"
ORDER = ["A", "D", "C", "F", "E", "B", "3", "2", "1", "0"]
CASES = [("0", "unreadable", 1), ("0", "unsure_type", 1), ("0", "missing_fields", 1), ("0", "files_disagree", 1), ("0", "bank_account_differs", 8), ("0", "vendor_unknown", 4),
         ("0", "lines_not_matched", 7), ("0", "possible_duplicate", 8), ("0", "unsure_reading", 8), ("0", "parked_on_order", 8), ("0", "credit_note", 4),
         ("0", "currency_differs", 4), ("1", "not_invoice", 1), ("2", "already_in_sap", 2), ("2", "repeated_in_batch", 2),
         ("3", "no_po", 3), ("E", "po_not_found", 4), ("E", "po_other_vendor", 4), ("E", "po_other_company", 4),
         ("E", "po_deleted_or_blocked", 4), ("F", "po_used_up", 5), ("D", "nothing_received", 6),
         ("C", "partly_received", 6), ("B", "amount_gap", 7), ("A", "ready", 8)]
SHEET_0 = ["Cuenta bancaria", "Posible duplicado", "Preliminar en el pedido", "Archivos no coinciden", "Lectura dudosa", "Proveedor no reconocido", "Líneas sin casar",
           "Faltan datos", "Moneda distinta", "Abono", "Tipo dudoso", "Ilegible"]
REASONS = {
    "unreadable": "El archivo no se puede leer.", "unsure_type": "No está claro qué tipo de documento es.",
    "missing_fields": "Falta el número de factura.", "credit_note": "Es un abono: hay que revisarlo a mano.",
    "files_disagree": "Dos archivos del mismo correo muestran esta factura y no coinciden: neto, moneda.",
    "bank_account_differs": "Todo cuadra, pero la cuenta impresa no está en la ficha del proveedor.",
    "vendor_unknown": "No se reconoce al proveedor.", "lines_not_matched": "Las líneas no se pueden casar con el pedido.",
    "parked_on_order": "Una factura preliminar ya ocupa lo que cobra esta.",
    "possible_duplicate": "Hay otra factura igual con otro número.", "unsure_reading": "La lectura del neto es dudosa.",
    "currency_differs": "La factura está en USD y el pedido en EUR.", "not_invoice": "Es un recordatorio de pago, no una factura.",
    "already_in_sap": "Esta factura ya está en SAP y está pagada.", "repeated_in_batch": "La misma factura ya llegó antes en esta ejecución.",
    "no_po": "La factura no lleva número de pedido.", "po_not_found": "El pedido impreso no existe en SAP.",
    "po_other_vendor": "El pedido es de otro proveedor.", "po_other_company": "El pedido es de otra sociedad.",
    "po_deleted_or_blocked": "Todas las posiciones del pedido están borradas o bloqueadas.",
    "po_used_up": "Pedido agotado: pedido 10.000,00, ya facturado 10.000,00; esta factura no cabe.",
    "nothing_received": "No hay ninguna entrada registrada en el pedido.",
    "partly_received": "Solo se ha recibido una parte de lo que cobra la factura.",
    "amount_gap": "La factura cobra 85,00 más de lo esperado; coincide con los portes.", "ready": "Todo coincide: pedido, entrada e importe."}
VENDORS = ["Iberfragancias, S.L.", "Van der Meer Logistics B.V.", "Müller Aromachemie GmbH", "Talleres Peñíscola, S.A.",
           "Nordic Packaging Oy", "Laboratoires Beauséjour SAS"]
PEOPLE = ["M. Núñez", "J. Ortega", "L. Bakker", None]


def evidence(code, i, net):
    po = f"45000{12000 + i}"
    parked = [{"reference": f"P-{i}", "doc_number": f"51090{i:05d}", "po_number": po, "net_amount": "310.00", "gross_amount": "375.10"},
              {"reference": f"P-{i}B", "doc_number": f"51091{i:05d}", "po_number": po, "net_amount": None, "gross_amount": "100.00"}]
    parked = {"count": 2, "total": "410.00", "documents": [
        {"reference": p["reference"], "doc_number": p["doc_number"], "net_amount": p["net_amount"], "gross_amount": p["gross_amount"], "currency": "EUR"} for p in parked]}
    none_parked = {"count": 0, "total": "0.00", "documents": []}
    candidates = [{"po_number": f"45000{13000 + i}", "room": "1250.00", "requisitioner": "M. Núñez"},
                  {"po_number": f"45000{14000 + i}", "room": "980.50", "requisitioner": None}]
    if code in ("nothing_received", "partly_received"):
        half = "0.00" if code == "nothing_received" else f"{Decimal(net) / 2:.2f}"
        return {"match_basis": "item", "ordered_value": net, "received_value": half, "invoiced_value": "0.00",
                "received_not_invoiced": half, "invoice_net": net, "missing_value": f"{Decimal(net) - Decimal(half):.2f}",
                "missing_quantity": "12" if i % 2 else "2.5", "needs": "SES" if i % 3 == 0 else "GR",
                "requisitioner": PEOPLE[(i + i // len(CASES)) % 4], "plant": "ES01", "delivery_date": "2026-12-01", "days_waiting": i % 40,
                "parked_on_po": parked if i % 5 == 0 else none_parked}
    if code == "bank_account_differs":
        return {**evidence("ready", i, net), "detail": "la cuenta impresa no está en la ficha", "po_currency": None,
                "bank_account_printed": "ES00 1111 2222 3333", "bank_accounts_on_record": ["ES0099998888", "ES0077776666"]}
    look_alike = {"doc_number": "5105600777", "status": "paid", "posting_date": "2026-12-02", "payment_date": "2026-12-20",
                  "gross_amount": "1210.00", "currency": "EUR", "reference": "F-77", "doc_id": None}
    if code == "possible_duplicate":
        this_run = {**dict.fromkeys(look_alike), "gross_amount": "1210.00", "currency": "EUR", "reference": "F-78", "doc_id": "doc-0024"}
        return {**evidence("ready", i, net), "detail": "factura F-77", "po_currency": None, "possible_duplicates": [look_alike, this_run]}
    if code == "parked_on_order":
        return {**evidence("ready", i, net), "detail": "factura P-1", "po_currency": None, "parked_on_po": parked}
    if code == "unsure_reading":
        return {**evidence("ready", i, net), "detail": "neto", "po_currency": None}
    if code == "vendor_unknown":
        return {"detail": "impreso: Acme, sin NIF", "po_currency": None, "po_vendor_name": "Nordic Packaging Oy", "possible_duplicates": [look_alike],
                "printed_vendor": {"name": "Acme", "vat": None, "bank_account": "ES00"}}
    if code == "lines_not_matched":
        return {"detail": "líneas sin posición", "po_currency": None, "match_basis": "total", "invoice_net": net,
                "unpaired_lines": [{"text": "Vainilla", "quantity": "5", "unit_price": "12.5", "amount": "62.50"}],
                "items_available": [{"po_number": po, "po_item": "10", "item_text": "Vainilla bourbon", "net_price": "12", "available": "600.00"}]}
    return {
        "unreadable": {"detail": "El PDF está dañado", "po_currency": None},
        "unsure_type": {"detail": "Puede ser factura o extracto (confianza 0,62)", "po_currency": None},
        "missing_fields": {"detail": "Falta el número de factura", "po_currency": None},
        "files_disagree": {"detail": "neto, moneda", "po_currency": None},
        "credit_note": {"detail": "Los abonos se revisan a mano", "po_currency": None},
        "currency_differs": {"detail": "La moneda no es la del pedido", "po_currency": "EUR"},
        "not_invoice": {"doc_type": "reminder", "mentions_invoice": f"F-{i}"},
        "already_in_sap": {"sap_documents": [
            {"doc_number": "5105600123", "status": "paid", "posting_date": "2026-11-02", "payment_date": "2026-11-30", "gross_amount": "1210.00", "currency": "EUR"},
            {"doc_number": "5105600456", "status": "blocked", "posting_date": "2026-11-05", "payment_date": None, "gross_amount": "1210.00", "currency": "EUR"}],
            "first_doc_id": None, "first_sheet": None, "vendor_matched_by_reference": bool(i % 2)},
        "repeated_in_batch": {"sap_documents": [], "first_doc_id": "doc-0024", "first_sheet": "A", "vendor_matched_by_reference": False},
        "no_po": {"vendor_open_pos": candidates, "is_carrier": bool(i % 2)},
        "po_not_found": {"po_printed": [po], "po_found": [], "po_vendor_name": None, "po_company_code": None, "candidates": candidates},
        "po_other_vendor": {"po_printed": [po], "po_found": [po], "po_vendor_name": "Nordic Packaging Oy", "po_company_code": "ES10", "candidates": candidates},
        "po_other_company": {"po_printed": [po], "po_found": [po], "po_vendor_name": VENDORS[i % 6], "po_company_code": "NL20", "candidates": []},
        "po_deleted_or_blocked": {"po_printed": [po], "po_found": [po], "positions": [{"po_number": po, "po_item": "10"}, {"po_number": po, "po_item": "20"}], "po_vendor_name": VENDORS[i % 6], "po_company_code": "ES10", "candidates": candidates[:1]},
        "po_used_up": {"match_basis": "total", "ordered_value": "10000.00", "invoiced_value": "10000.00", "room": "0.00", "invoice_net": net,
                       "over_by": net, "over_by_quantity": "12.5" if i % 2 else None, "posted_against_po": [{"reference": f"INV-{k}", "doc_number": f"51056{k:05d}", "posting_date": f"2026-{k + 1:02d}-15",
                                                              "value": "1000.00"} for k in range(10)],
                       "parked_on_po": parked if i % 2 else none_parked, "requisitioner": PEOPLE[(i + i // len(CASES)) % 4], "purchasing_group": "P07"},
        "amount_gap": {"match_basis": "item", "expected_value": f"{Decimal(net) - 85:.2f}", "invoice_net": net, "gap": "85.00",
                       "gap_explained_by": "freight_lines", "unpaired_charges": [{"text": "Transporte urgente", "amount": "85.00", "kind": "freight"}],
                       "item_detail": [{"po_item": "10", "po_price": "12.5", "invoice_price": "12.5", "quantity": "40"},
                                       {"po_item": "20", "po_price": "0.0375", "invoice_price": "0.0375", "quantity": "1000"}],
                       "purchasing_group": "P07", "requisitioner": PEOPLE[(i + i // len(CASES)) % 4], "parked_on_po": none_parked},
        "ready": {"match_basis": "single_item", "po_number": po, "items": [
            {"po_number": po, "po_item": "10", "quantity": "5", "value": net, "gr_documents": ["+5000012345", "-5000012399"]}],
            "invoice_net": net, "received_not_invoiced": net, "room_after": "0.00", "parked_on_po": none_parked},
    }[code]


def make_row(i, case=None):
    sheet, code, station = case or CASES[i % len(CASES)]
    net = None if code in ("unreadable", "missing_fields") else f"{(i * 7919) % 20000 + 120}.{i % 100:02d}"
    ev = evidence(code, i, net or "0.00")
    if i % 7 == 0 and sheet not in ("0", "1"):
        ev["earlier_returned"] = [{"doc_number": "5105500001", "status": "returned", "posting_date": "2026-10-01", "gross_amount": "500.00", "currency": "EUR"}]
        ev["notes"] = ["El pedido tiene 3 posiciones activas; se comparó por totales"]
    if code not in ("unreadable", "vendor_unknown"):
        ev["bank_account_check"] = ["match", "differs", "not_printed", "match", "no_record"][(i + 2 * (i // len(CASES))) % 5]
    if code == "bank_account_differs":
        ev["bank_account_check"] = "differs"
    if "match_basis" in ev:
        ev["paired_by"] = {"item": ["position", "price", "text"][i % 3]}.get(ev["match_basis"])
    if i % 9 == 0 and sheet in ("A", "B", "C", "D", "F"):
        ev["po_numbers_not_found"] = ["4599999999"]
    return {
        "doc_id": f"doc-{i:04d}", "sheet": sheet, "station": station, "reason_code": code, "reason_text": REASONS[code],
        "who_acts": SHEET_WHO[sheet], "who_name": ev.get("requisitioner") if sheet in ("D", "C", "F") else ev.get("purchasing_group") if sheet == "B" else None,
        "is_credit_note": code == "credit_note",
        "freight": "freight_lines" if code == "amount_gap" else "carrier_invoice" if i % 11 == 0 else "none",
        "vendor_id": None if code == "unreadable" else f"00{10000 + i % 6}", "vendor_found_by": None if code == "unreadable" else "vat",
        "vendor_name": None if code == "unreadable" else VENDORS[i % 6],
        "invoice_number": None if net is None else f"2026/{i:05d}", "invoice_date": None if net is None else "2026-12-01",
        "currency": None if net is None else "USD" if code == "currency_differs" or i % 13 == 0 else "EUR",
        "net_amount": net, "gross_amount": None if net is None else f"{Decimal(net) * Decimal('1.21'):.2f}",
        "po_numbers": [] if sheet in ("0", "1", "3") else [f"45000{12000 + i}"], "email_id": f"<{i}@mail>",
        "received_at": (dt.datetime(2026, 12, 24, 9, 30) - dt.timedelta(days=i % 40)).isoformat(),
        "sender": f"facturas{i % 6}@proveedor.example", "subject": f"Factura 2026/{i:05d}",
        "file_name": "__body__" if i % 17 == 0 else f"factura_{i:05d}.pdf", "doc_type": "reminder" if sheet == "1" else "invoice",
        "unsure_fields": ["net_amount", "lines[0].quantity"] if i % 8 == 0 else [], "evidence": ev}


def make_rows(n):
    return [make_row(i) for i in range(n)]


def make_previous(rows):
    """The run before: six documents were elsewhere, three had not arrived, two have left since."""
    before = [copy.deepcopy(r) for r in rows[3:]]
    a_rows = [r for r in before if r["sheet"] == "A"][:2]
    for r in a_rows:
        r["sheet"] = "D"
    for r in [r for r in before if r["sheet"] == "F"][:1]:
        r["sheet"] = "E"
    return before + [make_row(9001, next(c for c in CASES if c[0] == "D")), make_row(9002, next(c for c in CASES if c[0] == "3"))]


class WorkbookTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.folder.name)
        cls.rows, cls.config = make_rows(100), {"language": "es", "as_of": AS_OF}
        cls.previous = make_previous(cls.rows)
        cls.summary = write_workbook(cls.rows, cls.dir / "es.xlsx", cls.config, cls.previous)
        cls.wb = load_workbook(cls.dir / "es.xlsx")
        cls.titles = LABELS["es"]["sheets"]

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def write(self, rows, name="x.xlsx", previous=None, **config):
        summary = write_workbook(rows, self.dir / name, {"as_of": AS_OF, **config}, previous)
        return summary, load_workbook(self.dir / name)

    def table(self, code, wb=None, language="es"):
        ws = (wb or self.wb)[LABELS[language]["sheets"][code]]
        heads = [c.value for c in ws[1]]
        return ws, heads, [dict(zip(heads, row)) for row in ws.iter_rows(min_row=2)]

    def test_fixture_is_honest(self):
        self.assertEqual(validate_table("results", self.rows), [])
        self.assertEqual(validate_table("results", self.previous), [])
        fields = {f["name"]: f for f in SPEC["results"]["fields"]}
        self.assertEqual({r["sheet"] for r in self.rows}, set(fields["sheet"]["values"]))
        self.assertEqual({r["reason_code"] for r in self.rows}, set(fields["reason_code"]["values"]))

    def test_sheet_order_and_titles(self):
        for language in ("es", "en"):
            _, wb = self.write(self.rows, f"{language}_t.xlsx", language=language)
            titles = LABELS[language]["sheets"]
            self.assertEqual(wb.sheetnames, [titles[c] for c in ["summary"] + ORDER])
        self.assertEqual(self.wb.sheetnames[:3], ["Resumen", "A Lista para contabilizar", "D Sin entrada"])

    def test_titles_fit_excel(self):
        for words in LABELS.values():
            for title in words["sheets"].values():
                self.assertLessEqual(len(title), 31)
                self.assertFalse(set(title) & set(r":\/?*[]"), title)

    def test_both_languages_have_the_same_texts(self):
        def keys(d, path=""):
            return {p for k, v in d.items() for p in (keys(v, f"{path}{k}.") if isinstance(v, dict) else {path + k})}
        self.assertEqual(keys(LABELS["es"]), keys(LABELS["en"]))
        for columns in OWN.values():
            self.assertLessEqual({k for k, _ in columns}, set(LABELS["es"]["columns"]))

    def test_headers(self):
        c = LABELS["es"]["columns"]
        common = ["received_date", "days_waiting", "vendor_name", "invoice_number", "bank_account_check", "reason_text", "who_acts", "who_name",
                  "net_amount", "gross_amount", "currency", "po_numbers", "invoice_date", "vendor_id", "freight", "is_credit_note"]
        source = ["sender", "subject", "file_name", "doc_id", "unsure_fields", "vendor_found_by"]
        for code in ORDER:
            ws, heads, _ = self.table(code)
            front = common[:4] + ["reason_short"] + common[4:] if code == "0" else common
            self.assertEqual(heads, [c[k] for k in front + [k for k, _ in OWN[code]] + ["alerts"] + source])
            self.assertEqual(ws.freeze_panes, "E2")
            self.assertEqual(ws.auto_filter.ref, ws.dimensions)

    def test_cell_types(self):
        _, _, rows = self.table("D")
        for r in rows:
            for head in ("Neto", "Total con impuestos", "Valor sin entrada", "Valor pedido"):
                self.assertEqual((r[head].data_type, r[head].number_format), ("n", "#,##0.00"))
            for head in ("Recibida el", "Fecha factura", "Entrega prevista"):
                self.assertTrue(r[head].is_date)
                self.assertEqual(r[head].number_format, "dd/mm/yyyy")
            self.assertIsInstance(r["Días de espera"].value, int)
            self.assertEqual(r["Pedido"].data_type, "s")
            source = next(x for x in self.rows if x["doc_id"] == r["Id. del documento"].value)
            self.assertAlmostEqual(r["Neto"].value, float(source["net_amount"]))

    def test_sort_order(self):
        for code in ORDER:
            _, _, rows = self.table(code)
            keys = []
            for r in rows:
                net = r["Neto"].value if r["Neto"].value is not None else r["Total con impuestos"].value
                key = (-r["Días de espera"].value, net is None, -(net or 0))
                name = r["Nombre"].value
                kind = code == "0" and SHEET_0.index(r["Tipo de caso"].value)
                keys.append(((name is None, name or ""),) + key if code in "DC" else (kind,) + key)
            self.assertEqual(keys, sorted(keys), code)

    def test_people_sit_together(self):
        for code in "DC":
            names = [r["Nombre"].value for r in self.table(code)[2]]
            runs = sum(1 for i, n in enumerate(names) if i == 0 or n != names[i - 1])
            self.assertGreater(len(set(names)), 1)
            self.assertEqual(runs, len(set(names)))

    def test_every_document_once(self):
        for code in ORDER:
            ids = [r["Id. del documento"].value for r in self.table(code)[2]]
            self.assertEqual(sorted(ids), sorted(r["doc_id"] for r in self.rows if r["sheet"] == code))

    def test_lists_are_readable(self):
        f = self.table("F")[2][0]["Facturas ya cargadas al pedido"].value.split("\n")
        self.assertEqual(f[0], "15/10/2026 · 1.000,00 · factura INV-9 · doc. SAP 5105600009")
        self.assertEqual((len(f), f[-1]), (5, "… y 6 más"))
        b = self.table("B")[2][0]
        self.assertEqual(b["Precios por posición"].value.split("\n")[1],
                         "pos. 20 · precio pedido 0,0375 · precio factura 0,0375 · cantidad 1.000")
        self.assertEqual(b["Cargos fuera del pedido"].value, "85,00 · Transporte · Transporte urgente")
        documents = [r["Documentos en SAP"].value for r in self.table("2")[2] if r["Documentos en SAP"].value]
        self.assertEqual(documents[0].split("\n"), ["5105600123 · Pagado el 30/11/2026 · 1.210,00 EUR · contabilizado el 02/11/2026",
                                                    "5105600456 · Bloqueado · 1.210,00 EUR · contabilizado el 05/11/2026"])
        self.assertTrue(self.table("A")[2][0]["Posiciones que cubre"].value.endswith("entrada 5000012345 · entrada anulada con 5000012399"))
        copies = [r["Primera copia recibida"].value for r in self.table("2")[2]]
        self.assertTrue(any(v and "doc-0024" in v for v in copies))
        self.assertIn("A Lista para contabilizar", [r["Hoja de la primera copia"].value for r in self.table("2")[2]])

    def test_no_raw_data_leaks(self):
        for ws in self.wb:
            for row in ws.iter_rows():
                for cell in row:
                    if isinstance(cell.value, str):
                        for bad in ("{", "None", "null", "['", "freight_lines", "__body__", "Invoice", "Purchas"):
                            self.assertNotIn(bad, cell.value)

    def test_supplier_match_and_sheet_e_title(self):
        self.assertIn("E Pedido no válido", self.wb.sheetnames)
        self.assertEqual(LABELS["en"]["sheets"]["E"], "E PO not valid")
        row = make_row(24)
        row["vendor_found_by"] = "bank_account"
        self.assertEqual(self.table("A", self.write([row])[1])[2][0]["Proveedor reconocido por"].value, "Cuenta bancaria")

    def test_bank_account_check(self):
        words = LABELS["es"]["values"]["bank_account_check"]
        for code in ORDER:
            for r in self.table(code)[2]:
                source = next(x for x in self.rows if x["doc_id"] == r["Id. del documento"].value)
                check, cell = source["evidence"].get("bank_account_check"), r["Cuenta bancaria"]
                self.assertEqual(cell.value, words.get(check))
                self.assertEqual(cell.fill.start_color.rgb == "00FBD5D5", check == "differs")
        count = Counter(r["sheet"] for r in self.rows if r["evidence"].get("bank_account_check") == "differs")
        rows = list(self.wb["Resumen"].iter_rows(values_only=True))
        start = next(i for i, r in enumerate(rows) if r[0] == LABELS["es"]["summary"]["bank"]) + 1
        kept = sum(r["reason_code"] == "bank_account_differs" for r in self.rows)
        self.assertGreater(count["0"], kept)
        expected = [("Apartados de la hoja A por este motivo", f"{kept} (están en la hoja 0 Revisar a mano)")]
        expected += [(self.titles[c], str(count[c])) for c in ORDER if count[c] and c != "0"]
        expected += [("0 Revisar a mano, por otro motivo", str(count["0"] - kept))]
        self.assertEqual(self.summary["bank_account_kept_off_a"], kept)
        self.assertGreater(count["A"], 0)
        self.assertEqual([r[:2] for r in rows[start:start + len(expected)]], expected)
        self.assertIsNone(rows[start + len(expected)][0])
        self.assertEqual({c: v["bank_account_differs"] for c, v in self.summary["sheets"].items() if v["bank_account_differs"]}, dict(count))

    def test_bank_account_differs_on_sheet_0(self):
        rows = {r["Id. del documento"].value: r for r in self.table("0")[2]}
        source = next(r for r in self.rows if r["reason_code"] == "bank_account_differs")
        row = rows[source["doc_id"]]
        self.assertEqual(row["Cuenta impresa"].value, "ES00 1111 2222 3333")
        self.assertEqual(row["Cuentas en la ficha del proveedor"].value, "ES0099998888\nES0077776666")
        self.assertIn(f"Pedido en SAP: {source['evidence']['po_number']}", row["Avisos"].value)
        self.assertIn("Saldo tras esta factura: 0,00", row["Avisos"].value)
        self.assertNotIn("Pedido en SAP", row)

    def test_sheet_0_by_kind_of_case(self):
        rows = {r["Tipo de caso"].value: r for r in self.table("0")[2]}
        self.assertEqual(set(rows), set(SHEET_0))
        self.assertEqual(rows["Posible duplicado"]["Qué comprobar"].value,
                         "Se parece a:\nfactura F-77 · 5105600777 · Pagado el 20/12/2026 · 1.210,00 EUR · contabilizado el 02/12/2026\n"
                         "factura F-78 · 1.210,00 EUR · en esta ejecución, hoja A · doc-0024")
        self.assertRegex(rows["Líneas sin casar"]["Qué comprobar"].value,
                         r"^Líneas de la factura sin posición:\nVainilla · cantidad 5 · precio 12,50 · 62,50\n"
                         r"Disponible en el pedido:\n45\d{8} · pos\. 10 · Vainilla bourbon · precio 12,00 · disponible 600,00$")
        self.assertIn("Proveedor del pedido: Nordic Packaging Oy", rows["Proveedor no reconocido"]["Qué comprobar"].value)
        self.assertRegex(rows["Preliminar en el pedido"]["Qué comprobar"].value,
                         r"^Facturas del pedido aún sin contabilizar:\n2 por un total de 410,00\n310,00 · factura P-")
        self.assertIsNone(rows["Abono"]["Qué comprobar"].value)
        counts = Counter(r["reason_code"] for r in self.rows if r["sheet"] == "0")
        held = counts["bank_account_differs"] + counts["possible_duplicate"] + counts["unsure_reading"] + counts["parked_on_order"]
        self.assertEqual(self.summary["sheet_0_reasons"], counts)
        self.assertEqual(self.summary["ready_but_held_back"], held)
        page = [r[:2] for r in self.wb["Resumen"].iter_rows(values_only=True)]
        start = page.index(("Hoja 0 por tipo de caso", None))
        self.assertEqual(page[start + 1][0], f"Listos para contabilizar, pero apartados por las últimas comprobaciones: {held}.")
        labels = LABELS["es"]["values"]["reason_short"]
        self.assertEqual(sorted(page[start + 2:start + 2 + len(counts)]), sorted((labels[c], str(n)) for c, n in counts.items()))
        self.assertEqual([p[0] for p in page[start + 2:start + 2 + len(counts)]], SHEET_0)

    def test_missing_currency_on_a_ready_document_counts_as_held(self):
        row = make_row(24)
        row.update(sheet="0", reason_code="missing_fields", currency=None)
        self.assertEqual(self.write([row, make_row(2)])[0]["ready_but_held_back"], 1)

    def test_paired_by(self):
        labels = LABELS["es"]["values"]["paired_by"]
        seen = set()
        for code in "ABCDF":
            _, heads, rows = self.table(code)
            self.assertEqual(heads.index("Líneas casadas por"), heads.index("Cómo se comparó") + 1)
            for r in rows:
                source = next(x for x in self.rows if x["doc_id"] == r["Id. del documento"].value)
                self.assertEqual(r["Líneas casadas por"].value, labels.get(source["evidence"]["paired_by"]))
                seen.add(r["Líneas casadas por"].value)
        self.assertLessEqual(set(labels.values()), seen)

    def test_taken_by_earlier_and_positions(self):
        first, row = make_row(24, CASES[-1]), make_row(25, ("B", "amount_gap", 7))
        row["evidence"]["taken_by_earlier"] = [{"doc_id": "doc-0024", "value": "1250.00"}]
        _, wb = self.write([first, row])
        self.assertIn("Factura anterior: 1.250,00 · factura 2026/00024 · doc-0024", self.table("B", wb)[2][0]["Avisos"].value)
        texts = [r["Posiciones borradas o bloqueadas"].value for r in self.table("E")[2] if r["Posiciones borradas o bloqueadas"].value]
        self.assertRegex(texts[0], r"^(45\d{8}) · pos\. 10\n\1 · pos\. 20$")

    def test_unknown_evidence_is_still_shown(self):
        row = make_row(24)
        row["evidence"]["new_fact"] = "valor nuevo"
        _, wb = self.write([row])
        self.assertIn("ew_fact: valor nuevo", self.table("A", wb)[2][0]["Avisos"].value)

    def test_parked_given_as_count_and_total(self):
        row = make_row(24)
        row["evidence"]["parked_on_po"] = {"count": 2, "total": "310.00", "documents": [
            {"reference": "P-1", "doc_number": "5109000001", "net_amount": "310.00", "gross_amount": "375.10", "currency": "EUR"},
            {"reference": "P-2", "doc_number": None, "net_amount": None, "gross_amount": None, "currency": None}]}
        _, wb = self.write([row])
        self.assertEqual(self.table("A", wb)[2][0]["Facturas del pedido aún sin contabilizar"].value,
                         "2 por un total de 310,00\n310,00 · factura P-1 · doc. SAP 5109000001\nfactura P-2")
        row["evidence"]["parked_on_po"] = {"count": 0, "total": "0.00", "documents": []}
        self.assertIsNone(self.table("A", self.write([row])[1])[2][0]["Facturas del pedido aún sin contabilizar"].value)
        row["evidence"]["parked_on_po"] = {"count": 3, "total": "1500.00"}
        _, wb = self.write([row])
        self.assertEqual(self.table("A", wb)[2][0]["Facturas del pedido aún sin contabilizar"].value, "3 por un total de 1.500,00")

    def test_hostile_text_stays_text(self):
        row = make_row(24)
        row["subject"], row["vendor_name"], row["sender"] = '=HYPERLINK("http://x","y")', "A\x07B\ud800", "#N/A"
        _, wb = self.write([row])
        cells = self.table("A", wb)[2][0]
        self.assertEqual((cells["Asunto del correo"].data_type, cells["Asunto del correo"].value), ("s", row["subject"]))
        self.assertEqual((cells["Proveedor"].value, cells["Remitente"].data_type), ("AB", "s"))
        row["subject"] = "<script>alert(1)</script>"
        write_preview([row], self.dir / "h.html", {"as_of": AS_OF})
        self.assertNotIn("<script>alert", (self.dir / "h.html").read_text(encoding="utf-8"))

    def test_empty_sheets(self):
        for rows in ([], [make_row(24)]):
            _, wb = self.write(rows)
            ws, heads, _ = self.table("D", wb)
            self.assertEqual(heads[0], "Recibida el")
            self.assertEqual((ws["A2"].value, ws.max_row), ("Hoy no hay nada en esta hoja.", 2))

    def test_summary_numbers(self):
        counts = Counter(r["sheet"] for r in self.rows)
        who = Counter(r["who_acts"] for r in self.rows)
        net, freight = {}, Counter()
        for r in self.rows:
            freight[r["sheet"], r["freight"]] += 1
            if r["net_amount"]:
                key = (r["sheet"], r["currency"])
                net[key] = net.get(key, 0) + Decimal(r["net_amount"])
        self.assertEqual({k: v["count"] for k, v in self.summary["sheets"].items()}, counts)
        self.assertEqual({k: v["count"] for k, v in self.summary["who_acts"].items()}, who)
        ws = self.wb["Resumen"]
        rows = list(ws.iter_rows(values_only=True))
        top = next(i for i, r in enumerate(rows) if r[0] == "Hoja")
        heads = rows[top]
        for i, code in enumerate(ORDER, top + 1):
            r = dict(zip(heads, rows[i]))
            self.assertEqual((r["Hoja"], r["Documentos"]), (self.titles[code], counts[code]))
            self.assertEqual(r["Facturas de transportista"], freight[code, "carrier_invoice"])
            self.assertEqual(r["Facturas que incluyen transporte"], freight[code, "freight_lines"])
            for currency in ("EUR", "USD"):
                expected = net.get((code, currency))
                self.assertEqual(self.summary["sheets"][code]["net"].get(currency), expected and str(expected))
                if expected is None:
                    self.assertIsNone(r[f"Neto {currency}"])
                else:
                    self.assertAlmostEqual(r[f"Neto {currency}"], float(expected), places=2)
        for key, label in LABELS["es"]["who_acts"].items():
            self.assertTrue(any(r[0] == label and r[3] == who[key] for r in rows))
        self.assertIsInstance(ws["B2"].value, dt.datetime)
        self.assertEqual(ws["B3"].value, 100)

    def test_changes_since_last_run(self):
        now, before = {r["doc_id"]: r["sheet"] for r in self.rows}, {r["doc_id"]: r["sheet"] for r in self.previous}
        c = self.summary["changes"]
        self.assertEqual({m["doc_id"] for m in c["moved_to_a"]}, {d for d in now if d in before and now[d] == "A" != before[d]})
        self.assertEqual((len(c["moved_to_a"]), len(c["moved"])), (2, 1))
        self.assertEqual(c["moved"][0], {"doc_id": c["moved"][0]["doc_id"], "from": "E", "to": "F"})
        self.assertEqual(set(c["new"]), {"doc-0000", "doc-0001", "doc-0002"})
        self.assertEqual(set(c["gone"]), {"doc-9001", "doc-9002"})
        first = [c.value for c in self.wb["Resumen"]["A"]]
        lines = ["Han pasado a la hoja A: 2", "Otros cambios de hoja: 1", "Nuevos: 3", "Ya no están: 2"]
        self.assertEqual([v for v in first if v in lines], lines)
        alerts = [r["Avisos"].value or "" for r in self.table("A")[2]]
        self.assertEqual(sum("Antes estaba en la hoja D Sin entrada" in a for a in alerts), 2)
        self.assertIsNone(self.write(self.rows)[0]["changes"])

    def test_same_input_same_bytes(self):
        self.write(self.rows, "one.xlsx")
        time.sleep(1.1)
        self.write(list(reversed(self.rows)), "two.xlsx")
        self.assertEqual((self.dir / "one.xlsx").read_bytes(), (self.dir / "two.xlsx").read_bytes())

    def test_preview_has_the_same_sheets(self):
        for language in ("es", "en"):
            summary = write_preview(self.rows, self.dir / "p.html", {"language": language, "as_of": AS_OF}, self.previous)
            page = (self.dir / "p.html").read_text(encoding="utf-8")
            places = [page.index(f">{LABELS[language]['sheets'][c]}<") for c in ["summary"] + ORDER]
            self.assertEqual(places, sorted(places))
            self.assertNotIn("http", page)
            self.assertEqual(summary["sheets"]["A"]["count"], self.summary["sheets"]["A"]["count"])

    def test_command_line(self):
        for name, data in (("r.json", self.rows), ("p.json", self.previous), ("c.json", self.config), ("bad.json", [{"doc_id": "x"}])):
            (self.dir / name).write_text(json.dumps(data), encoding="utf-8")
        run = lambda *a: subprocess.run([sys.executable, "-m", "core.render_cli", *map(str, a)], cwd=ROOT, capture_output=True, encoding="utf-8")
        d = self.dir
        good = run("--results", d / "r.json", "--out", d / "cli.xlsx", "--html", d / "cli.html", "--previous", d / "p.json", "--config", d / "c.json")
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertEqual(json.loads(good.stdout), json.loads(json.dumps(self.summary)))
        self.assertEqual((d / "cli.xlsx").read_bytes(), (d / "es.xlsx").read_bytes())
        self.assertTrue((d / "cli.html").exists())
        self.assertEqual(run("--results", d / "bad.json", "--out", d / "no.xlsx").returncode, 1)
        self.assertFalse((d / "no.xlsx").exists())

    def test_three_thousand_rows_are_quick(self):
        rows = make_rows(3000)
        start = time.perf_counter()
        write_workbook(rows, self.dir / "big.xlsx", self.config)
        seconds = time.perf_counter() - start
        print(f"\n3,000 rows written in {seconds:.1f} s")
        self.assertLess(seconds, 20)


if __name__ == "__main__":
    unittest.main()
