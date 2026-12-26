"""E-invoice data (UBL 2.x and UN/CEFACT CII, also inside ZUGFeRD / Factur-X PDFs) read by code, not by the model.

Adapted from the earlier lab's stations/einvoice.py. Added here: unit, PO number and PO item per line, header-level
charges and allowances as lines of their own, the price base quantity, placeholder order references ("NA") dropped.
"""
import re
from decimal import Decimal, InvalidOperation

from lxml import etree

UBL_INV = "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
UBL_CN = "urn:oasis:names:specification:ubl:schema:xsd:CreditNote-2"
RSM = "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"
NS = {
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
    "rsm": RSM,
    "ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
    "udt": "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100",
}
CREDIT_CODES = {"381", "396", "261", "262", "532"}
NOT_INVOICE_CODES = {"325"}          # pro forma
NO_REFERENCE = {"", "NA", "N/A", "NONE", "-", "0", "NULL"}


def _parser(recover=False):
    return etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False, recover=recover,
                           load_dtd=False, dtd_validation=False)


def parse_xml(data):
    """Return (root, warning). The warning is set when the bytes needed repair to be parsed."""
    try:
        return etree.fromstring(data, _parser()), None
    except etree.XMLSyntaxError as e:
        first = str(e)[:120]
    try:
        text = re.sub(r"^\s*<\?xml[^>]*\?>", "", data.decode("cp1252"), count=1)
        return etree.fromstring(text.encode("utf-8"), _parser()), "XML encoding did not match its declaration; read as cp1252"
    except Exception:
        pass
    try:
        root = etree.fromstring(data, _parser(recover=True))
        if root is not None:
            return root, "XML was malformed (%s); parsed in recovery mode" % first
    except Exception:
        pass
    return None, "XML could not be parsed: %s" % first


def xml_text(data):
    root, _ = parse_xml(data)
    if root is None:
        return data.decode("utf-8", "replace")
    return etree.tostring(root, encoding="unicode", pretty_print=True)


def _t(node, path):
    if node is None:
        return None
    for x in node.xpath(path, namespaces=NS):
        s = (x if isinstance(x, str) else (x.text or "")).strip()
        if s:
            return s
    return None


def _all(node, path):
    return node.xpath(path, namespaces=NS) if node is not None else []


def _num(s):
    """The number as written in the data, as plain decimal text; None when it is not a number."""
    if s is None:
        return None
    try:
        d = Decimal(s.strip())
    except InvalidOperation:
        return None
    return format(d, "f") if d.is_finite() else None


def _neg(s):
    return None if s is None else format(-Decimal(s), "f")


def _date(s):
    s = (s or "").strip()
    if re.fullmatch(r"\d{8}", s):
        return "%s-%s-%s" % (s[:4], s[4:6], s[6:])
    return s[:10] if re.match(r"\d{4}-\d{2}-\d{2}", s) else None


def _ref(s):
    return None if s is None or s.strip().upper() in NO_REFERENCE else s.strip()


def _item(s):
    s = _ref(s)
    return (s.lstrip("0") or None) if s and s.isdigit() else None


def _uniq(values):
    return list(dict.fromkeys(v for v in values if v))


def _line(text, quantity=None, unit=None, unit_price=None, amount=None, po_number=None, po_item=None):
    return {"text": text, "quantity": quantity, "unit": unit, "unit_price": unit_price, "amount": amount,
            "po_number": po_number, "po_item": po_item}


def _ubl(root):
    credit = etree.QName(root).localname == "CreditNote"
    sup = root.find("cac:AccountingSupplierParty/cac:Party", NS)
    buy = root.find("cac:AccountingCustomerParty/cac:Party", NS)

    def vat(p):
        return (_t(p, "cac:PartyTaxScheme[cac:TaxScheme/cbc:ID='VAT']/cbc:CompanyID")
                or _t(p, "cac:PartyTaxScheme/cbc:CompanyID"))

    def name(p):
        return _t(p, "cac:PartyLegalEntity/cbc:RegistrationName") or _t(p, "cac:PartyName/cbc:Name")

    lines, notes = [], []
    for ln in _all(root, "cac:CreditNoteLine" if credit else "cac:InvoiceLine"):
        qty = "cbc:CreditedQuantity" if credit else "cbc:InvoicedQuantity"
        base = _num(_t(ln, "cac:Price/cbc:BaseQuantity"))
        if base and Decimal(base) != 1:
            notes.append("line %d: the price is per %s units" % (len(lines) + 1, base))
        lines.append(_line(_t(ln, "cac:Item/cbc:Name") or _t(ln, "cac:Item/cbc:Description"),
                           _num(_t(ln, qty)), _t(ln, qty + "/@unitCode"), _num(_t(ln, "cac:Price/cbc:PriceAmount")),
                           _num(_t(ln, "cbc:LineExtensionAmount")),
                           _ref(_t(ln, "cac:OrderLineReference/cac:OrderReference/cbc:ID")),
                           _item(_t(ln, "cac:OrderLineReference/cbc:LineID"))))
    for ac in _all(root, "cac:AllowanceCharge"):
        charge = (_t(ac, "cbc:ChargeIndicator") or "").lower() == "true"
        amount = _num(_t(ac, "cbc:Amount"))
        lines.append(_line(_t(ac, "cbc:AllowanceChargeReason") or ("Charge" if charge else "Allowance"),
                           amount=amount if charge else _neg(amount)))
    code = _t(root, "cbc:InvoiceTypeCode") or _t(root, "cbc:CreditNoteTypeCode")
    total = "cac:LegalMonetaryTotal/cbc:"
    return {
        "vendor_name": name(sup), "vendor_vat": vat(sup),
        "vendor_iban": _t(root, "cac:PaymentMeans/cac:PayeeFinancialAccount/cbc:ID"),
        "buyer_name": name(buy), "buyer_vat": vat(buy),
        "invoice_number": _t(root, "cbc:ID"), "invoice_date": _date(_t(root, "cbc:IssueDate")),
        "currency": _t(root, "cbc:DocumentCurrencyCode"),
        "net_amount": _num(_t(root, total + "TaxExclusiveAmount")),
        "tax_amount": _num(_t(root, "cac:TaxTotal[cac:TaxSubtotal]/cbc:TaxAmount") or _t(root, "cac:TaxTotal/cbc:TaxAmount")),
        "gross_amount": _num(_t(root, total + "TaxInclusiveAmount")),
        "po_numbers": _uniq([_ref(_t(root, "cac:OrderReference/cbc:ID"))] + [x["po_number"] for x in lines]),
        "lines": lines,
    }, code, credit, notes


def _cii(root):
    doc = root.find("rsm:ExchangedDocument", NS)
    tx = root.find("rsm:SupplyChainTradeTransaction", NS)
    agr = tx.find("ram:ApplicableHeaderTradeAgreement", NS) if tx is not None else None
    stl = tx.find("ram:ApplicableHeaderTradeSettlement", NS) if tx is not None else None
    sel = agr.find("ram:SellerTradeParty", NS) if agr is not None else None
    buy = agr.find("ram:BuyerTradeParty", NS) if agr is not None else None
    vat = "ram:SpecifiedTaxRegistration/ram:ID[@schemeID='VA']"
    lines, notes = [], []
    for ln in _all(tx, "ram:IncludedSupplyChainTradeLineItem"):
        la = "ram:SpecifiedLineTradeAgreement/"
        qty = "ram:SpecifiedLineTradeDelivery/ram:BilledQuantity"
        base = _num(_t(ln, la + "ram:NetPriceProductTradePrice/ram:BasisQuantity"))
        if base and Decimal(base) != 1:
            notes.append("line %d: the price is per %s units" % (len(lines) + 1, base))
        lines.append(_line(_t(ln, "ram:SpecifiedTradeProduct/ram:Name"),
                           _num(_t(ln, qty)), _t(ln, qty + "/@unitCode"),
                           _num(_t(ln, la + "ram:NetPriceProductTradePrice/ram:ChargeAmount")),
                           _num(_t(ln, "ram:SpecifiedLineTradeSettlement/ram:SpecifiedTradeSettlementLineMonetarySummation/ram:LineTotalAmount")),
                           _ref(_t(ln, la + "ram:BuyerOrderReferencedDocument/ram:IssuerAssignedID")),
                           _item(_t(ln, la + "ram:BuyerOrderReferencedDocument/ram:LineID"))))
    for ac in _all(stl, "ram:SpecifiedTradeAllowanceCharge"):
        charge = (_t(ac, "ram:ChargeIndicator/udt:Indicator") or "").lower() == "true"
        amount = _num(_t(ac, "ram:ActualAmount"))
        lines.append(_line(_t(ac, "ram:Reason") or ("Charge" if charge else "Allowance"),
                           amount=amount if charge else _neg(amount)))
    for sc in _all(stl, "ram:SpecifiedLogisticsServiceCharge"):
        lines.append(_line(_t(sc, "ram:Description") or "Logistics service charge", amount=_num(_t(sc, "ram:AppliedAmount"))))
    summ = "ram:SpecifiedTradeSettlementHeaderMonetarySummation/ram:"
    account = "ram:SpecifiedTradeSettlementPaymentMeans/ram:PayeePartyCreditorFinancialAccount/ram:"
    return {
        "vendor_name": _t(sel, "ram:Name"), "vendor_vat": _t(sel, vat),
        "vendor_iban": _t(stl, account + "IBANID") or _t(stl, account + "ProprietaryID"),
        "buyer_name": _t(buy, "ram:Name"), "buyer_vat": _t(buy, vat),
        "invoice_number": _t(doc, "ram:ID"), "invoice_date": _date(_t(doc, "ram:IssueDateTime/udt:DateTimeString")),
        "currency": _t(stl, "ram:InvoiceCurrencyCode"),
        "net_amount": _num(_t(stl, summ + "TaxBasisTotalAmount")), "tax_amount": _num(_t(stl, summ + "TaxTotalAmount")),
        "gross_amount": _num(_t(stl, summ + "GrandTotalAmount")),
        "po_numbers": _uniq([_ref(_t(agr, "ram:BuyerOrderReferencedDocument/ram:IssuerAssignedID"))]
                            + [x["po_number"] for x in lines]),
        "lines": lines,
    }, _t(doc, "ram:TypeCode"), False, notes


def read_einvoice(data):
    """Return {doc_type, type_code, fields, notes} or None when the XML is not UBL / CII (or cannot be parsed)."""
    root, warning = parse_xml(data)
    if root is None or not isinstance(root.tag, str):
        return None
    tag = etree.QName(root)
    if (tag.namespace, tag.localname) in ((UBL_INV, "Invoice"), (UBL_CN, "CreditNote")):
        fields, code, credit, notes = _ubl(root)
    elif (tag.namespace, tag.localname) == (RSM, "CrossIndustryInvoice"):
        fields, code, credit, notes = _cii(root)
    else:
        return None
    if fields["currency"]:
        fields["currency"] = fields["currency"].upper()
    doc_type = "credit_note" if credit or code in CREDIT_CODES else "other" if code in NOT_INVOICE_CODES else "invoice"
    return {"doc_type": doc_type, "type_code": code, "fields": fields, "notes": ([warning] if warning else []) + notes}
