"""Write the results table as the Excel workbook the accounts-payable team works from.

    from core.workbook import write_workbook
    summary = write_workbook(results, "out.xlsx", {"language": "es", "as_of": "2026-12-24"}, previous_results)

Two steps: build_model() turns the results into sheets, columns and typed cells (shared with preview_html.py, so
both show the same thing), then the rest of this file draws that model with openpyxl. Every text comes from
labels_workbook.json. The sheet decides nothing: it only shows what the results table says.
"""
import datetime as dt
import io
import json
import math
import os
import re
import zipfile
from collections import Counter
from copy import copy
from decimal import Decimal, InvalidOperation
from pathlib import Path

from openpyxl import Workbook
from openpyxl.cell.cell import Cell
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.hyperlink import Hyperlink

LABELS = json.loads((Path(__file__).resolve().parent / "labels_workbook.json").read_text(encoding="utf-8"))

SHEET_ORDER = ["A", "D", "C", "F", "E", "B", "3", "2", "1", "0"]
WHO_ORDER = ["ap", "receiving", "requester_or_buyer", "supplier_or_requester", "purchasing"]
SHEET_WHO = {"A": "ap", "D": "receiving", "C": "receiving", "F": "requester_or_buyer",
             "E": "supplier_or_requester", "B": "purchasing", "3": "ap", "2": "ap", "1": "ap", "0": "ap"}

# (dark: header, light: tint of the reason / who acts / name cells)
COLOURS = {"ap": ("2F4B6E", "EAF0F7"), "receiving": ("2E6650", "E8F3EE"), "requester_or_buyer": ("8A5A14", "FAF1E1"),
           "supplier_or_requester": ("6B4376", "F4ECF6"), "purchasing": ("8C3B3B", "F9ECEB")}

# key -> kind. Kinds: text, long (wrapped), date, int, money, qty.
COMMON = [("received_date", "date"), ("days_waiting", "int"), ("vendor_name", "text"), ("invoice_number", "text"),
          ("bank_account_check", "text"),
          ("reason_text", "long"), ("who_acts", "text"), ("who_name", "text"), ("net_amount", "money"),
          ("gross_amount", "money"), ("currency", "text"), ("po_numbers", "text"), ("invoice_date", "date"),
          ("vendor_id", "text"), ("freight", "text"), ("is_credit_note", "text")]
FROZEN = 4             # columns that stay in sight when scrolling sideways: up to the invoice number
FIRST_LOOK = {"reason_text", "who_acts", "who_name"}
SOURCE = [("sender", "text"), ("subject", "text"), ("file_name", "text"), ("doc_id", "text"),
          ("unsure_fields", "text"), ("vendor_found_by", "text")]

_RECEIPT = [("missing_value", "money"), ("missing_quantity", "qty"), ("needs", "text"), ("delivery_date", "date"),
            ("plant", "text"), ("requisitioner", "text"), ("ordered_value", "money"), ("received_value", "money"),
            ("invoiced_value", "money"), ("received_not_invoiced", "money"), ("invoice_net", "money"),
            ("parked_on_po", "long"), ("match_basis", "text"),
          ("paired_by", "text")]
OWN = {
    "A": [("po_number", "text"), ("items", "long"), ("invoice_net", "money"), ("received_not_invoiced", "money"),
          ("room_after", "money"), ("parked_on_po", "long"), ("match_basis", "text"),
          ("paired_by", "text")],
    "D": _RECEIPT,
    "C": _RECEIPT,
    "F": [("over_by", "money"), ("over_by_quantity", "qty"), ("ordered_value", "money"), ("invoiced_value", "money"), ("room", "money"),
          ("invoice_net", "money"), ("posted_against_po", "long"), ("requisitioner", "text"),
          ("purchasing_group", "text"), ("parked_on_po", "long"), ("match_basis", "text"),
          ("paired_by", "text")],
    "E": [("candidates", "long"), ("po_found", "text"), ("positions", "long"), ("po_vendor_name", "text"), ("po_company_code", "text")],
    "B": [("gap", "money"), ("gap_explained_by", "text"), ("expected_value", "money"), ("invoice_net", "money"),
          ("unpaired_charges", "long"), ("item_detail", "long"), ("purchasing_group", "text"),
          ("requisitioner", "text"), ("parked_on_po", "long"), ("match_basis", "text"),
          ("paired_by", "text")],
    "3": [("vendor_open_pos", "long"), ("is_carrier", "text")],
    "2": [("sap_documents", "long"), ("first_doc_id", "long"), ("first_sheet", "text"),
          ("vendor_matched_by_reference", "text")],
    "1": [("doc_type", "text"), ("mentions_invoice", "text")],
    "0": [("detail", "long"), ("to_check", "long"), ("bank_account_printed", "text"), ("bank_accounts_on_record", "text"),
          ("po_currency", "text")],
}
KINDS = {k: kind for columns in OWN.values() for k, kind in columns}
# Sheet 0, most relevant for the money first; the sheet is sorted this way.
REASONS_0 = ["bank_account_differs", "possible_duplicate", "parked_on_order", "files_disagree", "unsure_reading", "vendor_unknown",
             "lines_not_matched", "missing_fields", "currency_differs", "credit_note", "unsure_type", "unreadable"]
# Facts only some reasons of sheet 0 have: together in the column "to_check", not one mostly empty column each.
TO_CHECK = ["possible_duplicates", "parked_on_po", "po_vendor_name", "unpaired_lines", "items_available"]
# Evidence shown elsewhere in the row: days_waiting and po_printed repeat a common column, the rest go to "alerts".
SHOWN_ELSEWHERE = {"days_waiting", "po_printed", "po_numbers_not_found", "earlier_returned", "notes", "taken_by_earlier", "printed_vendor",
                   "bank_account_check"}

WIDTH = {"received_date": 12, "days_waiting": 10, "vendor_name": 26, "vendor_id": 13, "invoice_number": 17,
         "invoice_date": 12, "currency": 10, "po_numbers": 13, "freight": 14, "is_credit_note": 10,
         "reason_text": 54, "who_acts": 17, "who_name": 17, "sender": 28, "subject": 34, "file_name": 28,
         "doc_id": 20, "unsure_fields": 22, "vendor_found_by": 18, "bank_account_check": 15, "positions": 24, "alerts": 40, "detail": 40, "po_currency": 11, "doc_type": 19,
         "sap_documents": 46, "first_doc_id": 38, "vendor_matched_by_reference": 17, "vendor_open_pos": 40,
         "candidates": 40, "po_vendor_name": 26, "match_basis": 17, "paired_by": 16, "reason_short": 18, "to_check": 56, "first_sheet": 22, "bank_account_printed": 28, "bank_accounts_on_record": 28, "posted_against_po": 58, "parked_on_po": 46,
         "unpaired_charges": 36, "item_detail": 46, "items": 46, "needs": 18, "gap_explained_by": 17,
         "requisitioner": 17, "purchasing_group": 12, "plant": 10, "po_company_code": 12, "is_carrier": 13}
KIND_WIDTH = {"date": 12, "int": 10, "money": 14, "qty": 13, "text": 15, "long": 40}
ALERTS_WIDTH_0 = 74    # on sheet 0 this column also holds the facts of sheet A; wider keeps the rows low
MAX_ENTRIES = 8        # entries shown in one list cell
MAX_POSTED = 4         # newest invoices already on a used-up PO: more would leave three rows per screen on sheet F
MAX_CHANGES = {"moved_to_a": 12, "moved": 8, "new": 8, "gone": 8}   # keeps the summary on one page
_CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


# ---------------------------------------------------------------- small readers

def run_date(config):
    as_of = (config or {}).get("as_of")
    if as_of is None:
        return dt.date.today()
    if isinstance(as_of, dt.datetime):
        return as_of.date()
    return as_of if isinstance(as_of, dt.date) else dt.date.fromisoformat(str(as_of)[:10])


def to_decimal(value):
    """Decimal, or None when there is no number in it."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def to_date(value):
    """The calendar day as written in the value (no time-zone conversion), or None."""
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _clean(text):
    return _CONTROL.sub("", str(text)).replace("\r\n", "\n").replace("\r", "\n").strip()


class Words:
    """The labels of one language plus the formatting that depends on it."""

    def __init__(self, language):
        if language not in LABELS:
            raise ValueError(f"language {language!r} is not in labels_workbook.json; known: {sorted(LABELS)}")
        self.language = language
        self.labels = LABELS[language]

    def __getitem__(self, key):
        return self.labels[key]

    def t(self, key, *args):
        return self.labels["text"][key].format(*args)

    def code(self, family, value):
        """Label of a coded value; the value itself when the labels file does not know it."""
        return None if value is None else self.labels["values"][family].get(value, str(value))

    def yes_no(self, value):
        return None if value is None else self.labels["yes" if value else "no"]

    def _marks(self, text):
        return text.replace(",", "\0").replace(".", self["decimal_mark"]).replace("\0", self["thousands_mark"])

    def money(self, value):
        number = to_decimal(value)
        return (None if value is None else _clean(value)) if number is None else self._marks(f"{number:,.2f}")

    def price(self, value):
        """At least two decimals, more when the price has more."""
        number = to_decimal(value)
        if number is None:
            return self.money(value)
        text = f"{number.normalize():,f}"
        return self.money(value) if len(text.partition(".")[2]) < 2 else self._marks(text)

    def quantity(self, value):
        number = to_decimal(value)
        return self.money(value) if number is None else self._marks(f"{number.normalize():,f}")

    def date(self, value):
        day = value if isinstance(value, dt.date) else to_date(value)
        return (None if value is None else _clean(value)) if day is None else day.strftime(self["date_format_text"])


# ---------------------------------------------------------------- lists as readable text

def _join(*parts):
    return " · ".join(_clean(p) for p in parts if p not in (None, "", []))


def _with(words, key, value):
    return None if value in (None, "", []) else words.t(key, value)


def _po_with_room(w, x):
    return _join(x.get("po_number"), _with(w, "room", w.money(x.get("room"))), x.get("requisitioner"))


def _sap_document(w, x):
    gross = w.money(x.get("gross_amount"))
    paid, posted = (_with(w, k, w.date(x.get(f))) for k, f in (("paid_on", "payment_date"), ("posted_on", "posting_date")))
    status = w.code("status", x.get("status"))
    if x.get("status") == "paid" and paid:                 # the date already says it: "pagado el 30/11/2026"
        status, paid = _sentence(paid), None
    elif x.get("status") == "posted" and posted:
        status, posted = _sentence(posted), None
    return _join(x.get("doc_number"), status, f"{gross} {x.get('currency') or ''}" if gross else None, paid, posted)


def _look_alike(w, x):
    """A SAP invoice, or an invoice of this same run (doc_id given), that may be the same one."""
    here = _with(w, "same_run", x.get("sheet")) if x.get("doc_id") else None
    return _join(_with(w, "invoice", x.get("reference")), _sap_document(w, x), here, x.get("doc_id"))


def _unpaired_line(w, x):
    return _join(x.get("text"), _with(w, "quantity", w.quantity(x.get("quantity"))), _with(w, "price", w.price(x.get("unit_price"))),
                 w.money(x.get("amount")))


def _available(w, x):
    return _join(x.get("po_number"), _with(w, "item", x.get("po_item")), x.get("item_text"),
                 _with(w, "price", w.price(x.get("net_price"))), _with(w, "available", w.money(x.get("available"))))


def _posted(w, x):
    return _join(w.date(x.get("posting_date")), w.money(x.get("value")), _with(w, "invoice", x.get("reference")),
                 _with(w, "sap_doc", x.get("doc_number")))


def _covered_item(w, x):
    receipts = x.get("gr_documents")
    receipts = [str(d) for d in (receipts if isinstance(receipts, list) else [receipts]) if d]     # "+500…" or "-500…"
    entered = ", ".join(d.lstrip("+") for d in receipts if not d.startswith("-"))
    cancelled = ", ".join(d[1:] for d in receipts if d.startswith("-"))
    return _join(x.get("po_number"), _with(w, "item", x.get("po_item")), _with(w, "quantity", w.quantity(x.get("quantity"))),
                 w.money(x.get("value")), _with(w, "receipt", entered), _with(w, "reversal", cancelled))


def _item_price(w, x):
    return _join(_with(w, "item", x.get("po_item")), _with(w, "po_price", w.price(x.get("po_price"))),
                 _with(w, "invoice_price", w.price(x.get("invoice_price"))),
                 _with(w, "quantity", w.quantity(x.get("quantity"))))


def _charge(w, x):
    return _join(w.money(x.get("amount")), w.code("kind", x.get("kind")), x.get("text"))


def _position(w, x):
    return _join(x.get("po_number"), _with(w, "item", x.get("po_item")))


def _parked_amount(x):
    return next((x[k] for k in ("amount", "net_amount", "gross_amount") if x.get(k) is not None), None)


def _parked(w, x):
    return _join(w.money(_parked_amount(x)), _with(w, "invoice", x.get("reference")), _with(w, "sap_doc", x.get("doc_number")),
                 x.get("po_number"))


ENTRY = {"candidates": _po_with_room, "vendor_open_pos": _po_with_room, "sap_documents": _sap_document,
         "posted_against_po": _posted, "items": _covered_item, "item_detail": _item_price, "unpaired_charges": _charge,
         "parked_on_po": _parked, "positions": _position, "possible_duplicates": _look_alike,
         "unpaired_lines": _unpaired_line, "items_available": _available}


def _plain(w, value):
    """Last resort for a value this file does not know: text a person can read, never JSON."""
    if value is None:
        return None
    if isinstance(value, bool):
        return w.yes_no(value)
    if isinstance(value, dict):
        return _join(*[f"{k}: {_plain(w, v)}" for k, v in value.items() if v not in (None, "", [], {})])
    if isinstance(value, list):
        return ", ".join(p for p in (_plain(w, v) for v in value) if p)
    return _clean(value)


def _lines(w, entries, render, limit=MAX_ENTRIES):
    texts = [render(w, e) if isinstance(e, dict) else _plain(w, e) for e in entries]
    texts = [t for t in texts if t]
    if len(texts) > limit:
        texts = texts[:limit] + [w.t("more", len(texts) - limit)]
    return "\n".join(texts) or None


def _parked_text(w, value):
    """parked_on_po: a list of rows, or an object with count, total and possibly the rows."""
    if isinstance(value, dict):
        rows = next((v for v in value.values() if isinstance(v, list)), [])
        count, total = value.get("count", len(rows)), value.get("total")
    else:
        rows, total = value, None
        count = len(rows)
    if not count:
        return None
    if total is None:
        amounts = [to_decimal(_parked_amount(r)) for r in rows if isinstance(r, dict)]
        total = sum(amounts) if amounts and None not in amounts else None
    head = w.t("parked_total", count, w.money(total)) if total is not None and count != 1 else None
    return "\n".join(t for t in (head, _lines(w, rows, _parked)) if t) or w.t("parked_total", count, w.money(total) or "?")


def _to_check(w, evidence, context):
    """The facts of TO_CHECK in one cell, each under its own name."""
    out = []
    for key in TO_CHECK:
        text = _evidence_cell(w, key, "text", evidence, context)
        if text:
            out.append(f"{w['columns'][key]}:" + ("\n" if "\n" in text or key in ENTRY else " ") + text)
    return "\n".join(out) or None


def _evidence_cell(w, key, kind, evidence, context):
    if key == "to_check":
        return _to_check(w, evidence, context)
    value = evidence.get(key)
    if value in (None, "", []):
        return None
    if key == "parked_on_po" and isinstance(value, (list, dict)):
        return _parked_text(w, value)
    if key == "posted_against_po" and isinstance(value, list):
        value = sorted(value, key=lambda x: str(x.get("posting_date") or "") if isinstance(x, dict) else "", reverse=True)
    if key == "possible_duplicates" and isinstance(value, list):
        value = [{**x, "sheet": context["by_id"].get(x.get("doc_id"), {}).get("sheet") or "?"} for x in value]
    if key == "first_sheet":
        return w["sheets"].get(value, value)
    if key in ENTRY and isinstance(value, list):
        return _lines(w, value, ENTRY[key], MAX_POSTED if key == "posted_against_po" else MAX_ENTRIES)
    if key == "first_doc_id":
        first = context["by_id"].get(value)
        if first is None:
            return _clean(value)
        return "\n".join([w.t("first_copy", _file_name(w, first) or value, w.date(first["received_at"]) or "?"), _clean(value)])
    if kind in ("money", "qty"):
        number = to_decimal(value)
        return number if number is not None else _plain(w, value)
    if kind == "date":
        return to_date(value) or _clean(value)
    if key in ("match_basis", "paired_by", "needs", "gap_explained_by", "doc_type") and isinstance(value, str):
        return w.code(key, value)
    if isinstance(value, list):
        return "\n".join(t for t in (_plain(w, v) for v in value) if t) or None
    return _sentence(_plain(w, value)) if key == "detail" else _plain(w, value)


def _alerts(w, row, known, context):
    """What is unusual about this document, one fact per line; most rows have none."""
    e, out = row["evidence"], []
    before = context["before"]
    if before is not None:
        old = before.get(row["doc_id"])
        if old is None:
            out.append(w.t("new_doc"))
        elif old["sheet"] != row["sheet"]:
            out.append(w.t("came_from", w["sheets"].get(old["sheet"], old["sheet"])))
    if e.get("po_numbers_not_found") and row["reason_code"] != "po_not_found":     # there the reason says it already
        out.append(w.t("not_found", _plain(w, e["po_numbers_not_found"])))
    for x in e.get("earlier_returned") or []:
        out.append(w.t("returned_before", _sap_document(w, x) if isinstance(x, dict) else _plain(w, x)))
    notes = e.get("notes") or []
    out.extend(_plain(w, n) for n in (notes if isinstance(notes, list) else [notes]))
    taken = e.get("taken_by_earlier") or []
    for x in taken[:MAX_ENTRIES]:
        first = context["by_id"].get(x.get("doc_id"), {})
        out.append(w.t("taken_by", _join(w.money(x.get("value")), _with(w, "invoice", first.get("invoice_number")), x.get("doc_id"))))
    if len(taken) > MAX_ENTRIES:
        out.append(w.t("more", len(taken) - MAX_ENTRIES))
    order, facts = {k: i for i, k in enumerate(KINDS)}, []
    # Facts without a column here: those of sheet A on a "bank account differs" row, and any key added later.
    for key in sorted(set(e) - known - SHOWN_ELSEWHERE, key=lambda k: (order.get(k, len(order)), k)):
        value = _evidence_cell(w, key, KINDS.get(key, "text"), e, context)
        text = w.quantity(value) if KINDS.get(key) == "qty" else w.date(value) if isinstance(value, dt.date) else \
            w.money(value) if isinstance(value, Decimal) else value
        if text:
            facts.append(f"{w['columns'].get(key, key)}: {text}")
    if row["sheet"] == "0":        # many facts: run them together, so that one document does not fill the screen
        facts = ["; ".join(facts)] if facts else []
    out.extend(facts)
    return "\n".join(_sentence(t) for t in out if t) or None


def _sentence(text):
    return text[:1].upper() + text[1:]


def _file_name(w, row):
    return w.t("body_file") if row["file_name"] == "__body__" else row["file_name"]


def _field_name(w, name):
    return w["values"]["fields"].get(re.split(r"[.\[]", name)[0], name)


# ---------------------------------------------------------------- the model

def _days(row, today):
    day = to_date(row["received_at"])
    return None if day is None else (today - day).days


def _sort_key(row, today):
    days, amount = _days(row, today), to_decimal(row["net_amount"])
    if amount is None:
        amount = to_decimal(row["gross_amount"])
    key = (days is None, -(days or 0), amount is None, -(amount or 0), row["doc_id"])
    if row["sheet"] in ("D", "C"):
        name = row["who_name"]
        key = (not name, (name or "").casefold(), name or "") + key
    if row["sheet"] == "0":
        code = row["reason_code"]
        key = (REASONS_0.index(code) if code in REASONS_0 else len(REASONS_0),) + key
    return key


def _row_cells(w, row, columns, today, context):
    known = {k for k, _ in OWN[row["sheet"]]} | (set(TO_CHECK) if row["sheet"] == "0" else set())
    common = {
        "received_date": to_date(row["received_at"]), "days_waiting": _days(row, today),
        "invoice_date": to_date(row["invoice_date"]), "net_amount": to_decimal(row["net_amount"]),
        "gross_amount": to_decimal(row["gross_amount"]), "po_numbers": "\n".join(row["po_numbers"]) or None,
        "reason_short": w.code("reason_short", row["reason_code"]),
        "bank_account_check": w.code("bank_account_check", row["evidence"].get("bank_account_check")),
        "vendor_found_by": w.code("vendor_found_by", row["vendor_found_by"]),
        "freight": w.code("freight", row["freight"]), "is_credit_note": w.yes_no(row["is_credit_note"]),
        "who_acts": w["who_acts"].get(row["who_acts"], row["who_acts"]), "file_name": _file_name(w, row),
        "unsure_fields": ", ".join(dict.fromkeys(_field_name(w, f) for f in row["unsure_fields"])) or None,
    }
    out = []
    for c in columns:
        key = c["key"]
        if c["group"] == "own":
            value = _alerts(w, row, known, context) if key == "alerts" else \
                _evidence_cell(w, key, c["kind"], row["evidence"], context)
        else:
            value = common[key] if key in common else row[key]
        out.append((_clean(value) or None) if isinstance(value, str) else value)
    return out


def _totals(rows):
    """Count, net per currency and freight of some rows. Different currencies are never added together."""
    net, missing = {}, 0
    for r in rows:
        amount = to_decimal(r["net_amount"])
        if amount is None:
            missing += 1
        else:
            net[r["currency"] or ""] = net.get(r["currency"] or "", Decimal(0)) + amount
    return {"count": len(rows), "net": dict(sorted(net.items())), "without_net": missing,
            "bank_account_differs": sum(1 for r in rows if r["evidence"].get("bank_account_check") == "differs"),
            "credit_notes": sum(1 for r in rows if r["is_credit_note"] and to_decimal(r["net_amount"]) is not None),
            "freight": {k: sum(1 for r in rows if r["freight"] == k) for k in ("carrier_invoice", "freight_lines")}}


def _changes(results, previous):
    if previous is None:
        return None
    now, before = {r["doc_id"]: r for r in results}, {r["doc_id"]: r for r in previous}
    rank = {s: i for i, s in enumerate(SHEET_ORDER)}
    moves = [{"doc_id": k, "from": before[k]["sheet"], "to": r["sheet"]}
             for k, r in now.items() if k in before and before[k]["sheet"] != r["sheet"]]
    moves.sort(key=lambda m: (rank[m["to"]], rank.get(m["from"], 99), m["doc_id"]))
    by_sheet = lambda rows: lambda k: (rank.get(rows[k]["sheet"], 99), k)
    return {"moved_to_a": [m for m in moves if m["to"] == "A"], "moved": [m for m in moves if m["to"] != "A"],
            "new": sorted(set(now) - set(before), key=by_sheet(now)),
            "gone": sorted(set(before) - set(now), key=by_sheet(before))}


def build_model(results, config=None, previous_results=None):
    """Everything the workbook shows, as plain data: {'words', 'run_date', 'sheets', 'summary', 'totals'}."""
    config = config or {}
    w, today = Words(config.get("language") or "es"), run_date(config)
    context = {"by_id": {r["doc_id"]: r for r in results},
               "before": None if previous_results is None else {r["doc_id"]: r for r in previous_results}}
    sheets, totals = [], {}
    for code in SHEET_ORDER:
        rows = sorted((r for r in results if r["sheet"] == code), key=lambda r: _sort_key(r, today))
        common = COMMON[:FROZEN] + [("reason_short", "text")] + COMMON[FROZEN:] if code == "0" else COMMON
        spec = [(k, kind, "common") for k, kind in common] + \
               [(k, kind, "own") for k, kind in OWN[code] + [("alerts", "long")]] + \
               [(k, kind, "source") for k, kind in SOURCE]
        columns = [{"key": k, "kind": kind, "header": w["columns"][k],
                    "width": ALERTS_WIDTH_0 if code == "0" and k == "alerts" else WIDTH.get(k, KIND_WIDTH[kind]),
                    "group": "first" if k in FIRST_LOOK else group} for k, kind, group in spec]
        sheets.append({"code": code, "title": w["sheets"][code], "who": SHEET_WHO[code], "columns": columns,
                       "rows": [_row_cells(w, r, columns, today, context) for r in rows],
                       "names": [(r["who_name"] or "").casefold() if code in ("D", "C") else r["reason_code"] if code == "0" else None
                                 for r in rows]})
        totals[code] = _totals(rows)
    changes = _changes(results, previous_results)
    return {"words": w, "run_date": today, "sheets": sheets, "totals": totals, "changes": changes,
            "summary": _summary_model(w, results, totals, changes, context)}


def _summary_model(w, results, totals, changes, context):
    s = w["summary"]
    overall = _totals(results)
    currencies = sorted(overall["net"], key=lambda c: (-sum(1 for r in results if (r["currency"] or "") == c), c))
    who_totals = {}
    for who in WHO_ORDER:
        rows = [r for r in results if r["who_acts"] == who]
        who_totals[who] = dict(_totals(rows), sheets=[c for c in SHEET_ORDER if any(r["sheet"] == c for r in rows)])

    def numbers(t):
        return [t["count"], t["freight"]["carrier_invoice"], t["freight"]["freight_lines"]] + \
               [t["net"].get(c) for c in currencies]

    number_heads = [(s["documents"], "int"), (s["carrier"], "int"), (s["with_freight"], "int")] + \
                   [(s["net"].format(c or w.t("no_currency")), "money") for c in currencies]
    total = [overall["count"], overall["freight"]["carrier_invoice"], overall["freight"]["freight_lines"]] + \
            [None] * len(currencies)
    by_sheet = {"title": s["by_sheet"],
                "columns": [(s["sheet"], "text"), (s["what_to_do"], "text"), (s["who"], "text")] + number_heads,
                "rows": [{"code": c, "who": SHEET_WHO[c], "cells": [w["sheets"][c], w["what_to_do"][c],
                          w["who_acts"][SHEET_WHO[c]]] + numbers(totals[c])} for c in SHEET_ORDER],
                "total": [s["total"], None, None] + total}
    by_who = {"title": s["by_who"],
              "columns": [(s["who"], "text"), (s["sheets"], "text"), (None, "text")] + number_heads,
              "rows": [{"code": None, "who": k, "cells": [w["who_acts"][k], ", ".join(t["sheets"]) or None, None] + numbers(t)}
                       for k, t in who_totals.items()],
              "total": [s["total"], None, None] + total}
    notes = [s["note_total"]]
    if overall["without_net"]:
        notes.append(s["note_missing_net"].format(overall["without_net"]))
    if overall["credit_notes"]:
        notes.append(s["note_credit"].format(overall["credit_notes"]))

    groups = []
    if changes is not None:
        for key in ("moved_to_a", "moved", "new", "gone"):
            entries = changes[key]
            source = context["before"] if key == "gone" else context["by_id"]
            rows = []
            for e in entries[:MAX_CHANGES[key]]:
                r = source[e["doc_id"] if isinstance(e, dict) else e]
                name = lambda c: w["sheets"].get(c, c)
                if key == "moved_to_a":
                    where = name(e["from"])
                elif key == "moved":
                    where = f"{name(e['from'])} → {name(e['to'])}"
                else:
                    where = name(r["sheet"])
                rows.append([r.get("vendor_name") or r.get("sender") or r["doc_id"], where,
                             r.get("invoice_number") or _file_name(w, {"file_name": r.get("file_name")}),
                             to_decimal(r.get("net_amount")), r.get("currency")])
            head = s[{"moved_to_a": "was_in", "moved": "from_to", "new": "where", "gone": "was_in"}[key]]
            groups.append({"key": key, "title": s[key], "count": len(entries), "rows": rows,
                           "columns": [w["columns"]["vendor_name"], head, w["columns"]["invoice_number"],
                                       w["columns"]["net_amount"], w["columns"]["currency"]],
                           "more": w.t("more", len(entries) - len(rows)) if len(entries) > len(rows) else None})
    message = s["no_previous"] if changes is None else None if any(changes.values()) else s["no_changes"]
    warned = {c: totals[c]["bank_account_differs"] for c in SHEET_ORDER}
    kept = sum(1 for r in results if r["reason_code"] == "bank_account_differs")
    warned["0"] = sum(1 for r in results if r["sheet"] == "0" and r["reason_code"] != "bank_account_differs"
                      and r["evidence"].get("bank_account_check") == "differs")
    bank = [{"code": c, "title": s["bank_other"].format(w["sheets"][c]) if c == "0" else w["sheets"][c], "text": str(n)}
            for c, n in warned.items() if n]
    if kept or bank:
        bank.insert(0, {"code": "0", "title": s["bank_kept"], "bold": True,
                        "text": s["bank_kept_where"].format(kept, w["sheets"]["0"]) if kept else "0"})
    found = Counter(r["reason_code"] for r in results if r["sheet"] == "0")
    reasons = {c: found[c] for c in REASONS_0 + sorted(set(found) - set(REASONS_0)) if found[c]}
    # A document that was ready carries the facts of sheet A; "missing_fields" can also come from station 1, without them.
    held = sum(1 for r in results if r["sheet"] == "0" and "room_after" in r["evidence"])
    blocks = []
    if reasons:
        blocks.append({"title": s["zero"], "line": s["held"].format(held), "warn": False,
                       "rows": [{"code": "0", "title": w.code("reason_short", c), "text": str(n)} for c, n in reasons.items()]})
    if bank:
        blocks.append({"title": s["bank"], "line": None, "warn": True, "rows": bank})
    return {"tables": [by_sheet, by_who], "blocks": blocks, "sheet_0_reasons": reasons, "held_back": held, "notes": notes, "change_groups": groups, "change_message": message,
            "who_totals": who_totals, "overall": overall, "kept_off_a": kept}


def summary_dict(model):
    """The numbers of the summary as plain JSON-ready data; amounts are decimal texts per currency ('' = none printed)."""
    def plain(t):
        return {k: ({c: f"{v:.2f}" for c, v in x.items()} if k == "net" else x) for k, x in t.items()}
    return {"run_date": model["run_date"].isoformat(), "language": model["words"].language,
            "documents": model["summary"]["overall"]["count"],
            "sheets": {c: dict(plain(t), title=model["words"]["sheets"][c], who_acts=SHEET_WHO[c])
                       for c, t in model["totals"].items()},
            "who_acts": {k: plain(t) for k, t in model["summary"]["who_totals"].items()},
            "sheet_0_reasons": model["summary"]["sheet_0_reasons"], "ready_but_held_back": model["summary"]["held_back"],
            "bank_account_kept_off_a": model["summary"]["kept_off_a"], "changes": model["changes"]}


# ---------------------------------------------------------------- drawing it

_THIN, _MEDIUM = Side(style="thin", color="D9DDE3"), Side(style="medium", color="8A94A3")
SOURCE_GREY, TEXT, MUTED = "6B7280", "1F2937", "8A94A3"
WARNING, WARNING_FILL = "A61B1B", "FBD5D5"      # a bank account that is not on the vendor's record


class _Styles:
    """One openpyxl style per distinct look, so that thousands of cells share a handful of styles."""

    def __init__(self, ws, date_format):
        self.ws, self.cache = ws, {}
        self.formats = {"money": "#,##0.00", "qty": "#,##0.###", "int": "0", "date": date_format}

    def put(self, cell, value, kind="text", bold=False, italic=False, colour=TEXT, fill=None, size=10, wrap=True,
            top=_THIN, bottom=_THIN, align=None, valign="top"):
        if kind == "qty" and isinstance(value, Decimal) and value == value.to_integral_value():
            kind = "int"                                   # "#,##0.###" would show a lonely "5,"
        look = (kind, bold, italic, colour, fill, size, wrap, id(top), id(bottom), align, valign)
        if look not in self.cache:
            model = Cell(self.ws, row=1, column=1)
            model.font = Font(name="Calibri", size=size, bold=bold, italic=italic, color=colour)
            if fill:
                model.fill = PatternFill("solid", start_color=fill)
            model.border = Border(top=top, bottom=bottom)
            side = align or ("right" if kind in ("money", "qty", "int") else "center" if kind == "date" else "left")
            model.alignment = Alignment(horizontal=side, vertical=valign, wrap_text=wrap,
                                        indent=1 if side == "right" else 0)
            model.number_format = self.formats.get(kind, "@" if kind in ("text", "long") else "General")
            self.cache[look] = model._style
        if value is not None:
            cell.value = value
            if isinstance(value, str):
                cell.data_type = "s"      # text from an email that starts with "=" must stay text, never a formula
        cell._style = copy(self.cache[look])


def _text_lines(text, width):
    return sum(max(1, math.ceil(len(part) / max(1, width * 1.12))) for part in str(text).split("\n"))


def _header_lines(text, width):
    lines, used = 1, 0
    for word in text.split():
        if used and used + 1 + len(word) > width - 3:      # the filter button takes some of the width
            lines, used = lines + 1, len(word)
        else:
            used += len(word) + (1 if used else 0)
    return lines


def _draw_sheet(ws, sheet, words, styles):
    dark, light = COLOURS[sheet["who"]]
    ws.sheet_properties.tabColor = dark
    ws.sheet_view.showGridLines = False
    columns, rows = sheet["columns"], sheet["rows"]
    widths = []
    for i, c in enumerate(columns):
        width = c["width"]
        if c["kind"] == "money":
            width = max([width] + [len(f"{r[i]:,.2f}") + 3 for r in rows if isinstance(r[i], Decimal)])
        widths.append(width)
        ws.column_dimensions[get_column_letter(i + 1)].width = width
        fill = {"first": TEXT, "source": SOURCE_GREY}.get(c["group"], dark)
        styles.put(ws.cell(1, i + 1), c["header"], bold=True, colour="FFFFFF", fill=fill, valign="center",
                   align="center" if c["kind"] in ("money", "qty", "int", "date") else "left")
    ws.row_dimensions[1].height = 6 + 14 * max(_header_lines(c["header"], wd) for c, wd in zip(columns, widths))
    ws.freeze_panes = f"{get_column_letter(FROZEN + 1)}2"          # the header, and who sent which invoice
    last = get_column_letter(len(columns))
    ws.auto_filter.ref = f"A1:{last}{len(rows) + 1}"
    no, differs = words["no"], words.code("bank_account_check", "differs")
    for n, row in enumerate(rows):
        new_person = n > 0 and sheet["names"][n] != sheet["names"][n - 1]
        height = 1
        for i, (value, c) in enumerate(zip(row, columns)):
            first, kind = c["group"] == "first", c["kind"]
            if isinstance(value, str):
                kind = "text"
                height = max(height, _text_lines(value, widths[i]))
            quiet = c["group"] == "source" or (value == no and c["key"] in ("freight", "is_credit_note"))
            alarm = c["key"] == "bank_account_check" and value == differs
            styles.put(ws.cell(n + 2, i + 1), value, kind, bold=alarm or c["key"] in ("who_acts", "who_name", "reason_short"),
                       colour=WARNING if alarm else SOURCE_GREY if quiet else TEXT,
                       fill=WARNING_FILL if alarm else light if first else None,
                       top=_MEDIUM if new_person else _THIN)
        ws.row_dimensions[n + 2].height = min(400, 4 + 13.5 * height)
    if not rows:
        styles.put(ws.cell(2, 1), words.t("empty_sheet"), italic=True, colour=MUTED, wrap=False)
    ws.page_setup.orientation, ws.page_setup.paperSize = "landscape", 9
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = "1:1"


def _draw_summary(ws, model, styles):
    w, s = model["words"], model["summary"]
    ws.sheet_view.showGridLines = False
    ws.sheet_properties.tabColor = TEXT
    columns = s["tables"][0]["columns"]
    for i, width in enumerate([32, 46, 26, 14, 14, 14] + [17] * (len(columns) - 6)):
        ws.column_dimensions[get_column_letter(i + 1)].width = width
    styles.put(ws.cell(1, 1), w["summary"]["title"], bold=True, size=16, wrap=False, top=None, bottom=None)
    for r, (label, value, kind) in enumerate([(w["summary"]["run_date"], model["run_date"], "date"),
                                              (w["summary"]["documents_read"], s["overall"]["count"], "int")], 2):
        styles.put(ws.cell(r, 1), label, colour=SOURCE_GREY, top=None, bottom=None)
        styles.put(ws.cell(r, 2), value, kind, bold=True, top=None, bottom=None, align="left")
    ws.row_dimensions[1].height = 26
    r = 5
    for table in s["tables"]:
        styles.put(ws.cell(r, 1), table["title"], bold=True, size=12, wrap=False, top=None, bottom=None)
        r += 1
        for i, (head, kind) in enumerate(table["columns"]):
            styles.put(ws.cell(r, i + 1), head, bold=True, colour="FFFFFF", fill=TEXT, valign="center",
                       align="left" if kind == "text" else "right")
        ws.row_dimensions[r].height = 44      # three lines: "Facturas que incluyen transporte"
        for row in table["rows"]:
            r += 1
            dark, light = COLOURS[row["who"]]
            for i, value in enumerate(row["cells"]):
                kind = table["columns"][i][1]
                cell = ws.cell(r, i + 1)
                styles.put(cell, value, kind, bold=i in (0, 3), colour=dark if i == 0 else MUTED if value == 0 else TEXT,
                           fill=light if i == 0 else None)
                if i == 0 and row["code"]:
                    cell.hyperlink = Hyperlink(ref=cell.coordinate, location=f"'{value}'!A1")
        r += 1
        for i, value in enumerate(table["total"]):
            styles.put(ws.cell(r, i + 1), value, table["columns"][i][1], bold=True, top=_MEDIUM)
        r += 2
    for note in s["notes"]:
        styles.put(ws.cell(r - 1, 1), note, italic=True, colour=SOURCE_GREY, size=9, wrap=False, top=None, bottom=None)
        r += 1
    for block in s["blocks"]:
        colour = WARNING if block["warn"] else TEXT
        r += 1
        styles.put(ws.cell(r, 1), block["title"], bold=True, size=12, colour=colour, wrap=False, top=None, bottom=None)
        if block["line"]:
            r += 1
            styles.put(ws.cell(r, 1), block["line"], bold=True, wrap=False, top=None)
        for x in block["rows"]:
            r += 1
            styles.put(ws.cell(r, 1), x["title"], bold=x.get("bold", False))
            styles.put(ws.cell(r, 2), x["text"], bold=True, colour=colour)
            ws.cell(r, 1).hyperlink = Hyperlink(ref=ws.cell(r, 1).coordinate, location=f"'{w['sheets'][x['code']]}'!A1")
        r += 1
    r += 1
    styles.put(ws.cell(r, 1), w["summary"]["changes"], bold=True, size=12, wrap=False, top=None, bottom=None)
    r += 1
    if s["change_message"]:
        styles.put(ws.cell(r, 1), s["change_message"], italic=True, colour=SOURCE_GREY, wrap=False, top=None, bottom=None)
        r += 1
    else:
        for g in s["change_groups"]:
            green = COLOURS["receiving"][0] if g["key"] == "moved_to_a" else TEXT
            styles.put(ws.cell(r, 1), f"{g['title']}: {g['count']}", bold=True, colour=green, top=None)
            if g["rows"]:
                for i, head in enumerate(g["columns"][1:], 2):
                    styles.put(ws.cell(r, i), head, colour=SOURCE_GREY, top=None, align="right" if i == 4 else "left")
            for row in g["rows"]:
                r += 1
                lines = 1
                for i, value in enumerate(row):
                    styles.put(ws.cell(r, i + 1), value, "money" if i == 3 and value is not None else "text")
                    if isinstance(value, str):
                        lines = max(lines, _text_lines(value, [32, 46, 26, 14, 14][i]))
                ws.row_dimensions[r].height = 4 + 13.5 * lines
            if g["more"]:
                r += 1
                styles.put(ws.cell(r, 1), g["more"], italic=True, colour=SOURCE_GREY, top=None, bottom=None)
            r += 2
    ws.print_area = f"A1:{get_column_letter(max(6, len(columns)))}{r}"
    ws.page_setup.orientation, ws.page_setup.paperSize = "landscape", 9
    ws.page_setup.fitToWidth = ws.page_setup.fitToHeight = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_margins.left = ws.page_margins.right = ws.page_margins.top = ws.page_margins.bottom = 0.4


def _fixed_bytes(wb, sheets, moment):
    """The saved file with every timestamp set to the run date, and without the green 'number stored as text' marks."""
    raw, out = io.BytesIO(), io.BytesIO()
    wb.save(raw)
    stamp = moment.strftime("%Y-%m-%dT%H:%M:%SZ").encode()
    with zipfile.ZipFile(raw) as source, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for name in source.namelist():
            data = source.read(name)
            if name == "docProps/core.xml":
                data = re.sub(rb"(<dcterms:modified[^>]*>)[^<]*", rb"\g<1>" + stamp, data)
            elif name.startswith("xl/worksheets/sheet"):
                number = int(re.search(r"(\d+)\.xml$", name).group(1))
                if number > 1:
                    sheet = sheets[number - 2]
                    area = f"A1:{get_column_letter(len(sheet['columns']))}{len(sheet['rows']) + 1}"
                    mark = f'<ignoredErrors><ignoredError sqref="{area}" numberStoredAsText="1"/></ignoredErrors></worksheet>'
                    data = data.replace(b"</worksheet>", mark.encode())
            info = zipfile.ZipInfo(name, date_time=moment.timetuple()[:6])
            info.compress_type = zipfile.ZIP_DEFLATED
            target.writestr(info, data)
    return out.getvalue()


def replace_file(path, data):
    """Write next to the target, then swap: a failed run never leaves half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(data)
    try:
        os.replace(temporary, path)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise


def write_workbook(results, path, config=None, previous_results=None):
    """Write the .xlsx and return its summary (see summary_dict). Raises PermissionError when the file is open in Excel."""
    model = build_model(results, config, previous_results)
    words = model["words"]
    moment = dt.datetime.combine(model["run_date"], dt.time())
    wb = Workbook()
    wb.properties.creator, wb.properties.created = "pp1-kit", moment
    summary = wb.active
    summary.title = words["sheets"]["summary"]
    styles = _Styles(summary, words["date_format_excel"])
    _draw_summary(summary, model, styles)
    for sheet in model["sheets"]:
        _draw_sheet(wb.create_sheet(sheet["title"]), sheet, words, styles)
    replace_file(path, _fixed_bytes(wb, model["sheets"], moment))
    return summary_dict(model)
