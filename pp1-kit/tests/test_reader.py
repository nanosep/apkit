"""Tests of the reader. No model call, no network: the model is a function that returns canned answers.

    python -m unittest tests.test_reader        (from the kit's root folder)
"""
import json
import sys
import tempfile
import unittest
from email.message import EmailMessage
from pathlib import Path

import fitz

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from contracts.validate import validate_table  # noqa: E402
from reader import einvoice, merge, model, prepare, read  # noqa: E402

UBL = """<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
 xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
 xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
 <cbc:ID>F-001/26</cbc:ID><cbc:IssueDate>2026-12-01</cbc:IssueDate><cbc:InvoiceTypeCode>380</cbc:InvoiceTypeCode>
 <cbc:Note>Extra order 4500099999</cbc:Note><cbc:DocumentCurrencyCode>EUR</cbc:DocumentCurrencyCode>
 <cac:OrderReference><cbc:ID>4500012345</cbc:ID></cac:OrderReference>
 <cac:AccountingSupplierParty><cac:Party>
  <cac:PartyTaxScheme><cbc:CompanyID>NL111111111B01</cbc:CompanyID><cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:PartyTaxScheme>
  <cac:PartyLegalEntity><cbc:RegistrationName>Muster B.V.</cbc:RegistrationName></cac:PartyLegalEntity></cac:Party></cac:AccountingSupplierParty>
 <cac:AllowanceCharge><cbc:ChargeIndicator>true</cbc:ChargeIndicator><cbc:AllowanceChargeReason>Freight</cbc:AllowanceChargeReason>
  <cbc:Amount currencyID="EUR">50.00</cbc:Amount></cac:AllowanceCharge>
 <cac:TaxTotal><cbc:TaxAmount currencyID="EUR">220.50</cbc:TaxAmount></cac:TaxTotal>
 <cac:LegalMonetaryTotal><cbc:TaxExclusiveAmount currencyID="EUR">1050.00</cbc:TaxExclusiveAmount>
  <cbc:TaxInclusiveAmount currencyID="EUR">1270.50</cbc:TaxInclusiveAmount></cac:LegalMonetaryTotal>
 <cac:InvoiceLine><cbc:ID>1</cbc:ID><cbc:InvoicedQuantity unitCode="KGM">100</cbc:InvoicedQuantity>
  <cbc:LineExtensionAmount currencyID="EUR">1000.00</cbc:LineExtensionAmount>
  <cac:OrderLineReference><cbc:LineID>00020</cbc:LineID></cac:OrderLineReference>
  <cac:Item><cbc:Name>Starch</cbc:Name></cac:Item><cac:Price><cbc:PriceAmount currencyID="EUR">10.00</cbc:PriceAmount></cac:Price>
 </cac:InvoiceLine></Invoice>"""

CII = """<rsm:CrossIndustryInvoice xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"
 xmlns:ram="urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100"
 xmlns:udt="urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100">
 <rsm:ExchangedDocument><ram:ID>G-7</ram:ID><ram:TypeCode>381</ram:TypeCode>
  <ram:IssueDateTime><udt:DateTimeString format="102">20261203</udt:DateTimeString></ram:IssueDateTime></rsm:ExchangedDocument>
 <rsm:SupplyChainTradeTransaction><ram:ApplicableHeaderTradeAgreement>
  <ram:SellerTradeParty><ram:Name>Beispiel GmbH</ram:Name><ram:SpecifiedTaxRegistration><ram:ID schemeID="VA">DE123</ram:ID></ram:SpecifiedTaxRegistration></ram:SellerTradeParty>
  <ram:BuyerOrderReferencedDocument><ram:IssuerAssignedID>NA</ram:IssuerAssignedID></ram:BuyerOrderReferencedDocument></ram:ApplicableHeaderTradeAgreement>
  <ram:ApplicableHeaderTradeSettlement><ram:InvoiceCurrencyCode>EUR</ram:InvoiceCurrencyCode>
  <ram:SpecifiedTradeSettlementHeaderMonetarySummation><ram:TaxBasisTotalAmount>10.00</ram:TaxBasisTotalAmount>
  <ram:TaxTotalAmount currencyID="EUR">1.90</ram:TaxTotalAmount><ram:GrandTotalAmount>11.90</ram:GrandTotalAmount>
  </ram:SpecifiedTradeSettlementHeaderMonetarySummation></ram:ApplicableHeaderTradeSettlement></rsm:SupplyChainTradeTransaction></rsm:CrossIndustryInvoice>"""


def pdf(*pages, **save):
    doc = fitz.open()
    for text in pages:
        doc.new_page().insert_text((50, 70), text)
    return doc.tobytes(**save)


PLAIN_PDF = pdf("INVOICE F-1\nPurchase order 4500012345\nNet 100.00  VAT 21.00  Total 121.00 EUR\nPallets, 2 x 50.00")


def mail_bytes(body="Please find our invoice attached.", files=(), message_id="<1@a.example>", html=None):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = "Supplier <ar@a.example>", "ap@b.example", "Invoice"
    m["Date"] = "Mon, 07 Dec 2026 07:18:00 +0100"
    if message_id:
        m["Message-ID"] = message_id
    m.set_content(body)
    if html:
        m.add_alternative(html, subtype="html")
    for name, data, mime, *inline in files:
        main, sub = mime.split("/")
        extra = {"disposition": "inline", "cid": "<%s>" % name} if inline else {}
        m.add_attachment(data, maintype=main, subtype=sub, filename=name, **extra)
    return m.as_bytes()


def entry(**changes):
    e = read.blank_entry("invoice", 0.99)
    e.update(vendor_name="Supplier B.V.", invoice_number="F-1", invoice_date="2026-12-01", currency="EUR", net_amount="100.00",
             tax_amount="21.00", gross_amount="121.00", po_numbers=["4500012345"],
             lines=[{"text": "Pallets", "quantity": "2", "unit": "EA", "unit_price": "50.00", "amount": "100.00",
                     "po_number": None, "po_item": "00010", "po_item_label": "Order line", "kind": "goods"}])
    e.update(changes)
    return e


def answer(*entries):
    return {"is_document": bool(entries), "documents": list(entries)}


XML_ANSWER = {"line_kinds": ["goods", "freight"], "freight": "freight_lines", "freight_evidence": "Freight 50.00",
              "po_numbers_in_text": ["4500099999"], "page_net_amount": None, "page_gross_amount": None,
              "unsure_fields": [], "notes": None}


class Case(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        self.seen = []

    def save(self, raw, name="a.eml"):
        path = self.dir / "in" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        return path

    def reader(self, replies, cache=False):
        """A Reader whose model answers by what the message contains: {text to look for: answer, list of answers or text}."""
        def backend(system, content, model_name):
            text = "".join(b["text"] for b in content if b["type"] == "text")
            self.seen.append(content)
            for needle, reply in replies.items():
                if needle in text:
                    reply = reply.pop(0) if isinstance(reply, list) else reply
                    return {"text": reply if isinstance(reply, str) else json.dumps(reply), "cost_usd": 0.001}
            raise AssertionError("no canned answer for: " + text[:300])
        return model.Reader("fake", self.dir / "cache" if cache else None, backend)

    def run_folder(self, replies, **options):
        rows, failures, stats = read.read_folder(self.dir / "in", self.reader(replies), 1, **options)
        self.assertEqual(validate_table("invoices", rows), [])
        return rows, failures, stats


class EmailTests(Case):
    def test_header_fields_and_documents(self):
        m = prepare.open_email(self.save(mail_bytes(files=[("f.pdf", PLAIN_PDF, "application/pdf"), ("f.xml", UBL.encode(), "application/xml")])))
        self.assertEqual((m.email_id, m.received_at, m.subject), ("<1@a.example>", "2026-12-07T06:18:00Z", "Invoice"))
        self.assertEqual([(d.name, d.read_source) for d in m.docs],
                         [("__body__", "email_body"), ("f.pdf", "pdf_text"), ("f.xml", "xml")])
        self.assertIn("4500012345", m.docs[1].text)
        self.assertEqual(len(m.docs[1].images), 1)

    def test_received_header_wins_over_date(self):
        raw = b"Received: from x by y; Tue, 08 Dec 2026 10:00:00 +0000\r\n" + mail_bytes()
        self.assertEqual(prepare.open_email(self.save(raw)).received_at, "2026-12-08T10:00:00Z")

    def test_scan_becomes_picture(self):
        page = fitz.open(stream=PLAIN_PDF, filetype="pdf")[0].get_pixmap()
        scan = fitz.open()
        scan.new_page().insert_image(fitz.Rect(0, 0, 595, 842), pixmap=page)
        for name, data in (("scan.pdf", scan.tobytes()), ("photo.png", page.tobytes("png"))):
            d = prepare.open_document(name, data)
            self.assertEqual((d.read_source, d.error, len(d.images), d.text), ("image", None, 1, ""))

    def test_tif_keeps_its_pages_and_its_resolution(self):
        import io
        from PIL import Image
        out = io.BytesIO()
        pages = [Image.new("1", (1200, 1600), 1) for _ in range(2)]
        pages[0].save(out, "TIFF", save_all=True, append_images=pages[1:], dpi=(200, 200))
        d = prepare.open_document("scan.tif", out.getvalue())
        self.assertEqual([Image.open(io.BytesIO(x)).size for x in d.images], [(1200, 1600)] * 2)

    def test_files_that_do_not_open_are_reported(self):
        locked = pdf("secret", encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="a", user_pw="b")
        for name, data, why in (("a.pdf", locked, "password"), ("b.pdf", b"%PDF-1.4 rubbish", "will not open"),
                                ("c.zip", b"PK\x05\x06" + b"\0" * 18, "type"), ("d.pdf", b"", "empty")):
            self.assertIn(why, prepare.open_document(name, data).error or "", name)

    def test_logo_is_skipped_and_reported_but_a_photo_is_kept(self):
        def png(side):
            return fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, side, side), False).tobytes("png")
        m = prepare.open_email(self.save(mail_bytes(files=[("logo.png", png(80), "image/png", True), ("photo.png", png(900), "image/png", True)])))
        self.assertEqual([d.name for d in m.docs], ["__body__", "photo.png"])
        self.assertEqual([s[0] for s in m.skipped], ["logo.png"])

    def test_attached_email_and_repeated_names(self):
        inner = EmailMessage()
        inner["Subject"], inner["From"] = "old", "x@a.example"
        inner.set_content("inner text")
        inner.add_attachment(PLAIN_PDF, maintype="application", subtype="pdf", filename="f.pdf")
        outer = EmailMessage()
        outer["Message-ID"] = "<2@a.example>"
        outer.set_content("see below")
        outer.add_attachment(inner)
        for _ in range(2):
            outer.add_attachment(PLAIN_PDF, maintype="application", subtype="pdf", filename="same.pdf")
        names = [d.name for d in prepare.open_email(self.save(outer.as_bytes())).docs]
        self.assertEqual(names, ["__body__", "attached message", "attached message/f.pdf", "same.pdf", "same.pdf#2"])

    def test_html_body(self):
        m = prepare.open_email(self.save(mail_bytes(body="", html="<style>x</style><p>When will you pay F&#45;1?</p>")))
        self.assertEqual(m.docs[0].text, "When will you pay F-1?")


class EinvoiceTests(Case):
    def test_ubl(self):
        got = einvoice.read_einvoice(UBL.encode())
        f = got["fields"]
        self.assertEqual((got["doc_type"], f["invoice_number"], f["invoice_date"], f["net_amount"], f["tax_amount"], f["gross_amount"]),
                         ("invoice", "F-001/26", "2026-12-01", "1050.00", "220.50", "1270.50"))
        self.assertEqual((f["vendor_name"], f["vendor_vat"], f["po_numbers"]), ("Muster B.V.", "NL111111111B01", ["4500012345"]))
        self.assertEqual([(x["text"], x["amount"], x["unit"], x["po_item"]) for x in f["lines"]],
                         [("Starch", "1000.00", "KGM", "20"), ("Freight", "50.00", None, None)])

    def test_cii_credit_note_and_placeholder_order(self):
        got = einvoice.read_einvoice(CII.encode())
        self.assertEqual((got["doc_type"], got["fields"]["invoice_date"], got["fields"]["po_numbers"], got["fields"]["tax_amount"]),
                         ("credit_note", "2026-12-03", [], "1.90"))

    def test_other_xml_goes_to_the_model(self):
        d = prepare.open_document("x.xml", b"<?xml version='1.0'?><Fattura><Numero>1</Numero></Fattura>")
        self.assertIsNone(d.einvoice)
        self.assertIn("<Numero>1</Numero>", d.text)

    def test_row_from_data(self):
        self.save(mail_bytes(files=[("f.xml", UBL.encode(), "application/xml")]))
        rows, _, _ = self.run_folder({"text of this email": answer(), "LINES": XML_ANSWER})
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["read_source"], r["doc_type_confidence"], r["freight"]), ("xml", 1.0, "freight_lines"))
        self.assertEqual(r["po_numbers"], ["4500012345", "4500099999"])
        self.assertEqual([ln["kind"] for ln in r["lines"]], ["goods", "freight"])
        self.assertEqual(r["unsure_fields"], [])

    def hybrid(self, *extra_files, **page):
        """A PDF with e-invoice data inside, whose page is read as `page` says."""
        doc = fitz.open(stream=PLAIN_PDF, filetype="pdf")
        doc.embfile_add("factur-x.xml", UBL.encode())
        self.save(mail_bytes(body="", files=[("f.pdf", doc.tobytes(), "application/pdf"), *extra_files]))
        same = dict(invoice_number="F-001/26", net_amount="1050", tax_amount="220.5", gross_amount="1270.50",
                    vendor_vat="NL 1111.11.111.B01", lines=[])
        return self.run_folder({"LINES": XML_ANSWER, "attached file f.pdf": answer(entry(**dict(same, **page)))})[0]

    def test_data_inside_a_pdf_that_agrees_with_the_page(self):
        r, = self.hybrid()
        self.assertEqual((r["conflicting_fields"], r["read_source"], r["file_name"]), ([], "xml", "f.pdf"))
        self.assertNotIn("CONFLICT", r["reader_notes"] or "")

    def test_data_inside_a_pdf_that_disagrees_with_the_page(self):
        changed = dict(net_amount="950.00", gross_amount="1149.50", tax_amount="199.50", invoice_date="2026-12-05")
        r, = self.hybrid(**changed)
        self.assertEqual((r["gross_amount"], r["conflicting_fields"]),
                         ("1270.50", ["invoice_date", "net_amount", "tax_amount", "gross_amount"]))
        self.assertIn("CONFLICT gross_amount: 1270.50 (data in f.pdf) / 1149.50 (page of f.pdf)", r["reader_notes"])
        r, = self.hybrid(("f.xml", UBL.encode(), "application/xml"), **changed)      # the finding survives the join of files
        self.assertIn("gross_amount", r["conflicting_fields"])
        self.assertIn("CONFLICT gross_amount", r["reader_notes"])


class RowTests(Case):
    def one_pdf(self, *entries):
        self.save(mail_bytes(body="", files=[("f.pdf", PLAIN_PDF, "application/pdf")]))
        return self.run_folder({"attached file f.pdf": answer(*entries)})[0]

    def test_code_fills_what_code_knows(self):
        r = self.one_pdf(entry())[0]
        self.assertEqual((r["email_id"], r["sender"], r["file_name"], r["read_source"]),
                         ("<1@a.example>", "Supplier <ar@a.example>", "f.pdf", "pdf_text"))
        self.assertEqual((r["lines"][0]["po_item"], r["unsure_fields"], r["reader_notes"]), ("10", [], None))

    def test_several_invoices_in_one_file(self):
        rows = self.one_pdf(entry(), entry(invoice_number="F-2"), entry(invoice_number="F-3"))
        self.assertEqual([r["invoice_number"] for r in rows], ["F-1", "F-2", "F-3"])
        self.assertEqual(len({r["doc_id"] for r in rows}), 3)
        self.assertIn("F-2 is not in the text", rows[1]["reader_notes"])

    def test_doubts_are_added_and_values_are_not_touched(self):
        r = self.one_pdf(entry(gross_amount="122.00", po_numbers=["4500099999"]))[0]
        self.assertEqual((r["gross_amount"], r["po_numbers"]), ("122.00", ["4500099999"]))
        self.assertEqual(r["unsure_fields"], ["net_amount", "tax_amount", "gross_amount", "po_numbers"])

    def test_wrong_line_sum_and_product(self):
        line = dict(entry()["lines"][0], quantity="3")
        r = self.one_pdf(entry(lines=[line, dict(line, quantity="2")]))[0]
        self.assertIn("lines", r["unsure_fields"])
        self.assertIn("line 1: quantity x price", r["reader_notes"])
        self.assertIn("add up to 200.00", r["reader_notes"])

    def test_a_thousandfold_quantity_and_a_bad_iban_get_one_second_look(self):
        self.save(mail_bytes(body="", files=[("f.pdf", PLAIN_PDF, "application/pdf")]))
        line = dict(entry()["lines"][0], quantity="0.002")
        wrong = answer(entry(lines=[line], vendor_iban="NL59 ZWDB 0910 9521 79"))
        rows, _, _ = self.run_folder({"f.pdf": [wrong, answer(entry(vendor_iban="NL56 ZWDB 0910 9521 79"))]})
        self.assertEqual((rows[0]["lines"][0]["quantity"], rows[0]["unsure_fields"], len(self.seen)), ("2", [], 2))
        rows, _, _ = self.run_folder({"f.pdf": [wrong, wrong]})      # it stays: taken as printed, with the doubt
        self.assertEqual((rows[0]["lines"][0]["quantity"], rows[0]["unsure_fields"]), ("0.002", ["vendor_iban", "lines"]))
        rows, _, _ = self.run_folder({"f.pdf": [wrong, "rubbish", "rubbish"]})
        self.assertEqual(rows[0]["lines"][0]["quantity"], "0.002")

    def test_position_that_is_no_number(self):
        r = self.one_pdf(entry(lines=[dict(entry()["lines"][0], po_item="A7")]))[0]
        self.assertEqual((r["lines"][0]["po_item"], r["unsure_fields"]), (None, ["lines"]))

    def test_unreadable_file_gives_a_row_without_a_model_call(self):
        self.save(mail_bytes(body="", files=[("bad.pdf", b"%PDF-1.4 rubbish", "application/pdf")]))
        rows, _, _ = self.run_folder({})
        self.assertEqual((rows[0]["doc_type"], rows[0]["doc_type_confidence"], self.seen), ("unreadable", 1.0, []))
        self.assertIn("will not open", rows[0]["reader_notes"])

    def test_email_without_attachment_is_the_document(self):
        self.save(mail_bytes(body="When will you pay invoice F-1?"))
        rows, _, _ = self.run_folder({"When will you pay": answer(dict(read.blank_entry("payment_question", 0.97), invoice_number="F-1"))})
        self.assertEqual((rows[0]["file_name"], rows[0]["doc_type"], rows[0]["read_source"]), ("__body__", "payment_question", "email_body"))

    def test_empty_email_still_gives_a_row(self):
        self.save(mail_bytes(body=""))
        rows, _, _ = self.run_folder({})
        self.assertEqual((rows[0]["doc_type"], rows[0]["file_name"]), ("other", "__body__"))

    def test_cover_note_gives_no_row_and_is_counted(self):
        self.save(mail_bytes(files=[("f.pdf", PLAIN_PDF, "application/pdf")]))
        rows, _, stats = self.run_folder({"text of this email": answer(), "attached file f.pdf": answer(entry())})
        self.assertEqual((len(rows), stats["cover_notes"], stats["documents"]), (1, 1, 1))

    def test_a_row_counter_is_not_an_order_position(self):
        def item(label, text="Pallets", po_item="10"):
            line = dict(entry()["lines"][0], po_item=po_item, po_item_label=label, text=text)
            e = entry(lines=[line])
            read.drop_row_counters(e)
            self.assertNotIn("po_item_label", e["lines"][0])
            return e["lines"][0]["po_item"]
        for label in (None, "", "Pos.", "POS 10", "Nr.", "#", "Lín.", "No. 10"):
            self.assertIsNone(item(label), label)
        for label in ("Orderregel", "Bestellposition 10", "PO 4500012345 pos. 10", "Your order line", "PO item"):
            self.assertEqual(item(label), "10", label)
        self.assertEqual(item("(pos. 10)", "Orange oil (pos. 10)"), "10")
        self.assertIsNone(item("Pos.", "Orange oil (pos. 20)"))


class MergeTests(Case):
    XML_SAME = UBL.replace("F-001/26", "F-1").replace(">Extra order 4500099999<", "><").replace("1050.00", "100.00").replace(
        "220.50", "21.00").replace("1270.50", "121.00")

    def mail(self, *files, **answers):
        """Files by name; every PDF is answered with the entries given for its stem."""
        data = {"xml": (self.XML_SAME.encode(), "application/xml"), "pdf": (PLAIN_PDF, "application/pdf")}
        parts = [(f, *(data[f[-3:]] if isinstance(f, str) else ())) for f in files]
        self.save(mail_bytes(body="", files=parts))
        replies = {"LINES": dict(XML_ANSWER, po_numbers_in_text=[], freight="none", freight_evidence=None)}
        replies.update({"attached file %s.pdf" % k: answer(*v) for k, v in answers.items()})
        return self.run_folder(replies)

    def test_data_file_and_its_picture_that_agree(self):
        same = entry(vendor_vat="nl 111.111.111.B01", vendor_iban="NL56 ZWDB 0910 9521 79", net_amount="100", po_numbers=["45000 12345"])
        rows, _, stats = self.mail("F1.pdf", "F1.xml", F1=[same])
        self.assertEqual((len(rows), len(stats["per_file"])), (1, 2))
        r = rows[0]
        self.assertEqual((r["file_name"], r["read_source"], r["conflicting_fields"]), ("F1.xml", "xml", []))
        self.assertIn("same invoice also in F1.pdf", r["reader_notes"])
        self.assertEqual((r["vendor_iban"], r["po_numbers"]), ("NL56 ZWDB 0910 9521 79", ["4500012345"]))     # filled; not doubled
        self.assertIn("vendor_iban taken from F1.pdf", r["reader_notes"])

    def test_data_file_and_its_picture_that_disagree(self):
        rows, _, _ = self.mail("F1.pdf", "F1.xml", F1=[entry(gross_amount="120.00", tax_amount="20.00", po_numbers=["4500077777"])])
        self.assertEqual((len(rows), rows[0]["gross_amount"]), (1, "121.00"))
        self.assertEqual(rows[0]["conflicting_fields"], ["tax_amount", "gross_amount", "po_numbers"])
        self.assertIn("CONFLICT gross_amount: 121.00 (F1.xml) / 120.00 (F1.pdf)", rows[0]["reader_notes"])
        self.assertEqual(rows[0]["po_numbers"], ["4500012345"])

    def test_another_number_in_the_picture_of_the_data_file(self):
        rows, _, _ = self.mail("F1.pdf", "F1.xml", F1=[entry(invoice_number="F-9")])
        self.assertEqual((len(rows), rows[0]["conflicting_fields"]), (1, ["invoice_number"]))

    def test_three_files(self):
        rows, _, _ = self.mail("F1.pdf", "copy.pdf", "F1.xml", F1=[entry()], copy=[entry(currency="USD")])
        self.assertEqual((len(rows), rows[0]["file_name"], rows[0]["conflicting_fields"]), (1, "F1.xml", ["currency"]))
        self.assertIn("CONFLICT currency: EUR (F1.xml) / EUR (F1.pdf) / USD (copy.pdf)", rows[0]["reader_notes"])

    def test_two_pictures_without_a_data_file(self):
        rows, _, _ = self.mail("a.pdf", "b.pdf", a=[entry()], b=[entry()])
        self.assertEqual((len(rows), rows[0]["file_name"], rows[0]["conflicting_fields"]), (1, "a.pdf", []))

    def test_different_invoices_stay_apart(self):
        rows, _, _ = self.mail("a.pdf", "b.pdf", "F1.xml", a=[entry(invoice_number="F-7"), entry(invoice_number="F-8")],
                               b=[entry(invoice_number="F-9", invoice_date="2026-11-01")])
        self.assertEqual([r["invoice_number"] for r in rows], ["F-7", "F-8", "F-9", "F-1"])
        self.assertTrue(all(r["conflicting_fields"] == [] and "same invoice" not in (r["reader_notes"] or "") for r in rows))

    def test_an_invoice_and_its_credit_note_with_one_number_stay_apart(self):
        rows, _, _ = self.mail("a.pdf", "b.pdf", a=[entry()], b=[entry(doc_type="credit_note")])
        self.assertEqual(len(rows), 2)

    def test_what_counts_as_the_same_value(self):
        same = [("gross_amount", "1284.5", "1284.50"), ("invoice_date", "2026-12-07", "2026-07-12"), ("invoice_number", "2026/0447", "2026 0447"),
                ("vendor_iban", "DE24 7005 1432 0234 0467 77", "DE24700514320234046777"), ("vendor_vat", "BE 0247.676.971", "0247676971"),
                ("po_numbers", ["4500012345"], ["4500012345", "4500012346"])]
        other = [("gross_amount", "9401.00", "8453.00"), ("gross_amount", "100.00", "-100.00"), ("invoice_date", "2026-12-07", "2026-12-08"),
                 ("invoice_number", "F-1", "F-11"), ("vendor_iban", "NL56ZWDB0910952179", "LT283250024719384602"), ("currency", "EUR", "USD"),
                 ("vendor_vat", "BE0247676971", "BE0247676972"), ("po_numbers", ["4500012345"], ["4500012346"])]
        for name, a, b in same:
            self.assertTrue(merge.agree(name, a, b), (name, a, b))
        for name, a, b in other:
            self.assertFalse(merge.agree(name, a, b), (name, a, b))
        self.assertTrue(merge.agree("net_amount", "284.00", "-284.00", credit=True))

    def test_a_misread_bank_account_is_a_doubt_not_a_conflict(self):
        good, bad = "NL56 ZWDB 0910 9521 79", "NL59 ZWDB 0910 9521 79"
        rows, _, _ = self.mail("a.pdf", "b.pdf", a=[entry(vendor_iban=bad)], b=[entry(vendor_iban=good)])
        self.assertEqual((rows[0]["vendor_iban"], rows[0]["conflicting_fields"]), (good, []))
        self.assertIn("vendor_iban", rows[0]["unsure_fields"])


class IdTests(Case):
    def test_doc_id_is_stable(self):
        self.assertEqual(read.doc_id("<1@a.example>", "f.pdf", 0), "de404a3c6fb3d8a1")
        self.assertNotEqual(read.doc_id("<1@a.example>", "f.pdf", 0), read.doc_id("<1@a.example>", "f.pdf", 1))

    def test_same_id_after_moving_the_file(self):
        ids = []
        for name in ("one.eml", "deeper/two.eml"):
            for p in (self.dir / "in").rglob("*.eml"):
                p.unlink()
            self.save(mail_bytes(body="", files=[("f.pdf", PLAIN_PDF, "application/pdf")]), name)
            ids.append(self.run_folder({"f.pdf": answer(entry())})[0][0]["doc_id"])
        self.assertEqual(ids[0], ids[1])

    def test_same_message_twice_is_read_once_and_reported(self):
        raw = mail_bytes(body="", files=[("f.pdf", PLAIN_PDF, "application/pdf")])
        self.save(raw, "a.eml")
        self.save(raw, "b.eml")
        self.save(mail_bytes(body="other text entirely, same id"), "c.eml")
        rows, _, stats = self.run_folder({"f.pdf": answer(entry()), "other text": answer(read.blank_entry("other", 0.9))})
        self.assertEqual((len(rows), len(stats["reports"])), (2, 2))


class ModelTests(Case):
    def setUp(self):
        super().setUp()
        self.save(mail_bytes(body="", files=[("f.pdf", PLAIN_PDF, "application/pdf")]))

    def test_broken_answers_fail_loudly_and_nothing_is_written(self):
        out = self.dir / "invoices.json"
        broken = [json.dumps(answer(entry(net_amount="1.284,50"))), "I think this is an invoice", json.dumps({"documents": []})]
        rows, failures, _ = self.run_folder({"f.pdf": list(broken)})
        self.assertEqual(rows, [])
        self.assertIn("f.pdf", failures[0])
        self.assertIn("1.284,50", failures[0])
        sys.modules["reader_test_backend"] = type(sys)("reader_test_backend")
        self.addCleanup(sys.modules.pop, "reader_test_backend")
        sys.modules["reader_test_backend"].answer = lambda system, content, name: {"text": "nonsense", "cost_usd": 0}
        args = ["--input", str(self.dir / "in"), "--out", str(out), "--backend", "reader_test_backend:answer"]
        self.assertEqual(self.quiet(args), 1)
        self.assertFalse(out.exists())
        self.assertEqual(self.quiet(args + ["--failed-to-sheet-0"]), 0)
        row = json.loads(out.read_text(encoding="utf-8"))[0]
        self.assertEqual((row["doc_type"], row["doc_type_confidence"]), ("unreadable", 0.0))

    def quiet(self, args):
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()):
            return read.main(args)

    def test_a_rejected_answer_is_asked_again_with_the_reason(self):
        rows, failures, _ = self.run_folder({"f.pdf": [json.dumps(answer(entry(doc_type="bill"))), json.dumps(answer(entry()))]})
        self.assertEqual((len(rows), failures, len(self.seen)), (1, [], 2))
        self.assertIn("'bill' is not one of", self.seen[1][-1]["text"])

    def test_cache(self):
        for expected in ((1, 0), (0, 1)):
            r = self.reader({"f.pdf": answer(entry())}, cache=True)
            read.read_folder(self.dir / "in", r, 1)
            self.assertEqual((r.calls, r.cache_hits), expected)

    def test_a_session_with_tools_is_discarded(self):
        def run(cmd, **kw):
            lines = [{"type": "system", "subtype": "init", "tools": self.tools},
                     {"type": "result", "result": "{}", "total_cost_usd": 0.5}]
            return type("P", (), {"stdout": "\n".join(map(json.dumps, lines)).encode(), "stderr": b"", "returncode": 0})
        real = model.subprocess.run, model.shutil.which
        self.addCleanup(lambda: (setattr(model.subprocess, "run", real[0]), setattr(model.shutil, "which", real[1])))
        model.subprocess.run, model.shutil.which = run, lambda name: name
        self.tools = []
        self.assertEqual(model.claude_cli("s", [{"type": "text", "text": "x"}], "m"), {"text": "{}", "cost_usd": 0.5})
        self.tools = ["mcp__mail__search"]
        with self.assertRaises(model.BackendError):
            model.claude_cli("s", [{"type": "text", "text": "x"}], "m")

    def test_schema_covers_the_contract(self):
        from contracts.validate import SPEC
        fields = {f["name"]: f for f in SPEC["invoices"]["fields"]}
        by_code = {"doc_id", "email_id", "received_at", "sender", "subject", "file_name", "read_source", "reader_notes"}
        props = read.SCHEMA["properties"]["documents"]["items"]["properties"]
        self.assertEqual(set(props) - {"notes"}, set(fields) - by_code - {"conflicting_fields"})
        for name in ("doc_type", "freight"):
            self.assertEqual(props[name]["enum"], fields[name]["values"])


if __name__ == "__main__":
    unittest.main()
