"""Sentences for people: reason_text, detail and notes (SPEC section 6). All wording is in labels_reasons.json."""
import json
from pathlib import Path

LABELS = json.loads((Path(__file__).resolve().parent / "labels_reasons.json").read_text(encoding="utf-8"))
AMOUNT_KEYS = ("ordered_value", "invoiced_value", "received_value", "received_not_invoiced", "invoice_net",
               "missing_value", "expected_value", "gap", "room")


def format_amount(text, language):
    """'10000.00' -> '10.000,00' in Spanish, '10,000.00' in English."""
    sign, digits = ("-", text[1:]) if text.startswith("-") else ("", text)
    whole, _, cents = digits.partition(".")
    grouped = f"{int(whole):,}"
    if language == "es":
        return f"{sign}{grouped.replace(',', '.')},{cents}"
    return f"{sign}{grouped}.{cents}"


def format_quantity(text, language):
    """Decimal comma in Spanish, decimal point in English."""
    return text.replace(".", ",") if language == "es" else text


def format_date(text, language):
    """Spanish day/month/year; English keeps the unambiguous YYYY-MM-DD."""
    return "/".join(reversed(text.split("-"))) if language == "es" else text


def note(key, language, **values):
    return LABELS[language]["notes"][key].format(**values)


def detail(key, language, **values):
    if "doc_type" in values:
        values["doc_type"] = LABELS[language]["doc_type"][values["doc_type"]]
    return LABELS[language]["detail"][key].format(**values)


def field_names(names, language):
    """Contract field names in words; a name without a label is shown as it is."""
    labels = LABELS[language]["fields"]
    return ", ".join(labels.get(name, name) for name in names)


def po_with_items(po_number, item_numbers, language):
    return LABELS[language]["phrases"]["po_items"].format(po=po_number, items=", ".join(item_numbers))


def _open_pos(pos, language):
    if not pos:
        return ""
    listed = ", ".join(f"{p['po_number']} ({format_amount(p['room'], language)})" for p in pos)
    return LABELS[language]["phrases"]["open_pos"].format(list=listed)


def _sap_documents(documents, language):
    """The first SAP document in words, and how many more there are."""
    if not documents:
        return ""
    phrases, first = LABELS[language]["phrases"], documents[0]
    status = LABELS[language]["status"][first["status"]]
    date = first["payment_date"] if first["status"] == "paid" else first["posting_date"]
    if date:
        status = phrases["on_date"].format(status=status, date=format_date(date, language))
    key = "sap_document" if first["doc_number"] else "sap_document_no_number"
    text = phrases[key].format(doc_number=first["doc_number"], status=status)
    return phrases["and_more"].format(first=text, n=len(documents) - 1) if len(documents) > 1 else text


def look_alikes(entries, language):
    """The first possible duplicate in words, and how many more there are."""
    phrases, first = LABELS[language]["phrases"], entries[0]
    key = "alike_in_run" if first["doc_id"] else "alike_in_sap" if first["doc_number"] else "alike_no_number"
    text = phrases[key].format(reference=first["reference"], doc_id=first["doc_id"],
                               doc_number=first["doc_number"])
    return phrases["and_more"].format(first=text, n=len(entries) - 1) if len(entries) > 1 else text


def reason_text(code, evidence, language, po="", invoice_number=None, variant=None, taken=None):
    """One sentence for a reason_code, filled from its evidence, the PO judged and the invoice number.

    variant: another wording for the same reason_code, from the "variants" labels.
    taken: the part of invoiced_value that earlier invoices of this run take; SAP does not hold it yet.
    """
    labels = LABELS[language]
    unknown = labels["phrases"]["unknown"]
    values = {k: unknown if v is None else v for k, v in evidence.items()}
    for key in AMOUNT_KEYS:
        if evidence.get(key) is not None:
            values[key] = format_amount(evidence[key], language)
    if taken is not None:
        values["invoiced_value"] = labels["phrases"]["includes_taken"].format(
            amount=values["invoiced_value"], taken=format_amount(taken, language))
    for key in ("needs", "doc_type"):
        if evidence.get(key) is not None:
            values[key] = labels[key][evidence[key]]
    values["explanation"] = ""
    if evidence.get("unpaired_charges"):
        values["explanation"] = "; " + labels["gap_explained_by"][evidence["gap_explained_by"]]
    values["open_pos"] = _open_pos(evidence.get("candidates") or evidence.get("vendor_open_pos"), language)
    values["sap_documents"] = _sap_documents(evidence.get("sap_documents"), language)
    values.update(po=po, invoice_number=invoice_number)
    template = labels["variants"][variant] if variant else labels["reasons"][code]
    text = template.format(**values)
    if code == "po_used_up" and evidence.get("possible_duplicates"):  # enlarging the order would pay it twice
        alike = look_alikes(evidence["possible_duplicates"], language)
        text += " " + labels["phrases"]["maybe_duplicate"].format(alike=alike)
    return text
