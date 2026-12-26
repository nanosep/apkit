"""One row per invoice per email: join the rows that several files of one email give for the same invoice.

The input is the per-file rows of ONE email, already in the contract's shape; no document and no model is needed.

Same invoice: two rows from different files, both invoice or credit note, and
  1. the same invoice number, the same kind, and not two suppliers (name and VAT number both different); or
  2. a data file and another file with the same name before the extension (F1.xml, F1.pdf), one invoice in each: this
     pair is joined even when number or kind differ, and the difference is a conflict; or
  3. a data file and another file, the only ones left over in the email, with the same supplier, date and gross amount.
The data file gives the row; without one, the file that is easiest to read. A field it leaves empty is filled from the
other file, and the note says so. Where both print a field and the values differ, the field is in conflicting_fields.
"""
import re
from decimal import Decimal
from itertools import combinations

CENT = Decimal("0.01")
COMPARED = ["doc_type", "vendor_vat", "vendor_iban", "invoice_number", "invoice_date", "currency", "net_amount", "tax_amount",
            "gross_amount", "po_numbers"]
FILLED = ["vendor_name", "vendor_vat", "vendor_iban", "buyer_name", "buyer_vat", "invoice_number", "invoice_date", "currency",
          "net_amount", "tax_amount", "gross_amount"]
SOURCES = ["xml", "pdf_text", "other", "image", "email_body"]      # best first


def squeeze(s):
    return re.sub(r"[^0-9A-Z]", "", (s or "").upper())


def iban_is_wrong(s):
    """True when `s` is written like an IBAN but its check digits do not fit. Local account numbers are never wrong."""
    s = squeeze(s)
    if not re.fullmatch(r"[A-Z]{2}\d{2}[0-9A-Z]{11,30}", s):
        return False
    return int("".join(str(int(c, 36)) for c in s[4:] + s[:4])) % 97 != 1


def _number(s):
    return squeeze(s).lstrip("0")


def _po(s):
    return squeeze(s).lstrip("0")


def _ending(a, b, least):
    """One is the other with something in front (a country code, the bank part of an IBAN)."""
    short, long = sorted((a, b), key=len)
    return len(short) >= least and long.endswith(short)


def agree(name, a, b, credit=False):
    """Do two printed values say the same thing? Only ways of writing are forgiven, never a different value."""
    if name in ("net_amount", "tax_amount", "gross_amount"):
        a, b = Decimal(a), Decimal(b)
        return abs(a - b) <= CENT or (credit and abs(abs(a) - abs(b)) <= CENT)     # a credit note with or without its minus
    if name == "invoice_date":
        y, m, d = b.split("-")
        return a in (b, "-".join((y, d, m)))                                       # 07/12 read as 12/07
    if name == "vendor_iban":
        return squeeze(a) == squeeze(b) or _ending(squeeze(a), squeeze(b), 8)
    if name == "vendor_vat":
        return squeeze(a) == squeeze(b) or _ending(squeeze(a), squeeze(b), 8)
    if name == "po_numbers":
        a, b = {_po(x) for x in a}, {_po(x) for x in b}
        return a <= b or b <= a                      # e-invoice data has room for one order in its head, a page for more
    if name == "invoice_number":
        return _number(a) == _number(b)
    return a == b


def _stem(name):
    return re.sub(r"(\.(xml|pdf|p7m|tiff?|jpe?g|png|docx|xlsx|html?|txt))+$", "", (name or "").lower())


def _is_invoice(r):
    return r["doc_type"] in ("invoice", "credit_note")


def _other_supplier(a, b):
    def differ(x, y, same):
        return bool(x and y) and not same
    return (differ(a["vendor_vat"], b["vendor_vat"], a["vendor_vat"] and b["vendor_vat"] and agree("vendor_vat", a["vendor_vat"], b["vendor_vat"]))
            and differ(a["vendor_name"], b["vendor_name"], squeeze(a["vendor_name"]) == squeeze(b["vendor_name"])))


def group_copies(rows):
    """Lists of rows that show the same invoice; a row on its own is a list of one. Order of first appearance."""
    groups = [[r] for r in rows]

    def join(test):
        done = False
        while not done:
            done = True
            for g, h in combinations(groups, 2):
                if not {r["file_name"] for r in g} & {r["file_name"] for r in h} and all(_is_invoice(r) for r in g + h) and test(g, h):
                    g.extend(h)
                    groups[:] = [x for x in groups if x is not h]
                    done = False
                    break

    per_file = {}
    for r in rows:
        per_file[r["file_name"]] = per_file.get(r["file_name"], 0) + _is_invoice(r)

    def data_and_picture(g, h):
        return any(r["read_source"] == "xml" for r in g) != any(r["read_source"] == "xml" for r in h)

    join(lambda g, h: any(a["invoice_number"] and b["invoice_number"] and _number(a["invoice_number"]) == _number(b["invoice_number"])
                          and a["doc_type"] == b["doc_type"] and not _other_supplier(a, b) for a in g for b in h))
    join(lambda g, h: data_and_picture(g, h) and any(
        _stem(a["file_name"]) == _stem(b["file_name"]) and per_file[a["file_name"]] == per_file[b["file_name"]] == 1 for a in g for b in h))
    single = [g for g in groups if len(g) == 1 and _is_invoice(g[0])]
    if len(single) == 2:
        join(lambda g, h: g in single and h in single and data_and_picture(g, h) and not _other_supplier(g[0], h[0])
             and all(g[0][k] and h[0][k] and agree(k, g[0][k], h[0][k]) for k in ("invoice_date", "gross_amount")))
    return groups


def _show(v):
    return "+".join(v) if isinstance(v, list) else v


def merge_page(data_row, page_row):
    """One PDF, read twice: the data inside it and the page a person sees. Same comparison as between two files."""
    page = dict(page_row, read_source="other", reader_notes=None)
    return merge([data_row, page], {id(data_row): "data in %s", id(page): "page of %s"})


def merge(group, labels=None):
    """One row out of the rows of one invoice. `labels` names the two readings of a single file."""
    def name_of(r):
        return labels[id(r)] % r["file_name"] if labels else r["file_name"]

    ranked = sorted(group, key=lambda r: SOURCES.index(r["read_source"]))
    row, others = dict(ranked[0]), ranked[1:]
    if not others:
        return row
    notes, unsure = [row["reader_notes"]], set(row["unsure_fields"])
    conflicts = [n for r in ranked for n in r["conflicting_fields"]]      # found before, inside one of the files
    notes += [c for r in others for c in (r["reader_notes"] or "").split("; ") if c.startswith("CONFLICT ")]
    if not labels:
        notes.append("same invoice also in " + ", ".join(r["file_name"] for r in others))
    credit = all(r["doc_type"] == "credit_note" for r in ranked)
    for name in COMPARED:
        printed = [r for r in ranked if r[name]]
        if name == "vendor_iban":
            # Check digits that fail mean a misread picture, not another account; nobody can be paid on it either.
            wrong = [r for r in printed if iban_is_wrong(r[name])]
            if wrong and len(wrong) < len(printed):
                printed = [r for r in printed if r not in wrong]
                notes += ["bank account %s read in %s fails its check digits, not used" % (r[name], name_of(r)) for r in wrong]
                unsure.add(name)
                row[name] = printed[0][name]
        if any(not agree(name, a[name], b[name], credit) for a, b in combinations(printed, 2)):
            conflicts.append(name)
            notes.append("CONFLICT %s: %s" % (name, " / ".join("%s (%s)" % (_show(r[name]), name_of(r)) for r in printed)))
    for name in FILLED:
        source = next((r for r in others if row[name] is None and r[name] is not None), None)
        if source:
            row[name] = source[name]
            notes.append("%s taken from %s" % (name, name_of(source)))
            unsure.update({name} & set(source["unsure_fields"]))
    if "po_numbers" not in conflicts:
        for r in others:
            more = [p for p in r["po_numbers"] if _po(p) not in {_po(x) for x in row["po_numbers"]}]
            if more:
                row["po_numbers"] = row["po_numbers"] + more
                notes.append("po_numbers %s taken from %s" % (_show(more), name_of(r)))
                unsure.update({"po_numbers"} & set(r["unsure_fields"]))
    row["unsure_fields"] = [n for n in row if n in unsure]
    row["conflicting_fields"] = [n for n in row if n in conflicts]
    row["reader_notes"] = "; ".join(n for n in notes if n)
    return row


def merge_copies(rows):
    return [merge(g) for g in group_copies(rows)]
