"""Compare a reader run over the lab's 179 invented emails with what the lab says each document prints.

    python -m reader.eval_lab [--rows demo/lab/invoices_per_file.json] [--merged demo/lab/invoices.json]
                              [--before demo/lab/invoices_round1.json demo/lab/invoices_round2.json]
                              [--lab C:/Users/Usuario/Documents/pp1_lab/maker] [--out reader/EVAL.md]

The reading is judged file by file, on the rows as they were before copies of one invoice were joined (--per-file of
reader.read), so that all rounds are counted alike. The joined table is judged in a section of its own.

No number in EVAL.md is typed: this script counts them. The judgements ("who is wrong") are typed, one per
disagreement, in reader/eval_verdicts.json; the script joins and counts them.
"""
import argparse
import email
import email.policy
import json
import re
import unicodedata
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent
DAYS = ["2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-12"]
SEEN_WHILE_WRITING = set("D1-001 D1-002 D1-003 D1-006 D1-012 D1-017 D2-013 D2-030 D3-015 D3-027 D3-030 D4-025".split())
LABELS = {"Invoice": "invoice", "Credit note": "credit_note", "Reminder": "reminder", "Payment question": "payment_question",
          "Statement": "statement", "Not an invoice": "other", "Bank change": "bank_change", "Suspicious": "suspicious",
          "Advertising": "advertising", "Other company's invoice": "invoice", "Unreadable": "unreadable", "Other": "other"}
HEAD = {"vendor_name": "supplier_name", "vendor_vat": "supplier_vat", "vendor_iban": "iban", "buyer_name": "buyer_name",
        "buyer_vat": "buyer_vat", "invoice_number": "invoice_number", "invoice_date": "invoice_date", "currency": "currency",
        "net_amount": "net", "tax_amount": "vat_by_rate", "gross_amount": "gross", "po_numbers": "po_numbers"}
LINE = {"quantity": "quantity", "unit_price": "unit_price", "amount": "amount", "text": "text"}
ORDER = list(HEAD) + ["number of lines"] + ["line " + k for k in LINE] + ["line po_item"]


def norm(field, v):
    """The obvious normalisation: case, spaces, punctuation and accents in texts; value, not digits, in numbers."""
    if v is None or v == []:
        return None
    if field in ("net_amount", "tax_amount", "gross_amount", "quantity", "unit_price", "amount"):
        return Decimal(str(v)).normalize()
    if field == "po_numbers":
        return tuple(sorted(re.sub(r"\s", "", x) for x in v))
    if field == "invoice_number":
        return re.sub(r"\s", "", v)
    if field in ("invoice_date", "currency"):
        return v
    v = unicodedata.normalize("NFKD", v)
    return re.sub(r"[^0-9a-z]", "", "".join(c for c in v if not unicodedata.combining(c)).lower()) or None


def tax_of(v):
    return None if not v else str(sum(Decimal(x["amount"]) for x in v))


def printed_value(field, fields):
    v = fields.get(HEAD[field])
    return tax_of(v) if field == "tax_amount" else v


def compare_item(row, item, record):
    """record(field, printed, read, equal, unsure_name)"""
    f, also = item["fields"], item.get("fields_also_acceptable") or {}
    for name in HEAD:
        printed = printed_value(name, f)
        others = [tax_of(x) if name == "tax_amount" else x for x in also.get(HEAD[name], [])]
        ok = any(norm(name, row[name]) == norm(name, x) for x in [printed] + others)
        record(name, printed, row[name], ok, name)
    versions = [f.get("lines") or []] + [x or [] for x in also.get("lines", [])]
    lines = next((v for v in versions if len(v) == len(row["lines"])), versions[0])
    record("number of lines", len(lines), len(row["lines"]), len(lines) == len(row["lines"]), "lines")
    if len(lines) != len(row["lines"]):
        return
    for i, (want, got) in enumerate(zip(lines, row["lines"]), 1):
        for name, key in LINE.items():
            # Every accepted version of the lines counts, line by line.
            ok = any(norm(name, v[i - 1].get(key)) == norm(name, got[name]) for v in versions if len(v) == len(row["lines"]))
            record("line " + name, want.get(key), got[name], ok, "lines")
    positions = [p.strip().lstrip("0") for p in re.split(r"[,;/]", f.get("po_line") or "") if p.strip()]
    if len(positions) == len(lines) or not positions:
        for want, got in zip(positions or [None] * len(lines), row["lines"]):
            record("line po_item", want, got["po_item"], want == got["po_item"], "lines")


def pair_items(rows, items):
    """Rows and truth items of one file, by invoice number first, then in order."""
    rows, pairs, left = list(rows), [], []
    for it in items:
        hit = next((r for r in rows if norm("invoice_number", r["invoice_number"]) == norm("invoice_number", it["fields"]["invoice_number"])), None)
        if hit:
            rows.remove(hit)
            pairs.append((hit, it))
        else:
            left.append(it)
    while left and rows:
        pairs.append((rows.pop(0), left.pop(0)))
    return pairs, left, rows


def evaluate(rows, lab):
    by_doc = defaultdict(list)
    for r in rows:
        by_doc[(r["email_id"].split("#")[0], r["file_name"])].append(r)
    fields = {"test": defaultdict(Counter), "seen": defaultdict(Counter)}
    n = {"test": Counter(), "seen": Counter()}
    confusion, diffs = Counter(), []
    for day in DAYS:
        keys = {}
        for line in (lab / day / "key.jsonl").read_text(encoding="utf-8").splitlines():
            k = json.loads(line)
            keys[k["case_id"]] = k
        for case, key in sorted(keys.items()):
            folder = lab / day / "out" / case
            truth = json.loads((folder / "printed.json").read_text(encoding="utf-8"))
            with open(folder / "message.eml", "rb") as f:
                mid = str(email.message_from_binary_file(f, policy=email.policy.default)["Message-ID"] or "").strip()
            part = "seen" if case in SEEN_WHILE_WRITING else "test"
            count, table = n[part], fields[part]
            count["emails"] += 1

            def diff(file, field, printed, read, unsure, row=None):
                diffs.append(dict(case=case, part=part, file=file, field=field, printed=printed, read=read, unsure=unsure,
                                  source=row["read_source"] if row else None,
                                  confidence=row["doc_type_confidence"] if row else None))

            wanted = {d["doc_ref"]: d for d in key["documents"]}
            got_files = {f for (m, f) in by_doc if m == mid}
            for file in sorted(got_files - set(wanted)):
                r = by_doc[(mid, file)][0]
                count["extra documents"] += 1
                diff(file, "document", "(not a document)", r["doc_type"], None, r)
            for file, d in wanted.items():
                got = by_doc.get((mid, file), [])
                count["documents"] += 1
                if not got:
                    count["missing documents"] += 1
                    diff(file, "document", LABELS[d["label"]], "(no row)", None)
                    continue
                want = LABELS[d["label"]]
                also = {LABELS[x] for x in d.get("label_also_acceptable", [])}
                r = got[0]
                confusion[(want, r["doc_type"])] += part == "test"
                count["type equal"] += r["doc_type"] == want
                count["type equal or acceptable"] += r["doc_type"] == want or r["doc_type"] in also
                sure = r["doc_type_confidence"] >= 0.90
                count["type sure"] += sure
                count["type sure and wrong"] += sure and r["doc_type"] != want and r["doc_type"] not in also
                if r["doc_type"] != want:
                    diff(file, "doc_type" + (" (acceptable)" if r["doc_type"] in also else ""), want, r["doc_type"], not sure, r)
                items = [i for i in truth["items"] if file in i["doc_refs"]]
                if not items:
                    continue
                pairs, unread, extra = pair_items([x for x in got if x["doc_type"] in ("invoice", "credit_note")], items)
                count["invoices"] += len(items)
                count["invoices without a row"] += len(unread)
                count["rows without an invoice"] += len(extra)
                for it in unread:
                    diff(file, "invoice", it["fields"]["invoice_number"], "(no invoice row)", None, r)
                for x in extra:
                    diff(file, "invoice", "(none)", x["invoice_number"], None, x)
                for row, it in pairs:
                    clean = [True]

                    def record(name, printed, read, ok, unsure_name):
                        table[name]["compared"] += 1
                        table[name]["equal"] += ok
                        count["fields " + row["read_source"]] += 1
                        count["equal " + row["read_source"]] += ok
                        flagged = unsure_name in row["unsure_fields"]
                        table[name]["flagged"] += flagged
                        if not ok:
                            table[name]["wrong and flagged"] += flagged
                            clean[0] = False
                            diff(file, name, printed, read, flagged, row)
                    compare_item(row, it, record)
                    count["invoices compared"] += 1
                    count["invoices " + row["read_source"]] += 1
                    count["invoices all equal"] += clean[0]
                    want_po, got_po = (set(norm("po_numbers", v) or ()) for v in (it["fields"]["po_numbers"], row["po_numbers"]))
                    count["po printed"] += len(want_po)
                    count["po found"] += len(want_po & got_po)
                    count["po invented"] += len(got_po - want_po)
    return n, fields, confusion, diffs


def pct(a, b):
    return "%.1f %%" % (100 * a / b) if b else "-"


def show(v):
    s = "null" if v is None else ", ".join(map(str, v)) or "[]" if isinstance(v, list) else str(v)
    return s.replace("|", "\\|").replace("\n", " ")


def verdict_for(d, verdicts):
    for v in verdicts:
        if d["case"] in v["match"]["cases"] and re.search(v["match"]["field"], d["field"]):
            return v
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--rows", default=KIT / "demo" / "lab" / "invoices_per_file.json")
    ap.add_argument("--merged", default=KIT / "demo" / "lab" / "invoices.json")
    ap.add_argument("--lab", default=r"C:\Users\Usuario\Documents\pp1_lab\maker")
    ap.add_argument("--out", default=HERE / "EVAL.md")
    ap.add_argument("--before", nargs="*", default=[KIT / "demo" / "lab" / ("invoices_round%d.json" % i) for i in (1, 2)],
                    help="the per-file tables of the earlier rounds")
    a = ap.parse_args()
    lab = Path(a.lab)
    rows = json.loads(Path(a.rows).read_text(encoding="utf-8"))
    n, fields, confusion, diffs = evaluate(rows, lab)
    merged = json.loads(Path(a.merged).read_text(encoding="utf-8"))
    before = [evaluate(json.loads(Path(f).read_text(encoding="utf-8")), lab) for f in a.before]
    rounds = "".join(" | round %d" % (i + 1) for i in range(len(before)))
    this = "round %d" % (len(before) + 1)
    dashes = "|---" * len(before)
    vfile = HERE / "eval_verdicts.json"
    verdicts = json.loads(vfile.read_text(encoding="utf-8")) if vfile.exists() else []
    t, o = n["test"], []
    p = o.append
    p("# How well the reader reads\n")
    p("Written by `python -m reader.eval_lab`; every number is counted by that script. Source: %d invented emails of the lab, "
      "rendered as real files, with what each document prints (`printed.json`) and what it is (`key.jsonl`).\n" % (t["emails"] + n["seen"]["emails"]))
    p("The prompt was written while looking at %d of those emails (%s). **The results below are for the other %d** unless a "
      "table says otherwise.\n" % (len(SEEN_WHILE_WRITING), ", ".join(sorted(SEEN_WHILE_WRITING)), t["emails"]))
    p("\"Equal\" is judged after ignoring case, spaces, punctuation and accents in texts and trailing zeros in numbers. Where the "
      "truth file lists a second acceptable value, that counts as equal too.\n")
    if before:
        p("**Three rounds, and round 3 is optimistic.** After round 1 the prompt and the code were corrected once: thousands "
          "separators in quantities, the invoice's own line counter, negative invoices, order confirmations, cover notes, the "
          "arrival date as a hint, TIF scans at full resolution, a second look at suspicious numbers. After round 2 two "
          "mechanisms were changed again: what makes an email text a document of its own, and that an order position needs "
          "printed words that say so. So round 3 comes after a second look at the results of this very test set. Its numbers "
          "say that the known errors are repaired, not how the reader does on mail it has never seen. **Round 1 is the only "
          "untouched measurement.** A first try at round 3 gave no valid answer for 3 attached files, which the model took for "
          "cover notes; the rule for email texts was then moved out of the common prompt and the run repeated.\n")
    p("**What this does not prove.** The emails are invented and cleanly rendered; real scans and layouts are harder. Freight and "
      "the kind of each line have no truth in the lab: they were read through by eye, not scored.\n")
    p("## 1. Size\n")
    p("| | test set | seen while writing |\n|---|---|---|")
    for k in ("emails", "documents", "missing documents", "extra documents", "invoices", "invoices without a row", "rows without an invoice",
              "invoices compared", "invoices all equal"):
        p("| %s | %d | %d |" % (k, t[k], n["seen"][k]))
    p("\nRows before joining: %d. Here an invoice that comes as PDF and as XML counts twice, once per file. \"All equal\": every "
      "field and every line equals the truth.\n" % len(rows))
    p("## 2. What the document is\n")
    p("| | %s%s |\n|---|---%s|" % (this, rounds, dashes))
    for label, k in (("equal to the lab's label", "type equal"), ("equal, or a label the lab also accepts", "type equal or acceptable"),
                     ("confidence 0.90 or more (goes on without a person)", "type sure"), ("of those, wrong", "type sure and wrong")):
        read = t["documents"] - t["missing documents"]
        read = t["type sure"] if k == "type sure and wrong" else read
        p("| %s | %d of %d (%s) |%s" % (label, t[k], read, pct(t[k], read), "".join(" %d |" % b[0]["test"][k] for b in before)))
    p("\nThe lab has 12 labels, the contract 10. Map used:\n\n| lab label | doc_type |\n|---|---|")
    for k, v in LABELS.items():
        p("| %s | `%s` |" % (k, v))
    p("\nLabel in the lab (rows) against doc_type read (columns), test set:\n")
    cols = sorted({x for pair in confusion for x in pair if confusion[pair]})
    p("| | " + " | ".join(cols) + " |\n|---" + "|---" * len(cols) + "|")
    for w in cols:
        p("| **%s** | " % w + " | ".join(str(confusion[(w, c)] or "") for c in cols) + " |")
    p("\n## 3. Fields\n")
    p("| field | compared | equal in %s | %s | wrong | wrong and marked unsure | marked unsure in all |\n|---|---|---|---%s|---|---|---|" % (
        this, rounds, dashes))
    total = Counter()
    for name in ORDER:
        c = fields["test"][name]
        total.update(c)
        p("| %s | %d | %d | %s |%s %d | %d | %d |" % (name, c["compared"], c["equal"], pct(c["equal"], c["compared"]),
          "".join(" %d |" % b[1]["test"][name]["equal"] for b in before), c["compared"] - c["equal"], c["wrong and flagged"], c["flagged"]))
    p("| **all** | %d | %d | %s |%s %d | %d | %d |" % (total["compared"], total["equal"], pct(total["equal"], total["compared"]),
      "".join(" %d |" % sum(b[1]["test"][k]["equal"] for k in ORDER) for b in before),
      total["compared"] - total["equal"], total["wrong and flagged"], total["flagged"]))
    p("\nBy who read the fields (`xml`: e-invoice data read by code, only freight, line kinds and orders in free text by the model):\n")
    p("| read from | invoices | fields compared | equal | |\n|---|---|---|---|---|")
    for src in ("pdf_text", "image", "email_body", "other", "xml"):
        if t["fields " + src]:
            p("| %s | %d | %d | %d | %s |" % (src, t["invoices " + src], t["fields " + src], t["equal " + src], pct(t["equal " + src], t["fields " + src])))
    p("\nPurchase-order numbers: %d printed, %d found (%s), %d read that the truth file does not list.\n" % (
        t["po printed"], t["po found"], pct(t["po found"], t["po printed"]), t["po invented"]))
    p("## 4. One row per invoice\n")
    conflicts = [r for r in merged if r["conflicting_fields"]]
    joined = [r for r in merged if "same invoice also in" in (r["reader_notes"] or "")]
    p("%d rows, one per file, became %d rows, one per invoice or other document: %d rows stand for several files. All 179 emails are "
      "counted here.\n" % (len(rows), len(merged), len(joined)))
    per_field = Counter(f for r in conflicts for f in r["conflicting_fields"])
    p("In %d rows the files disagree: %s.\n" % (len(conflicts), ", ".join("`%s` %d" % x for x in per_field.most_common()) or "none"))
    case_of = {}
    for day in DAYS:
        for eml in sorted((lab / day / "out").glob("*/message.eml")):
            with open(eml, "rb") as f:
                case_of.setdefault(str(email.message_from_binary_file(f, policy=email.policy.default)["Message-ID"] or "").strip(), eml.parent.name)
    p("| case | row taken from | conflicts |\n|---|---|---|")
    for r in conflicts:
        p("| %s | %s | %s |" % (case_of.get(r["email_id"].split("#")[0], "?"), show(r["file_name"]),
                                 show("; ".join(x for x in r["reader_notes"].split("; ") if x.startswith("CONFLICT ")))))
    p("\nThe lab has no list of true conflicts. These were checked by opening the files, and a separate check looked for the values of every data file in the text of the PDF beside it: it found no conflict that is missing here.\n")
    p("## 5. Who is wrong, by kind of disagreement\n")
    test_diffs = [d for d in diffs if d["part"] == "test"]
    kinds, left = defaultdict(int), 0
    for d in diffs:
        d["verdict"] = verdict_for(d, verdicts)
    for d in test_diffs:
        if d["verdict"]:
            kinds[d["verdict"]["kind"]] += 1
        else:
            left += 1
    p("| who | kind of disagreement | how many | explanation |\n|---|---|---|---|")
    who = Counter()
    for v in verdicts:
        who[v["who"]] += kinds.get(v["kind"], 0)
        if kinds.get(v["kind"]):
            p("| %s | %s | %d | %s |" % (v["who"], v["kind"], kinds.pop(v["kind"]), v["why"]))
    p("\nTotal of the test set: %d disagreements: %s.%s\n" % (len(test_diffs), "; ".join("%s %d" % x for x in who.most_common() if x[1]),
      " Not judged: %d." % left if left else ""))
    p("## 6. Every disagreement\n")
    p("`unsure`: the field was in `unsure_fields` (for doc_type: the confidence was below 0.90).\n")
    p("| case | file | read from | field | printed (truth file) | read | unsure | who is wrong |\n|---|---|---|---|---|---|---|---|")
    for d in diffs:
        p("| %s%s | %s | %s | %s | %s | %s | %s | %s |" % (d["case"], " (seen)" if d["part"] == "seen" else "", show(d["file"]), d["source"] or "",
          d["field"], show(d["printed"]), show(d["read"]), {None: "", True: "yes", False: "no"}[d["unsure"]],
          (d["verdict"] or {}).get("who", "")))
    Path(a.out).write_text("\n".join(o) + "\n", encoding="utf-8")
    print("wrote %s: %d of %d fields equal, %d disagreements, %d not judged" % (a.out, total["equal"], total["compared"], len(diffs),
          sum(d["verdict"] is None for d in diffs)))


if __name__ == "__main__":
    main()
