"""Read a folder of .eml files into the `invoices` table.

    python -m reader.read --input <folder> --out invoices.json [--model claude-haiku-5-5] [--cache <dir>]
                          [--workers 4] [--limit N] [--backend module:function] [--failed-to-sheet-0]
                          [--per-file files.json]

One model call per document, no tools (two for a PDF with e-invoice data inside: its data and its page). Code fills everything code can know and checks what the model says; a check
that fails adds a doubt (unsure_fields, reader_notes) and never changes a value. Files of one email that show the same
invoice become one row (merge.py).
If a document gets no valid answer, nothing is written and the exit code is 1; the answers already given are in the
cache, so running again asks only for what is missing. With --failed-to-sheet-0 such a document is written as
`unreadable` instead, with the error in reader_notes, so that a person sees it.
"""
import argparse
import dataclasses
import datetime as dt
import hashlib
import json
import re
import sys
import time
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

from contracts.validate import SPEC, validate_table

from . import prepare
from .merge import iban_is_wrong, merge_copies, merge_page
from .model import DEFAULT_MODEL, ModelError, Reader, load_backend

HERE = Path(__file__).resolve().parent
FIELDS = [f["name"] for f in SPEC["invoices"]["fields"]]
SCHEMA = json.loads((HERE / "schema.json").read_text(encoding="utf-8"))
SCHEMA_XML = json.loads((HERE / "schema_xml.json").read_text(encoding="utf-8"))
BODY_CONTEXT = 1500          # characters of the email text shown beside an attachment
CENT = Decimal("0.01")
COVER_NOTE_RULE = (
    "Is this email text a document or just a cover note? Decide from what the text says. Leave out the greeting, the "
    "signature, the disclaimer, and every sentence that only hands over the files or asks to process them (\"please find our "
    "invoice attached\", \"can you process this invoice\", \"here is our order confirmation\", an automatic scanner message).\n"
    "- Nothing left that matters: is_document is false.\n"
    "- Something left that reminds of an unpaid invoice, asks whether an invoice has arrived, where it stands or when it will "
    "be paid, announces a new bank account, or is an invoice typed in the text: is_document is true, whoever writes it, "
    "supplier or colleague, and also when the attached file says the same.\n"
    "The attached files are read separately; do not miss them and do not describe them.")


def _prompt(name, schema):
    text = (HERE / name).read_text(encoding="utf-8")
    return text.replace("{{SCHEMA}}", json.dumps(schema, separators=(",", ":")))


PROMPT = _prompt("prompt.txt", SCHEMA)
PROMPT_XML = _prompt("prompt_xml.txt", SCHEMA_XML)


# ---------------------------------------------------------------- what the model sees
def message_for(mail, doc):
    """The content blocks for one document."""
    files = [d.name for d in mail.docs if d.name != prepare.BODY]
    head = "EMAIL\nFrom: %s\nArrived: %s\nSubject: %s\nAttached files: %s\n" % (
        mail.sender, (mail.received_at or "unknown")[:10], mail.subject, ", ".join(files) or "none")
    if doc.name == prepare.BODY:
        head += ("\nDOCUMENT TO READ: the text of this email. In a chain of replies, the newest message (at the top) "
                 "decides what it is.\n<<<\n%s\n>>>" % doc.text)
        if files:
            head += "\n\n" + COVER_NOTE_RULE
        return [{"type": "text", "text": head}]
    head += "Text of the email (context only):\n<<<\n%s\n>>>\n\nDOCUMENT TO READ: the attached file %s\n" % (
        mail.body[:BODY_CONTEXT], doc.name)
    if doc.text:
        head += "Its text:\n<<<\n%s\n>>>" % doc.text
    return [{"type": "text", "text": head}] + [{"type": "image", "png": png} for png in doc.images]


def message_for_xml(doc):
    lines = "\n".join("%d. %s | amount %s" % (i + 1, ln["text"], ln["amount"])
                      for i, ln in enumerate(doc.einvoice["fields"]["lines"]))
    text = "LINES\n%s\n\nTHE DATA FILE\n<<<\n%s\n>>>" % (lines or "(none)", doc.xml[:prepare.MAX_TEXT])
    if doc.ftype == "pdf" and doc.text:
        text += "\n\nTHE PDF PAGE that carries the data file\n<<<\n%s\n>>>" % doc.text
    return [{"type": "text", "text": text}]


def _full_answer_problems(answer):
    docs = answer["documents"]
    if answer["is_document"] != bool(docs):
        return ["is_document is %s but documents has %d entries" % (answer["is_document"], len(docs))]
    if len(docs) > 1 and any(d["doc_type"] not in ("invoice", "credit_note") for d in docs):
        return ["a file gives several entries only when every entry is an invoice or credit note"]
    out = []
    for d in docs:
        if d["invoice_date"]:
            try:
                dt.date.fromisoformat(d["invoice_date"])
            except ValueError:
                out.append("invoice_date %s is not a calendar date" % d["invoice_date"])
    return out


# ---------------------------------------------------------------- doubts added by code
def _squeeze(s):
    return re.sub(r"[^0-9a-z]", "", s.lower())


def looks_misread(answer):
    """Signs of a wrong reading rather than of a wrong document. They earn the document one second look."""
    out = []
    for d in answer["documents"]:
        if iban_is_wrong(d["vendor_iban"]):
            out.append("the check digits of the bank account %s do not fit; read it digit by digit" % d["vendor_iban"])
        for ln in d["lines"]:
            if None not in (ln["quantity"], ln["unit_price"], ln["amount"]):
                q, p, a = (abs(Decimal(ln[k])) for k in ("quantity", "unit_price", "amount"))
                if q * p and a and any(abs(q * p * f - a) <= a / 100 for f in (1000, Decimal("0.001"))):
                    out.append("quantity %s x price %s is a thousand times off the amount %s; is a dot or comma a "
                               "thousands separator?" % (ln["quantity"], ln["unit_price"], ln["amount"]))
    return out


def add_doubts(entry, doc):
    """Compare the entry with itself and with the document's own text. Adds to unsure_fields, returns notes."""
    unsure, notes = entry["unsure_fields"], []

    def doubt(names, note):
        unsure.extend(n for n in names if n not in unsure)
        notes.append(note)

    if entry["doc_type"] not in ("invoice", "credit_note"):
        return notes
    dec = {k: Decimal(entry[k]) if entry[k] is not None else None for k in ("net_amount", "tax_amount", "gross_amount")}
    if None not in dec.values() and abs(dec["net_amount"] + dec["tax_amount"] - dec["gross_amount"]) > CENT:
        doubt(["net_amount", "tax_amount", "gross_amount"], "net plus tax is not gross")
    amounts = [ln["amount"] for ln in entry["lines"]]
    if amounts and None not in amounts and dec["net_amount"] is not None:
        total = sum(map(Decimal, amounts))
        if abs(total - dec["net_amount"]) > CENT:
            doubt(["lines", "net_amount"], "the lines add up to %s, not to the net amount" % total)
    for i, ln in enumerate(entry["lines"], 1):
        if None not in (ln["quantity"], ln["unit_price"], ln["amount"]):
            q, p, a = (Decimal(ln[k]) for k in ("quantity", "unit_price", "amount"))
            # The printed price is rounded: allow half of its last digit for every unit.
            slack = CENT + abs(q) * Decimal(1).scaleb(p.as_tuple().exponent) / 2
            if abs(abs(q * p) - abs(a)) > slack:
                doubt(["lines"], "line %d: quantity x price is not the amount" % i)
    if iban_is_wrong(entry["vendor_iban"]):
        doubt(["vendor_iban"], "the check digits of the bank account do not fit")
    if doc.read_source == "pdf_text" and not doc.truncated:
        page = _squeeze(doc.text)
        for name, values in (("invoice_number", [entry["invoice_number"]]), ("po_numbers", entry["po_numbers"])):
            for v in values:
                if v and _squeeze(v) not in page:
                    doubt([name], "%s %s is not in the text of the PDF (perhaps only in a picture on it)" % (name, v))
    return notes


# ---------------------------------------------------------------- rows
def doc_id(email_id, file_name, index):
    return hashlib.sha256("\n".join([email_id, file_name, str(index)]).encode("utf-8")).hexdigest()[:16]


def _clean(s):
    return (re.sub(r"\s+", " ", s).strip() or None) if isinstance(s, str) else s


def blank_entry(doc_type, confidence):
    entry = dict.fromkeys(["vendor_name", "vendor_vat", "vendor_iban", "buyer_name", "buyer_vat", "invoice_number",
                           "invoice_date", "currency", "net_amount", "tax_amount", "gross_amount", "freight_evidence", "notes"])
    return dict(entry, doc_type=doc_type, doc_type_confidence=confidence, po_numbers=[], freight="none", lines=[],
                unsure_fields=[])


def make_row(mail, doc, index, entry, notes):
    """Put one entry into the exact shape of the contract."""
    e = {k: _clean(v) for k, v in entry.items()}
    notes, unsure, lines = list(notes), list(e["unsure_fields"]), []
    for ln in e["lines"]:
        ln = {k: _clean(v) for k, v in ln.items()}
        item = ln["po_item"]
        if item is not None:
            ln["po_item"] = (item.lstrip("0") if item.isdigit() else "") or None
            if not ln["po_item"]:
                notes.append("order position printed as '%s'" % item)
                unsure.append("lines")
        lines.append(ln)
    po_numbers = [_clean(p) for p in e["po_numbers"]] + [ln["po_number"] for ln in lines]
    e.update(lines=lines, po_numbers=list(dict.fromkeys(p for p in po_numbers if p)), conflicting_fields=[],
             doc_id=doc_id(mail.email_id, doc.name, index), email_id=mail.email_id, received_at=mail.received_at,
             sender=mail.sender, subject=mail.subject, file_name=doc.name, read_source=doc.read_source,
             unsure_fields=[n for n in FIELDS if n in unsure],
             reader_notes="; ".join(n for n in [e["notes"]] + notes if n) or None)
    return {k: e[k] for k in FIELDS}


COUNTER_HEADS = set("pos position posicion posizione poz pozycja nr no num number numero n lin linea line ligne linje lp item "
                    "zeile rij regel row".split())


def drop_row_counters(entry):
    """Take po_item_label out of the lines, and po_item too when no printed words make it a position of the ORDER.

    The invoice's own row numbers (1, 2, 3 or 10, 20, 30) stand under a head such as "Pos." or "Nr."; that head alone
    proves nothing. "(pos. 10)" inside the line's own text does: the supplier wrote it there on purpose.
    """
    for ln in entry["lines"]:
        label = ln.pop("po_item_label") or ""
        words = re.findall(r"[^\W\d_]+", unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode().lower())
        item = (ln["po_item"] or "").strip().lstrip("0")
        in_text = words and item and re.search(r"\b%s\W*0*%s\b" % (re.escape(words[-1]), re.escape(item)), (ln["text"] or "").lower())
        if not words or (set(words) <= COUNTER_HEADS and not in_text):
            ln["po_item"] = None


def rows_from_answer(mail, doc, answer):
    rows = []
    for i, entry in enumerate(json.loads(json.dumps(answer["documents"]))):
        drop_row_counters(entry)
        rows.append(make_row(mail, doc, i, entry, doc.notes + add_doubts(entry, doc)))
    return rows


def rows_from_einvoice(mail, doc, answer):
    """Data read by code; freight, line kinds and purchase orders hidden in free text come from the model."""
    fields = doc.einvoice["fields"]
    entry = blank_entry(doc.einvoice["doc_type"], 1.0)
    entry.update(fields)
    entry["lines"] = [dict(ln, kind=k) for ln, k in zip(fields["lines"], answer["line_kinds"])]
    entry["po_numbers"] = fields["po_numbers"] + answer["po_numbers_in_text"]
    entry.update(freight=answer["freight"], freight_evidence=answer["freight_evidence"], notes=answer["notes"],
                 unsure_fields=list(answer["unsure_fields"]))
    notes = doc.notes + doc.einvoice["notes"] + add_doubts(entry, doc)
    return [make_row(mail, doc, 0, entry, notes)]


def read_document(mail, doc, reader):
    """All rows of one document. An empty list only for an email text that is a cover note."""
    if doc.error:
        return [make_row(mail, doc, 0, blank_entry("unreadable", 1.0), doc.notes + [doc.error])]
    if doc.name == prepare.BODY and not doc.text:
        return [make_row(mail, doc, 0, blank_entry("other", 1.0), ["the email has no text and no attachment"])]
    if doc.einvoice:
        want = len(doc.einvoice["fields"]["lines"])

        def problems(a):
            n = len(a["line_kinds"])
            return [] if n == want else ["line_kinds has %d values for %d lines" % (n, want)]
        extra = reader.ask(PROMPT_XML, message_for_xml(doc), SCHEMA_XML, problems)
        row = rows_from_einvoice(mail, doc, extra)[0]
        if not doc.images:
            return [row]                                # a pure data file
        # A PDF with data inside: read its page like any other page and compare the two.
        page_doc = dataclasses.replace(doc, einvoice=None, read_source="pdf_text" if doc.text else "image", notes=[])
        pages = rows_from_answer(mail, page_doc, reader.ask(PROMPT, message_for(mail, page_doc), SCHEMA, _full_answer_problems,
                                                            looks_misread))
        page = next((p for p in pages if p["invoice_number"] == row["invoice_number"]), pages[0])
        for name in ("net_amount", "gross_amount"):
            page[name] = page[name] or extra["page_" + name]
        return [merge_page(row, page)]

    cover_note_possible = doc.name == prepare.BODY and len(mail.docs) > 1

    def problems(a):
        out = _full_answer_problems(a)
        if not a["is_document"] and not cover_note_possible:
            out.append("is_document can be false only for the text of an email with attached files")
        return out
    return rows_from_answer(mail, doc, reader.ask(PROMPT, message_for(mail, doc), SCHEMA, problems, looks_misread))


# ---------------------------------------------------------------- the run
def load_folder(folder, limit=None):
    """Open every .eml under the folder. The same message saved twice is read once; that is reported."""
    paths = sorted(p for p in Path(folder).rglob("*") if p.suffix.lower() == ".eml" and p.is_file())
    mails, seen, reports = [], {}, []
    for path in paths[:limit]:
        mail = prepare.open_email(path)
        content = hashlib.sha256(repr([(d.name, hashlib.sha256(d.data).hexdigest()) for d in mail.docs]).encode()).hexdigest()
        if mail.email_id in seen:
            first, first_content = seen[mail.email_id]
            if first_content == content:
                reports.append("%s: same message as %s, read once" % (path, first))
                continue
            reports.append("%s: same Message-ID as %s but other content, read as its own email" % (path, first))
            mail.email_id += "#" + content[:12]
        else:
            seen[mail.email_id] = (path, content)
        reports += ["%s: %s not read, %s" % (path, name, why) for name, why in mail.skipped]
        mails.append(mail)
    return mails, reports


def read_folder(folder, reader, workers=4, limit=None, failed_to_sheet_0=False):
    """Return (rows, failures, stats). `failures` lists the documents that got no valid answer; stats["per_file"] holds
    the rows as each file gave them, before the copies of one invoice were joined."""
    mails, reports = load_folder(folder, limit)
    jobs = [(m, d) for m in mails for d in m.docs]

    def work(job):
        try:
            return read_document(*job, reader), None
        except ModelError as e:
            return None, str(e)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(work, jobs))
    failures, by_mail, cover_notes = [], {}, 0
    for (mail, doc), (got, error) in zip(jobs, results):
        if error:
            failures.append("%s: %s: %s" % (mail.path, doc.name, error))
            if not failed_to_sheet_0:
                continue
            got = [make_row(mail, doc, 0, blank_entry("unreadable", 0.0),
                            doc.notes + ["the model gave no valid answer: " + error[:300]])]
        cover_notes += not got
        by_mail.setdefault(id(mail), []).extend(got)
    per_file = [r for group in by_mail.values() for r in group]
    rows = [r for group in by_mail.values() for r in merge_copies(group)]
    return rows, failures, {"per_file": per_file, "emails": len(mails), "documents": len(jobs) - cover_notes, "cover_notes": cover_notes,
                            "reports": reports}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m reader.read", description=__doc__.split("\n")[0])
    ap.add_argument("--input", required=True, help="folder with .eml files, sub-folders included")
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--cache", help="folder for the answers (default: reader_cache beside --out)")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, help="read only the first N emails")
    ap.add_argument("--backend", help="module:function, see reader/model.py")
    ap.add_argument("--failed-to-sheet-0", action="store_true",
                    help="write a document without a valid answer as unreadable instead of stopping")
    ap.add_argument("--per-file", help="also write the rows of every file before copies are joined (for checking the reading)")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if not Path(a.input).is_dir():
        ap.error("no such folder: %s" % a.input)
    t0 = time.time()
    out = Path(a.out)
    reader = Reader(a.model, a.cache or out.parent / "reader_cache", load_backend(a.backend))
    rows, failures, stats = read_folder(a.input, reader, a.workers, a.limit, a.failed_to_sheet_0)
    for line in stats["reports"]:
        print("NOTE", line)
    for line in failures:
        print("FAILED", line)
    if not stats["emails"]:
        print("no .eml file found in", a.input)
        return 1
    print("emails %d, documents %d (and %d email texts that are only cover notes), rows %d" % (
        stats["emails"], stats["documents"], stats["cover_notes"], len(rows)))
    conflicts = [r for r in rows if r["conflicting_fields"]]
    print("copies of an invoice joined: %d rows became %d; files disagree on %d rows %s" % (
        len(stats["per_file"]), len(rows), len(conflicts), dict(Counter(f for r in conflicts for f in r["conflicting_fields"]))))
    print("doc_type:", dict(Counter(r["doc_type"] for r in rows).most_common()))
    print("read_source:", dict(Counter(r["read_source"] for r in rows).most_common()))
    print("model %s: %d calls (%d of them retries), %d cache hits, cost reported %.4f USD, %.0f s" % (
        a.model, reader.calls, reader.retries, reader.cache_hits, reader.cost, time.time() - t0))
    if failures and not a.failed_to_sheet_0:
        print("NOT WRITTEN: %d document(s) got no valid answer. Run again: only these are asked again." % len(failures))
        return 1
    problems = validate_table("invoices", rows)
    if problems:
        print("NOT WRITTEN: the table breaks the contract:", *problems, sep="\n  ")
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    if a.per_file:
        Path(a.per_file).write_text(json.dumps(stats["per_file"], ensure_ascii=False, indent=1), encoding="utf-8")
    print("wrote", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
