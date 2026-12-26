"""Compare the prototype's sheets with the lab's answer key and write CROSSCHECK.md.

    python demo/lab/crosscheck.py [--lab <pp1_lab folder>]

Three separate things are computed for every invoice:
  1. the sheets that carry out the key's own decision (table ACTION_SHEETS);
  2. the sheet the prototype's SPEC gives for what the document prints, worked out here by a second, small
     implementation of the stations (`Spec`). It does not import `core`, so a fault in the core shows;
  3. the sheet the prototype really gave.
1 against 3 is agreement with the specialist. 2 against 3 is conformity with the SPEC.
"""
import argparse
import json
import re
import unicodedata
from collections import Counter, defaultdict
from decimal import Decimal as D
from pathlib import Path

HERE = Path(__file__).resolve().parent
DAYS = ["2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-12"]
SHEETS = "A B C D E F 0 1 2 3".split()
CENT = D("0.01")

# ---------------------------------------------------------------------------------------------------------------
# The mapping. (action, code) -> (sheets that carry out the decision, rule left out or None, reason).
# A row with a rule left out has no sheet of its own: the expected sheet is what SPEC gives for the same facts.
# ---------------------------------------------------------------------------------------------------------------
ACTION_SHEETS = {
    ("propose_post", ""): ("A", None, "post = ready to post"),
    ("park_and_ask", "3.1"): ("DC", None, "goods receipt missing in full or in part"),
    ("park_and_ask", "4.4"): ("D", None, "service entry sheet missing = nothing received"),
    ("park_and_ask", "1.1"): ("B", None, "price or surcharge question to purchasing"),
    ("park_and_ask", "2.11"): ("F", None, "PO used up, ask for an increase"),
    ("park_and_ask", "3.2"): ("F", None, "more invoiced than ordered = no room on the PO"),
    ("park_and_ask", "2.3"): ("B", None, "an item that is not on the PO = amount the PO does not explain"),
    ("park_and_ask", "2.6"): ("E", None, "PO line deleted or locked"),
    ("park_and_ask", "2.13"): ("E", None, "invoice vendor is not the PO vendor"),
    ("park_and_ask", "6.1"): ("3", None, "no PO: receipt, approval and coding are missing"),
    ("park_and_ask", "1.2"): ("0", None, "credit note, ask who approved: a person looks"),
    ("park_and_ask", "4.2"): ("", "two-way limit", "above the limit, Operations confirms an item without receipt obligation"),
    ("to_approve", ""): ("3", None, "no PO, needs approval"),
    ("to_approve", "6.1"): ("3", None, "no PO, needs approval"),
    ("stop_duplicate", "7.9"): ("2", None, "already in SAP or already seen"),
    ("link_to_first_case", ""): ("2", None, "the same file or email again"),
    ("door2", ""): ("2", None, "copy of an invoice SAP already holds, sent with a reminder"),
    ("ask_sourcing_currency", "2.7"): ("0", None, "invoice currency differs from the PO"),
    ("stop_iban_mismatch", ""): ("0", None, "bank account not on record: a person looks"),
    ("bank_change_to_vendor_master", ""): ("0", None, "the same stop, other desk"),
    ("review_desk", ""): ("0", None, "a person looks"),
    ("return_to_supplier", ""): ("0", None, "return without a code: a person looks first"),
    ("return_to_supplier", "7.1"): ("0", None, "no invoice number"),
    ("return_to_supplier", "7.6"): ("3E", None, "no PO (3) or not a valid PO (E)"),
    ("credit_note_rules", ""): ("", "credit note matching", "SPEC only parks credit notes: 0, or 3 without a PO"),
    ("return_to_supplier", "7.2"): ("", "minimum legal content", "no invoice date printed"),
    ("return_to_supplier", "7.3"): ("0", None, "no currency printed: a person looks (SPEC, last check 1)"),
    ("return_to_supplier", "7.4"): ("", "buyer name or VAT", "old company name"),
    ("return_to_supplier", "7.5"): ("", "buyer name or VAT", "wrong company name"),
    ("return_to_supplier", "7.13"): ("", "invoice arithmetic", "the invoice does not add up"),
    ("return_to_supplier", "7.15"): ("", "supplier VAT missing", "supplier VAT number missing"),
    ("return_to_supplier", "7.18"): ("", "buyer name or VAT", "buyer VAT number missing or wrong"),
    ("intercompany_path", ""): ("", "intercompany", "own path for group companies"),
    ("vendor_master_request", ""): ("", "vendor blocked or not set up", "vendor blocked in the master data"),
    ("vendor_master_request", "5.6"): ("", "vendor blocked or not set up", "vendor not set up for this company"),
    ("ask_sourcing_no_return", ""): ("", "critical or government vendor", "never returned, sourcing decides"),
    ("forward_to_other_company", ""): ("", "buyer outside our companies", "sent on to another group company"),
}
# Where the action alone does not tell which rule decided (read in the maker's notes).
CASE_RULE = {
    "D2-019": ("approval (standing approval)", "no PO, posted under the 2026 standing approval"),
    "D3-003": ("approval (standing approval)", "no PO, posted under the 2026 standing approval"),
    "D4-003": ("approval (standing approval)", "no PO, posted under the 2026 standing approval"),
    "D4-004": ("approval (standing approval)", "no PO, posted under the 2026 standing approval"),
    "D1-003": ("approval (standing approval)", "no PO, posted under the 2026 standing approval"),
    "D3-023": ("tolerance", "quantity 0.4 % over what was received"),
    "D4-007": ("tolerance", "delivered more than ordered, and a price gap inside the tolerance"),
    "D4-017": ("tolerance", "price gap of CHF 140.00 inside the tolerance"),
    "D3-013": ("finding the right PO", "the specialist uses the vendor's own PO instead of the misprinted one"),
    "D3-028": ("finding the right PO", "the specialist uses the vendor's PO in the right company"),
    "D2-049": ("mail folder", "came from Junk Email"),
    "D4-002": ("mail folder", "came from Junk Email"),
    "D3-034": ("invoice date", "invoice is 13 months old"),
    "D3-036": ("invoice date", "invoice date is in the future"),
    "D2-030": ("duplicate beyond vendor + number", "number reused by the supplier for another invoice"),
    "D4-022": ("duplicate beyond vendor + number", "same date and amount under a new number"),
    "D4-028": ("corrected resubmission", "the first copy was returned to the supplier, this one is corrected"),
    "D4-034": ("corrected resubmission", "the first copy was returned to the supplier, this one is corrected"),
    "D4-015": ("bank account on a document without PO", "SPEC compares it but only stops sheet A"),
    "D3-018": ("bank account on a document without PO", "SPEC compares it but only stops sheet A"),
    "D4-040": ("vendor blocked or not set up", "prints the account of an inactive double of the vendor"),
}
# Documents that are neither invoice nor credit note in the key: station 1 answers them.
DOCUMENT_SHEETS = {
    "no_action_advertising": "1", "door2": "1", "keep_not_an_invoice": "1", "statement_answer": "1",
    "bank_change_to_vendor_master": "1", "vendor_master_request": "1", "link_to_first_case": "12", "other": "1",
    "report_phishing": "01", "review_desk": "01", "return_to_supplier": "0", "backup": "1",
}

# One line for every invoice where the prototype's sheet does not carry out the key's decision.
WHY = {
    "D1-014": "buyer printed as 'Torvale Ingredients Belgium NV' (previous owner); the VAT number is ours, so station 4 recognises the company and nothing looks at the name",
    "D2-022": "poor scan with net amount and supplier VAT marked unsure; read correctly. The specialist posts it once a person has confirmed those fields, so the detour is short",
    "D2-033": "held for a parked invoice on the same PO, but that one bills line 20, which is locked; line 10, billed here, has its whole receipt free",
    "D4-006": "held for a parked invoice that already claims the rest of the order; the key posts it, but its author admits the order was over-billed (day-5 notes)",
    "D2-029": "EUR 3,460.00 on an item without receipt obligation; above EUR 3,000 Operations must confirm the delivery first",
    "D3-020": "sold by Northwind Deutschland, a group company; receipt and price are right, the path is not",
    "D3-022": "GBP 2,450.00 on an item without receipt obligation; above GBP 2,000 Operations must confirm the delivery first",
    "D3-030": "vendor V1305 is blocked for posting; the `vendors` table has no such field, so the core cannot know",
    "D3-036": "dated 2026-12-19, received 2026-12-09; no station looks at the date",
    "D1-003": "sheet 3 asks for approval; the specialist posts under the standing approval",
    "D2-019": "sheet 3 asks for approval; the specialist posts under the standing approval",
    "D3-003": "sheet 3 asks for approval; the specialist posts under the standing approval",
    "D4-003": "sheet 3 asks for approval; the specialist posts under the standing approval",
    "D4-017": "CHF 140.00 over the PO price goes to purchasing; the specialist posts inside the tolerance",
    "D4-007": "22,088 KG billed and received, 22,000 ordered: SPEC says used up; the specialist posts or asks about price",
    "D2-030": "a genuine new invoice (other date, amount and PO) carries the number of a paid one and is filed as already in SAP: it would not be paid until somebody looks",
    "D4-022": "a second bill for a posted invoice, under a new number; sheet F asks for a PO increase, and granting it pays twice. The sheet is still F, but the row now warns of the duplicate and names the earlier invoice",
    "D4-028": "the corrected copy is filed as a repeat of D2-038, which now waits on sheet 0 for its missing currency: neither copy is on its way to posting",
    "D4-034": "the corrected copy (now dated) is filed as a repeat of D3-044, which waits on sheet 3",
    "D1-016": "lines add up to 787.00, the net says 877.00; it has no PO, and SPEC compares lines with net only at the match (station 5)",
    "D4-033": "3 x 4,350.00 billed as 13,500.00; it has no PO, so no quantity or price is compared",
    "D3-014": "line of 1,000 x 9.45 billed as 9,540.00: B sends the 90.00 to purchasing, in practice the same desk the key names",
    "D2-032": "the order was taken by D1-014, which the key returns; buyer VAT number missing",
    "D2-037": "supplier VAT number missing; vendor found by its bank account; sheet 3",
    "D3-029": "buyer printed as the sister brand; no PO, so sheet 3",
    "D4-014": "old buyer name and no buyer VAT number; no PO, so sheet 3",
    "D3-017": "buyer VAT number of NL01 on a BE01 invoice: stopped on E, 'PO of another company'",
    "D3-044": "no invoice date printed; no PO, so sheet 3; nobody is told the date is missing",
    "D2-050": "group company invoice with a gap of USD 120.00: B",
    "D4-026": "group company invoice without PO: 3",
    "D4-045": "group company invoice without PO: 3",
    "D3-031": "vendor not set up for BE01; no PO, so sheet 3",
    "D3-018": "new bank account; no PO, so sheet 3 with 'bank account differs' shown",
    "D4-015": "new bank account; no PO, so sheet 3 with 'bank account differs' shown",
    "D4-040": "recognised by its bank account as V0618, the inactive double of V1184, so the bank check says 'match' and the warning is lost",
    "D3-034": "13 months old; no PO, so sheet 3; nobody is told the age",
    "D2-040": "for Northwind LLC (US); E because its PO is not in SAP",
    "D3-042": "for a South African sister company; no PO, so sheet 3",
    "D4-031": "for the Irish sister company; no PO, so sheet 3",
}
# Sheets of the first run of the prototype (before the final rules), only where they were different.
# FIRST_COUNTS is that run's own total per sheet; the script checks that undoing the moves gives it back.
FIRST_RUN = {("D2-022", "2026/0418"): "A", ("D2-033", "RG2026/10603"): "A", ("D2-038", "F-26-00731"): "A",
             ("D4-006", "VS/26/01931"): "A", ("D3-035", "5104388"): "F"}
FIRST_COUNTS = {"A": 30, "B": 7, "C": 2, "D": 3, "E": 5, "F": 10, "0": 40, "1": 79, "2": 17, "3": 40}
CREDIT_WHY = "credit note: parked by SPEC, never on A"


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def nfc(text):
    return unicodedata.normalize("NFC", text or "")


def dec(value):
    return None if value in (None, "") else D(str(value))


def ident(text):
    return re.sub(r"[\s.\-]", "", text or "").upper()


def same_vat(a, b):
    """Equal, or equal but for a two-letter country code in front of one of them."""
    a, b = ident(a), ident(b)
    return bool(a and b) and (a == b or any(x[:2].isalpha() and x[2:] == y for x, y in ((a, b), (b, a))))


def clean_ref(text):
    return re.sub(r"[\s\-./_\\]", "", text or "").upper().lstrip("0")


def clean_text(text):
    text = "".join(c for c in unicodedata.normalize("NFD", (text or "").lower()) if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


# ------------------------------------------------------------------------------------ second reading of SPEC 4 and 5
class Spec:
    """SPEC sections 4 and 5 on one list of facts, in order of arrival. Written from SPEC.md, without `core`."""

    LIVE = ("posted", "paid", "parked", "blocked")
    KEY_FIELDS = {"invoice_number", "invoice_date", "net_amount", "gross_amount", "currency", "po_numbers", "vendor_vat",
                  "vendor_iban", "lines"}
    CHARGE = re.compile(r"toeslag|zuschlag|surcharge|surtaxe|recargo", re.I)

    def __init__(self, tables, use_run=True, last_checks=True):
        self.use_run, self.last_checks = use_run, last_checks
        self.vendors, self.companies = tables["vendors"], tables["companies"]
        self.sap, self.items, self.seen = tables["sap_invoices"], defaultdict(list), []
        for row in tables["po_items"]:
            it = dict(po=row["po_number"], item=row["po_item"], vendor=row["vendor_id"], vendors={row["vendor_id"], row["invoicing_party_id"]},
                      company=row["company_code"], currency=row["currency"], text=row["item_text"],
                      limit=row["item_category"] == "limit", ordered=dec(row["net_value"]), price=dec(row["net_price"]),
                      qty=dec(row["quantity"]), gr=row["gr_required"], active=not (row["deleted"] or row["blocked"]),
                      rec=D(0), inv=D(0), recq=D(0), invq=D(0))
            for h in tables["po_history"]:
                if (h["po_number"], h["po_item"]) == (it["po"], it["item"]):
                    v, q = ("inv", "invq") if h["event"] == "IR" else ("rec", "recq")
                    it[v] += dec(h["value"])
                    it[q] += dec(h["quantity"]) or 0
            self.items[it["po"]].append(it)

    def vendor(self, f):
        """(vendor, how) by VAT, bank account, name, or the first word of the PO's vendor."""
        for how, test in (("vat", lambda v: same_vat(v["vat"], f["vat"])),
                          ("bank", lambda v: ident(f["bank"]) in {ident(b) for b in v["bank_accounts"]} - {""}),
                          ("name", lambda v: clean_text(f["name"]) in {clean_text(n) for n in [v["name"], *v["other_names"]]})):
            hits = [v for v in self.vendors if test(v)]
            if len(hits) == 1:
                return hits[0], how
        found = [p for p in f["pos"] if p in self.items]
        if len(found) == 1:
            v = next(v for v in self.vendors if v["vendor_id"] == self.items[found[0]][0]["vendor"])
            first, on_po = clean_text(f["name"]).split()[:1], clean_text(v["name"]).split()[:1]
            if first == on_po and first and len(first[0]) >= 4:
                return v, "po"
        return None, None

    def company(self, f):
        for test in (lambda c: same_vat(c["vat"], f["buyer_vat"]),
                     lambda c: clean_text(f["buyer"]) in {clean_text(n) for n in [c["name"], *c["other_names"]]}):
            hits = [c["company_code"] for c in self.companies if test(c)]
            if len(hits) == 1:
                return hits[0]
        return None

    @staticmethod
    def same_reference(ref, f, row):
        """Equal after cleaning, or equal but for an RE / CO prefix when the gross or the date agree too."""
        other = clean_ref(row["reference"])
        if other == ref:
            return True
        prefixed = any(a.startswith(p) and a[2:].lstrip("0") == b for p in ("RE", "CO") for a, b in ((other, ref), (ref, other)))
        return prefixed and len(ref) >= 4 and (dec(row["gross_amount"]) == f["gross"] or row["invoice_date"] == f["date"])

    def sheet(self, f, mail=None):
        vendor, how = self.vendor(f)
        vid = vendor and vendor["vendor_id"]
        sheet = self._sheet(f, vendor, how, vid, mail)
        if sheet not in "1" and f["number"]:
            self.seen.append(dict(vendor=vid, credit=f["credit"], ref=clean_ref(f["number"]), gross=f["gross"], date=f["date"], mail=mail))
        return sheet

    def _sheet(self, f, vendor, how, vid, mail):
        if not f["sure"]:
            return "0"
        if not f["invoice"]:
            return "1"
        net, ref = f["net"], clean_ref(f["number"])
        if not ref or net is None or (net <= 0 and not f["credit"]) or f["disagree"]:
            return "0"
        for row in self.sap:
            if row["status"] in self.LIVE and row["is_credit_note"] in (None, f["credit"]) and self.same_reference(ref, f, row) \
                    and (row["vendor_id"] == vid if vid else dec(row["gross_amount"]) == f["gross"]):
                return "2"
        if self.use_run and any(e["ref"] == ref and e["credit"] == f["credit"] and (
                e["vendor"] == vid if e["vendor"] and vid else e["gross"] == f["gross"]) for e in self.seen):
            return "2"
        if not f["pos"]:
            return "3"
        if not vendor:
            return "0"
        company = self.company(f)
        for p in f["pos"]:  # every printed PO must be valid
            its = self.items.get(p)
            if not its or vid not in its[0]["vendors"] or company not in (None, its[0]["company"]) or not any(i["active"] for i in its):
                return "E"
        every = [i for p in f["pos"] for i in self.items[p]]
        if any(i["item"] == l["pos"] and l["po"] in (None, i["po"]) and not i["active"] for i in every for l in f["lines"]):
            return "E"
        for l in f["lines"]:  # the text names only an inactive item
            its = [i for i in every if l["po"] in (None, i["po"])]
            named = [i for i in its if clean_text(i["text"]) == clean_text(l["text"]) != ""]
            if named and not any(i["active"] for i in named):
                return "E"
        if f["credit"] or len({i["currency"] for i in every}) > 1 or f["currency"] not in (None, every[0]["currency"]):
            return "0"
        active = [i for i in every if i["active"]]
        sheet, take = self.match(f, active)
        if sheet != "A":
            return sheet
        if self.last_checks and self.held(f, vendor, how, mail, active, take):
            return "0"
        if self.use_run:
            for i, value, qty in take:
                i["inv"] += value
                i["invq"] += qty or (value / i["price"] if i["price"] else 0)
        return "A"

    def held(self, f, vendor, how, mail, active, take):
        """The six last checks before sheet A."""
        vid, ref = vendor["vendor_id"], clean_ref(f["number"])
        if not f["currency"] or self.KEY_FIELDS & set(f["unsure"]):
            return True
        if how in ("name", "po") and f["vat"]:
            return True
        for row in self.sap:
            if row["status"] in self.LIVE and not row["is_credit_note"] and dec(row["gross_amount"]) == f["gross"] and (
                    row["vendor_id"] == vid and row["invoice_date"] == f["date"] or row["vendor_id"] != vid and clean_ref(row["reference"]) == ref):
                return True
        if self.use_run and any(e["mail"] != mail and not e["credit"] and (e["vendor"], e["date"], e["gross"]) == (vid, f["date"], f["gross"])
                                for e in self.seen):
            return True
        for p in f["pos"]:
            parked = sum((dec(x["net_amount"] or x["gross_amount"]) for x in self.sap
                          if x["status"] == "parked" and x["po_number"] == p and not x["is_credit_note"]), D(0))
            taken = sum((v for i, v, _ in take if i["po"] == p), D(0))
            if parked and taken and taken + parked > sum(i["avail"] for i in active if i["po"] == p) + CENT:
                return True
        return bool(f["bank"]) and ident(f["bank"]) not in {ident(b) for b in vendor["bank_accounts"]}

    def match(self, f, active):
        """(sheet, [(item, value taken, quantity taken)]) of stations 5 to 7."""
        net, lines = f["net"], [l for l in f["lines"] if l["amount"]]
        if lines and (abs(sum(l["amount"] for l in lines) - net) > CENT or all(l["amount"] < 0 for l in lines)):
            return "0", []
        if any(l["amount"] < 0 and (l["pos"] or l["kind"] in ("goods", "service")) for l in lines):
            return "0", []
        lines = [l for l in lines if l["amount"] > 0]
        tied = [(l, *self.pair(l, active)) for l in lines]
        carrier = lines and all(l["kind"] in ("freight", "surcharge") for l in lines)
        core = []
        for l, i, how in tied:
            own = how in ("price", "text") and not any(j is i and m is not l and m["kind"] not in ("freight", "surcharge") for m, j, _ in tied)
            if l["kind"] not in ("freight", "surcharge") or own or (l["kind"] == "freight" and carrier) or len(lines) == 1:
                core.append((l, i))
        charges = sum((l["amount"] for l in lines), D(0)) - sum((l["amount"] for l, _ in core), D(0))
        n_core = net - charges
        if core and all(i for _, i in core):
            basis = "item"
        elif len(active) == 1:
            basis, core = "single", [(l, active[0]) for l, _ in core]
        else:
            basis = "total"
        for i in active:
            i["room"] = max(i["ordered"] - i["inv"], D(0))
            i["rni"] = max(i["rec"] - i["inv"], D(0)) if i["gr"] else i["room"]
            i["avail"] = min(i["room"], i["rni"])
        if basis == "total":
            room, r, av = (sum(i[k] for i in active) for k in ("room", "rni", "avail"))
            u = sum((i["room"] - i["avail"] for i in active if i["gr"]), D(0))
            if room <= CENT:
                return "F", []
            if r <= CENT:
                return "D", []
            if n_core > r + CENT and u > CENT:
                return "C", []
            if n_core > av + CENT:
                return "B", []
            if abs(n_core - av) <= CENT and u <= CENT:
                return ("B", []) if charges > CENT else ("A", [(i, i["avail"], None) for i in active])
            return "0", []
        touched = list({id(i): i for _, i in core}.values()) or active
        need = {id(i): sum((l["amount"] for l, j in core if j is i), D(0)) if core else n_core for i in touched}
        iq, excess = {}, {}
        for i in touched:
            own = [l for l, j in core if j is i]
            goods = [l for l in own if l["kind"] not in ("freight", "surcharge")]
            iq[id(i)] = sum(l["qty"] for l in goods) if goods and all(l["qty"] for l in goods) else None
            excess[id(i)] = D(0)
            for l in own:
                price = l["price"] if l["price"] is not None else l["amount"] / l["qty"] if l["qty"] else None
                if price is not None and i["price"] is not None and price > i["price"]:
                    excess[id(i)] += (price - i["price"]) * (l["qty"] or 1)
        gr = [i for i in touched if i["gr"]]
        by_qty = bool(core) and all(not i["limit"] and i["qty"] is not None and i["price"] is not None and iq[id(i)] for i in touched)
        if by_qty:
            if any(iq[id(i)] > i["qty"] - i["invq"] or iq[id(i)] * i["price"] > i["room"] + CENT for i in touched):
                return "F", []
            free = {id(i): max(i["recq"] - i["invq"], D(0)) for i in gr}
            if any(free[id(i)] < iq[id(i)] for i in gr):
                return ("C" if sum(free.values()) else "D"), []
            gap = {k: need[k] - q for k, q in ((id(i), (iq[id(i)] * i["price"]).quantize(CENT)) for i in touched)}
        else:
            if any(i["room"] <= CENT and i["ordered"] for i in touched) or (
                    all(i["limit"] for i in touched) and n_core > sum(i["room"] for i in touched) + CENT):
                return "F", []
            short = [i for i in gr if i["rni"] + CENT < need[id(i)]]
            if short and sum(i["rni"] for i in gr) <= CENT:
                return "D", []
            if any(i["rni"] < i["room"] - CENT for i in short):
                return "C", []
            gap = {id(i): need[id(i)] - i["avail"] for i in touched}
        if sum((max(gap[k], excess[k], D(0)) for k in gap), D(0)) + charges > CENT:
            return "B", []
        return "A", [(i, need[id(i)], iq[id(i)] if by_qty else None) for i in touched]

    @staticmethod
    def pair(line, active):
        """(item, how): position, then unique price, then unique text; contradictions pair nothing."""
        active = [i for i in active if line["po"] in (None, i["po"])]
        at = [i for i in active if line["pos"] == i["item"]]
        price = [i for i in active if line["price"] is not None and line["price"] == i["price"]]
        text = [i for i in active if clean_text(line["text"]) == clean_text(i["text"])]
        price, text = (x[0] if len(x) == 1 else None for x in (price, text))
        if len(at) == 1:
            return (None, None) if price and price is text and price is not at[0] else (at[0], "position")
        if price and text and price is not text:
            return None, None
        return (price, "price") if price else (text, "text") if text else (None, None)


def facts_of_key(item, tables_pos):
    """What the document prints, from the key. Order numbers and positions inside a line text count, as in the reader."""
    f, also = item["fields"], item["fields_also_acceptable"]
    texts = " ".join(l["text"] for l in f["lines"] or [])
    pos = f["po_numbers"] or [p for p in re.findall(r"\b\d{10}\b", texts) if p in tables_pos]
    net = dec(f["net"])
    # An alternative value is a real difference between two files unless it is only the sign of a credit note or the
    # second bank account of the same page (both accounts on the vendor's record, D2-008 and D3-023).
    differ = [k for k in ("gross", "net", "invoice_number") if also.get(k) and item["kind"] == "invoice"]
    if also.get("bic") and also.get("iban"):
        differ.append("iban")
    lines = []
    for l in f["lines"] or []:
        printed = re.search(r"\(pos\. (\d+)\)", l["text"])
        lines.append(dict(text=l["text"], qty=dec(l["quantity"]), price=dec(l["unit_price"]), amount=dec(l["amount"]),
                          pos=printed.group(1) if printed else f["po_line"], po=None,
                          kind="surcharge" if Spec.CHARGE.search(l["text"]) else "goods"))
    return dict(invoice=True, sure=True, credit=item["kind"] == "credit_note", number=f["invoice_number"], net=net,
                gross=dec(f["gross"]), currency=f["currency"], vat=f["supplier_vat"], bank=f["iban"],
                name=f["supplier_name"], buyer=f["buyer_name"], buyer_vat=f["buyer_vat"], pos=pos, lines=lines,
                disagree=differ, date=f["invoice_date"], unsure=[])


def facts_of_reader(i):
    net = dec(i["net_amount"])
    if net is None and i["gross_amount"] is not None and i["tax_amount"] is not None:
        net = dec(i["gross_amount"]) - dec(i["tax_amount"])
    return dict(invoice=i["doc_type"] in ("invoice", "credit_note"), credit=i["doc_type"] == "credit_note",
                sure=i["doc_type"] != "unreadable" and i["doc_type_confidence"] >= 0.9, number=i["invoice_number"],
                net=net, gross=dec(i["gross_amount"]), currency=i["currency"], vat=i["vendor_vat"], bank=i["vendor_iban"],
                name=i["vendor_name"], buyer=i["buyer_name"], buyer_vat=i["buyer_vat"], date=i["invoice_date"], unsure=i["unsure_fields"],
                pos=list(dict.fromkeys(i["po_numbers"] + [l["po_number"] for l in i["lines"] or [] if l["po_number"]])),
                lines=[dict(text=l["text"], qty=dec(l["quantity"]), price=dec(l["unit_price"]), amount=dec(l["amount"]),
                            pos=l["po_item"], po=l["po_number"], kind=l["kind"]) for l in i["lines"] or []], disagree=i["conflicting_fields"])


def field_differences(key, reader, also):
    """Fields where the reader and the printed values differ (alternatives of the key count as equal)."""
    out = []
    for k, name in dict(number="invoice_number", net="net", gross="gross", currency="currency", vat="supplier_vat",
                        bank="iban", name="supplier_name", buyer="buyer_name", buyer_vat="buyer_vat").items():
        norm = (lambda x: x) if k in ("net", "gross") else ident
        ok = [key[k]] + [dec(a) if k in ("net", "gross") else a for a in also.get(name, [])]
        if norm(reader[k]) not in [norm(a) for a in ok]:
            out.append((k, key[k], reader[k]))
    if sorted(key["pos"]) != sorted(reader["pos"]):
        out.append(("po_numbers", key["pos"], reader["pos"]))
    a, b = ([(l["qty"], l["price"], l["amount"]) for l in x["lines"]] for x in (key, reader))
    if a != b and "lines" not in also:
        out.append(("lines", a, b))
    return out


def wanted(outcome, case, primary):
    """(sheets, rule left out, reason) of one outcome of the key."""
    if primary and case in CASE_RULE:
        rule, reason = CASE_RULE[case]
        return "", rule, reason
    sheets, rule, reasons = "", None, []
    for code in outcome["reason_codes"] or [""]:
        s, r, why = ACTION_SHEETS[(outcome["action"], code)]
        sheets, rule = sheets + s, rule or r
        reasons.append(why)
    return sheets, rule, "; ".join(reasons)


def outcome_name(o):
    return " ".join([o["action"], *o["reason_codes"]])


# ---------------------------------------------------------------------------------------------------------- the join
def build(lab):
    tables = {n: load(HERE / "tables" / f"{n}.json")
              for n in ("invoices", "po_items", "po_history", "sap_invoices", "vendors", "companies")}
    results = load(HERE / "out" / "results.json")
    read = {i["doc_id"]: i for i in tables["invoices"]}
    known_pos = {p["po_number"] for p in tables["po_items"]}
    cases, by_mail = {}, defaultdict(list)
    for day in DAYS:
        for line in (lab / "maker" / day / "key.jsonl").read_text(encoding="utf-8").splitlines():
            if line.strip():
                cases[json.loads(line)["case_id"]] = json.loads(line)
        for c in load(lab / "maker" / day / "idmap.json")["cases"]:
            by_mail[c["message_id_header"]].append(c["case_id"])

    rows = []
    for r in results:
        owners = by_mail.get(r["email_id"], [])
        case = next((c for c in owners if cases[c]["sim_date"] == r["received_at"][:10]), None)
        row = dict(r=r, case=case, item=None, doc=None, read=read[r["doc_id"]])
        if case:
            name = nfc(r["file_name"])
            items = [i for i in cases[case]["items"] if name in map(nfc, i["doc_refs"])]
            if r["doc_type"] in ("invoice", "credit_note") or len(items) == 1:
                row["item"] = next((i for i in items if len(items) == 1
                                    or clean_ref(i["fields"]["invoice_number"]) == clean_ref(r["invoice_number"])), None)
            if not row["item"]:
                row["doc"] = next((d for d in cases[case]["documents"] if nfc(d["doc_ref"]) == name), None)
        rows.append(row)

    order = sorted(rows, key=lambda x: (x["r"]["received_at"], x["r"]["doc_id"]))
    for name, use_run, last, source in (("spec", True, True, "key"), ("spec_alone", False, True, "key"), ("spec_reader", True, True, "reader"),
                                        ("spec_unchecked", True, False, "reader")):
        engine = Spec(tables, use_run, last)
        for row in order:
            if source == "key" and row["item"]:
                f = facts_of_key(row["item"], known_pos)
            else:
                f = facts_of_reader(row["read"])
            row[name] = engine.sheet(f, row["r"]["email_id"])

    for row in rows:
        row["before"] = FIRST_RUN.get((row["case"], row["r"]["invoice_number"]), row["r"]["sheet"])
        r, item, doc = row["r"], row["item"], row["doc"]
        if not item and doc and doc["label"] == "Other company's invoice":
            item = dict(kind="invoice", outcome=doc["outcome"], outcome_also_acceptable=[])
        row["kind"] = "invoice" if item else "document" if doc else "extra"
        if row["kind"] == "invoice":
            o = item["outcome"]
            row["key"], row["posts"] = outcome_name(o), o["action"] == "propose_post"
            sheets, row["rule"], row["reason"] = wanted(o, row["case"], True)
            also = [wanted(a, row["case"], False) for a in item["outcome_also_acceptable"]]
            row["also_posts"] = any(a["action"] == "propose_post" for a in item["outcome_also_acceptable"])
            # A decision the prototype cannot take has no sheet; a post always means A.
            row["direct"] = set(sheets) | ({"A"} if row["posts"] else set())
            row["direct_also"] = row["direct"] | {s for a in also for s in a[0]}
            row["fair"] = row["direct_also"] | ({row["spec"]} if row["rule"] else set())
            taken = bool(r["evidence"].get("taken_by_earlier"))
            row["group"] = "consumption" if taken else "left_out" if row["rule"] else "covered"
        elif row["kind"] == "document":
            action = doc["outcome"]["action"] if doc["outcome"] else "backup"
            row["key"], row["posts"], row["rule"], row["also_posts"] = f"{doc['label']}: {action}", False, None, False
            row["direct"] = set(DOCUMENT_SHEETS[action])
            row["direct_also"] = row["fair"] = row["direct"] | {
                s for a in doc["outcome_also_acceptable"] for s in DOCUMENT_SHEETS[a["action"]]}
            row["group"] = "covered"
    return tables, rows, cases, by_mail


# -------------------------------------------------------------------------------------------------------- the report
def pct(part, whole):
    return f"{part} of {whole} ({100 * part / whole:.1f} %)" if whole else "0 of 0"


def money(rows):
    total = defaultdict(D)
    for x in rows:
        total[x["r"]["currency"] or "no currency"] += dec(x["r"]["net_amount"])
    return ", ".join(f"{c} {v:,.2f}" for c, v in sorted(total.items()))


def left_out_rules(rows, tables, lab):
    """Each left-out rule run on the sheet-A rows, from the lab's World: what it would stop, right or wrong."""
    world = load(lab / "world" / "world.json")
    vendor = {v["vendor_id"]: v for v in world["vendors"]}
    names = {c["company_code"]: c["name"] for c in tables["companies"]}
    gr = {(p["po_number"], p["po_item"]): p for p in tables["po_items"]}
    limit = {"EUR": 3000, "USD": 4000, "GBP": 2000, "CHF": 4500}  # design.json, R58

    def touched(x):
        return [gr[(i["po_number"], i["po_item"])] for i in x["r"]["evidence"]["items"]]

    tests = {
        "two-way limit": lambda x: any(not p["gr_required"] for p in touched(x))
        and dec(x["r"]["net_amount"]) > limit.get(touched(x)[0]["currency"], 10 ** 9),
        "buyer name or VAT": lambda x: ident(x["read"]["buyer_name"]) != ident(names[touched(x)[0]["company_code"]])
        or not x["read"]["buyer_vat"],
        "vendor blocked for posting": lambda x: vendor[x["r"]["vendor_id"]]["blocked_for_posting"],
        "intercompany": lambda x: vendor[x["r"]["vendor_id"]]["intercompany"],
        "invoice date in the future": lambda x: (x["r"]["invoice_date"] or "") > x["r"]["received_at"][:10],
    }

    return {n: [x for x in rows if x["r"]["sheet"] == "A" and t(x)] for n, t in tests.items()}


def changes(w, table, rows, joined):
    """Section 0: the final rules against the first run of the prototype."""
    moved = [x for x in rows if x["before"] != x["r"]["sheet"]]
    assert len(moved) == len(FIRST_RUN)
    assert Counter(x["before"] for x in rows) == FIRST_COUNTS, "FIRST_RUN does not give back the first run"
    w("## 0. What changed since the first version of this check\n")
    w(f"The rules were changed and the prototype run again. {len(moved)} of {len(rows)} documents moved.\n")

    def agrees(x):
        if x["r"]["sheet"] in x["direct_also"]:
            return "yes"
        return "no, the key posts it" + (" (the key is doubtful here)" if x["case"] == "D4-006" else " once a person has confirmed the reading" if x["case"] == "D2-022" else "")

    table(["case", "invoice", "net", "was", "is", "reason", "key", "does the key agree with the move?"],
          [[x["case"], x["r"]["invoice_number"], f"{x['r']['currency'] or '(none)'} {dec(x['r']['net_amount']):,.2f}", x["before"], x["r"]["sheet"],
            x["r"]["reason_code"], x["key"], agrees(x)] for x in moved])
    left = [x for x in moved if x["before"] == "A"]
    saved, cost = [x for x in left if not x["posts"]], [x for x in left if x["posts"]]
    before, after = (sum(s(x) in x["direct_also"] for x in joined) for s in (lambda x: x["before"], lambda x: x["r"]["sheet"]))
    a_before, a_after = ([x for x in joined if s(x) == "A"] for s in (lambda x: x["before"], lambda x: x["r"]["sheet"]))
    table(["", "first run", "now"], [
        ["rows that agree (accepted), same mapping for both", pct(before, len(joined)), pct(after, len(joined))],
        ["documents on sheet A", len(a_before), len(a_after)],
        ["of those, the key would not post", *(pct(sum(not x["posts"] for x in a), len(a)) for a in (a_before, a_after))],
        ["documents the key posts that are on sheet A", *(pct(sum(x["posts"] for x in a), sum(x["posts"] for x in joined if x["kind"] == "invoice")) for a in (a_before, a_after))]])
    w(f"- **Saved:** {len(saved)} wrong document taken off sheet A ({', '.join(x['case'] for x in saved)}, no currency printed), and D3-035 is now stopped as already in SAP instead of by luck.")
    w(f"- **Cost:** {len(cost)} documents the key posts now wait on sheet 0 ({', '.join(x['case'] for x in cost)}), worth {money(cost)} net. "
      "D2-022 is a fair price: the specialist confirms that scan too. D4-006 is arguably right to wait. D2-033 is a plain false alarm.")
    w("- **Sheet A lost more good documents than bad ones.** Of the new checks only the currency one stopped a wrong document in this lab. "
      "The others guard against cases this lab does not have on sheet A.\n")


def weak_points(w, table, tables, rows, inv):
    """The new checks one by one, and the two documents asked about."""
    w("### The last checks before sheet A, one by one\n")
    held = [x for x in inv if x["spec_unchecked"] == "A" and x["r"]["sheet"] == "0"]
    group = defaultdict(list)
    for x in held:
        group[x["r"]["reason_code"]].append(x)
    names = {"missing_fields": "no currency printed", "unsure_reading": "key field marked unsure", "vendor_unknown": "supplier not confirmed",
             "possible_duplicate": "possible duplicate", "parked_on_order": "parked invoice claims the order", "bank_account_differs": "bank account not on record"}
    table(["check", "held back", "rightly (key does not post)", "needlessly (key posts)"],
          [[n, len(group[c]), ", ".join(x["case"] for x in group[c] if not x["posts"]), ", ".join(x["case"] for x in group[c] if x["posts"])] for c, n in names.items()])
    assert set(group) <= set(names)
    w("\"Held back\" = the document would be on A without the last checks. The bank account check already existed in the first version.\n")
    one = {c: next(x for x in inv if x["case"] == c and x["item"]) for c in ("D3-035", "D4-022", "D2-038", "D4-028", "D2-033")}
    w("### Two documents checked again\n")
    x = one["D3-035"]
    assert (x["r"]["sheet"], x["r"]["reason_code"], x["spec_alone"]) == ("2", "already_in_sap", "2")
    found = x["r"]["evidence"]["sap_documents"][0]
    w(f"- **D3-035 is fixed.** {x['r']['invoice_number']} (DKK {dec(x['r']['net_amount']):,.2f}) is on sheet 2, matched to the {found['status']} document of {found['payment_date']} through the CO prefix. "
      "Judged alone, without the rest of the run, it is also 2, so it no longer depends on D3-004. One gap in the row: the sentence and the evidence do not show SAP's own number CO5104388, only the supplier's, so a clerk who searches SAP for 5104388 finds the returned row first.")
    assert "CO5104388" not in json.dumps(x["r"], ensure_ascii=False)
    x = one["D4-022"]
    twins = x["r"]["evidence"]["possible_duplicates"]
    assert x["r"]["sheet"] == "F" and len(twins) == 1 and twins[0]["reference"] in x["r"]["reason_text"]
    assert dec(twins[0]["gross_amount"]) == dec(x["r"]["gross_amount"])
    warned = [y["case"] for y in rows if y["r"]["evidence"].get("possible_duplicates")]
    w(f"- **D4-022 is now visible.** {x['r']['invoice_number']} stays on F (its order is used up), but the row names the earlier invoice {twins[0]['reference']} ({twins[0]['status']}, same date, "
      f"same gross {x['r']['currency']} {dec(twins[0]['gross_amount']):,.2f}). The sentence the clerk reads: \"{x['r']['reason_text']}\" "
      f"It still counts as a disagreement below, because the key sends it to a person or stops it as a duplicate, and 'who acts' on F is the requester or buyer, not AP. Rows with this warning in the whole run: {len(warned)} ({', '.join(warned)}), so it raised no false alarm.\n")
    assert warned == ["D4-022"]
    w("### What got worse, or stays open\n")
    first, second = one["D2-038"], one["D4-028"]
    assert (first["r"]["sheet"], second["r"]["sheet"], second["r"]["evidence"]["first_sheet"]) == ("0", "2", "0")
    w(f"- **A corrected invoice is now stuck.** {first['r']['invoice_number']} came without a currency (D2-038, now rightly on 0) and again corrected (D4-028). The corrected one is on sheet 2 as a repeat of the first. "
      "Before, one copy was on A; now none is. If the clerk returns the first and drops the second as a repeat, the carrier is not paid. D3-044 and D4-034 are the same pattern.")
    x = one["D2-033"]
    active = [i for i in tables["po_items"] if i["po_number"] == x["r"]["po_numbers"][0]]
    locked = [i for i in active if i["blocked"]]
    parked = x["r"]["evidence"]["parked_on_po"]
    assert len(locked) == 1 and dec(parked["total"]) == dec(locked[0]["net_value"])
    w(f"- **A false alarm by the parked check.** D2-033 (EUR {dec(x['r']['net_amount']):,.2f}) waits because of a parked invoice of EUR {dec(parked['total']):,.2f}, which is exactly the value of line {locked[0]['po_item']}, a locked line this invoice does not bill. The check compares whole orders because the parked row names no line.")
    po = "4500033250"
    billed = sum(dec(i["r"]["net_amount"]) for i in inv if i["r"]["sheet"] == "A" and i["r"]["po_numbers"] == [po])
    ordered = sum(dec(i["net_value"]) for i in tables["po_items"] if i["po_number"] == po)
    waiting = sum(dec(i["gross_amount"]) for i in tables["sap_invoices"] if i["po_number"] == po and i["status"] == "parked")
    assert billed + waiting <= ordered
    w(f"- **Closed:** PO {po} is no longer over-claimed: EUR {billed:,.2f} on A plus EUR {waiting:,.2f} parked, against an order of EUR {ordered:,.2f}.\n")


def report(tables, rows, cases, by_mail, lab):
    inv = [x for x in rows if x["kind"] == "invoice"]
    docs = [x for x in rows if x["kind"] == "document"]
    extra = [x for x in rows if x["kind"] == "extra"]
    joined = inv + docs
    keyed_items = sum(len(c["items"]) for c in cases.values())
    keyed_docs = sum(d["role"] != "same_as" for c in cases.values() for d in c["documents"])
    have = {x["case"] for x in rows}
    lost = sorted(c for c in cases if c not in have)
    items_joined = [x for x in inv if x["item"]]
    assert len({id(x["item"]) for x in items_joined}) == len(items_joined), "one key invoice joined twice"
    assert all(x["case"] for x in rows), "a row without a case"
    missing = [(c, i["fields"]["invoice_number"]) for c, k in cases.items() for i in k["items"]
               if not any(x["item"] is i for x in items_joined)]

    strict = [x for x in joined if x["r"]["sheet"] in x["direct"]]
    ok = [x for x in joined if x["r"]["sheet"] in x["direct_also"]]
    fair = [x for x in joined if x["r"]["sheet"] in x["fair"]]
    off = [x for x in joined if x["r"]["sheet"] not in x["direct_also"]]
    for x in off:
        assert x["kind"] == "invoice", (x["case"], "a document that is not an invoice disagrees")
        x["why"] = WHY.get(x["case"]) or (CREDIT_WHY if x["rule"] == "credit note matching" else None)
        assert x["why"], (x["case"], x["key"], x["r"]["sheet"], "no explanation written")
    assert not set(WHY) - {x["case"] for x in off}, "an explanation for a case that agrees"
    a_rows = [x for x in rows if x["r"]["sheet"] == "A"]
    a_bad = [x for x in a_rows if x["kind"] != "invoice" or not x["posts"]]
    spec_off = [x for x in items_joined if x["spec"] != x["r"]["sheet"]]
    not_spec = [x for x in items_joined if x["spec_reader"] != x["r"]["sheet"]]

    def cls(x):
        if x["spec_reader"] != "A":
            return "a"
        if x["r"]["evidence"].get("taken_by_earlier"):
            return "c"
        return "b" if x["rule"] else "d"

    kinds = Counter(cls(x) for x in a_bad)
    out = []
    w = out.append

    def table(head, body):
        w("| " + " | ".join(head) + " |")
        w("|" + "---|" * len(head))
        for b in body:
            w("| " + " | ".join(str(v) for v in b) + " |")
        w("")

    w("# Cross-check: the prototype's sheets against the lab's answer key\n")
    good_a = sum(x["posts"] for x in a_rows)
    w(f"- **What was compared:** where the prototype put {len(joined)} documents from {len(have)} invented emails, against an older answer key written the way a senior accounts-payable specialist would decide.")
    w(f"- **Headline:** the prototype agrees on {pct(len(ok), len(joined))}; on invoices and credit notes alone, {pct(sum(x['r']['sheet'] in x['direct_also'] for x in inv), len(inv))}. Of {len(a_rows)} documents on sheet A (ready to post), the key would post {good_a} and not {len(a_rows) - good_a}; "
      f"{'all ' + str(len(a_rows) - good_a) + ' need a rule the prototype leaves out on purpose' if kinds['b'] == len(a_bad) else 'see section 4'}.")
    w("- **What the numbers cannot show:** how it will do on real mail and real SAP. The mail is invented and clean, SAP is invented, the cases were picked to be hard, and one family of models wrote and read the mail.\n")
    w("Written by `demo/lab/crosscheck.py`; every count is computed by that script. Input: `out/results.json`, "
      "`tables/`, and the key of the five lab days. The mapping between the two vocabularies, one reason per row, is at the top of the script "
      "(`ACTION_SHEETS`, `CASE_RULE`, `DOCUMENT_SHEETS`).\n")
    changes(w, table, rows, joined)
    w("## 1. What could be joined\n")
    table(["", "count"], [
        ["emails in the key", len(cases)], ["emails with at least one row", len(have)],
        ["rows of the prototype", len(rows)],
        ["rows joined to an invoice or credit note of the key", len(items_joined)],
        ["rows joined to an invoice for another group company (the key has a document, no fields)", len(inv) - len(items_joined)],
        ["rows joined to a document that is not an invoice", len(docs)],
        ["**rows joined**", f"**{len(joined)}**"], ["rows the key does not list", len(extra)],
        ["invoices and credit notes in the key", keyed_items], ["of those, without a row", len(missing)],
        ["documents in the key (a PDF and its XML count once)", keyed_docs]])
    w(f"- **Not in the prototype's output:** {', '.join(lost)}. Each shares its Message-ID with another email of the key "
      f"({'; '.join(' = '.join(v) for v in by_mail.values() if len(v) > 1)}); the reader reads such an email once, and its rows "
      "carry the arrival time of one of the two. The key asks for exactly that (link to the first case), so nothing is lost. "
      f"Invoice without a row for this reason: {', '.join(f'{n} ({c})' for c, n in missing) or 'none'}.")
    w(f"- **Rows the key does not list:** all {len(extra)} are the text of an email whose attachments are the listed documents. "
      f"They went to sheet 1 ({sum(x['r']['sheet'] == '1' for x in extra)}) and sheet 0 ({sum(x['r']['sheet'] == '0' for x in extra)}). "
      "They are left out of the agreement figures.\n")
    assert all(x["r"]["file_name"] == "__body__" for x in extra)

    w("## 2. Agreement\n")
    w("Three readings of \"agrees\", from hard to lenient:\n")
    w("- **first choice**: the sheet carries out the key's own decision;")
    w("- **accepted**: or one of the alternatives the key accepts;")
    w("- **own rules**: or, where the key decides by a rule the prototype leaves out, the sheet is the one SPEC gives for the printed facts. "
      "This says the prototype does what it was told, not that a specialist would do the same; for those rows it is high by construction unless the core has a fault.\n")
    names = {"covered": "the seven questions cover it", "left_out": "the key uses a rule the prototype leaves out",
             "consumption": "an earlier document of the run took from the PO"}
    body = [["**all joined rows**", len(joined), pct(len(strict), len(joined)), pct(len(ok), len(joined)), pct(len(fair), len(joined))]]
    for label, part in [("invoices and credit notes", inv), ("other documents", docs)] + [
            (names[g] + (" (invoices only)" if inv_only else ""), [x for x in joined if x["group"] == g and (not inv_only or x["kind"] == "invoice")])
            for g, inv_only in (("covered", False), ("covered", True), ("left_out", False), ("consumption", False))]:
        body.append([label, len(part), *(pct(sum(x["r"]["sheet"] in x[k] for x in part), len(part)) for k in ("direct", "direct_also", "fair"))])
    table(["", "rows", "first choice", "accepted", "own rules"], body)
    moved = [x for x in items_joined if x["group"] == "consumption" and x["spec_alone"] != x["spec"]]
    w(f"The three groups do not overlap; a row touched by consumption is counted only there. Of its "
      f"{sum(x['group'] == 'consumption' for x in inv)} rows the consumption changes the sheet of {len(moved)}: "
      + "; ".join(f"{x['case']} ({x['r']['invoice_number']}) is {x['r']['sheet']}, alone it would be {x['spec_alone']}" for x in moved) + ".\n")
    w("The high figure for other documents is easy to get: any mail that is not an invoice belongs on sheet 1, whatever the key does with it next.\n")

    w("## 3. Key decision against prototype sheet\n")
    w("Invoices and credit notes:\n")
    cross = defaultdict(Counter)
    for x in inv:
        cross[x["key"]][x["r"]["sheet"]] += 1
    table(["key decision", *SHEETS, "all"], [[k, *(c[s] or "" for s in SHEETS), sum(c.values())]
          for k, c in sorted(cross.items(), key=lambda kc: -sum(kc[1].values()))]
          + [["**all**", *(sum(c[s] for c in cross.values()) or "" for s in SHEETS), len(inv)]])
    w("Other documents:\n")
    cross = defaultdict(Counter)
    for x in docs:
        cross[x["key"]][x["r"]["sheet"]] += 1
    table(["key label and decision", "0", "1", "all"], [[k, c["0"] or "", c["1"] or "", sum(c.values())]
          for k, c in sorted(cross.items(), key=lambda kc: -sum(kc[1].values()))])
    act = [x for x in docs if x["r"]["sheet"] == "1" and x["doc"]["outcome"] and x["doc"]["outcome"]["action"] in
           ("door2", "review_desk", "bank_change_to_vendor_master", "report_phishing", "statement_answer")]
    w(f"Counted as agreement, but worth knowing: in {len(act)} of the sheet-1 rows the key wants somebody to act "
      f"({', '.join(f'{n} {a}' for a, n in Counter(x['doc']['outcome']['action'] for x in act).most_common())}). Sheet 1 says only \"not an invoice\".\n")

    w("## 4. Sheet A: every document the key would not post\n")
    w(f"{len(a_rows)} documents are on sheet A. The key posts {len(a_rows) - len(a_bad)} of them and would not post **{len(a_bad)}** "
      f"({100 * len(a_bad) / len(a_rows):.1f} %), worth {money(a_bad)} net.\n")
    table(["class", "count"], [["(a) prototype wrong under its own SPEC", kinds["a"]], ["(b) the key uses a rule out of scope", kinds["b"]],
                               ["(c) consumption across days", kinds["c"]], ["(d) the key is doubtful", kinds["d"]]])
    table(["case", "invoice", "net", "class", "key", "rule left out", "why it reached A"],
          [[x["case"], x["r"]["invoice_number"], f"{x['r']['currency'] or '(none)'} {dec(x['r']['net_amount']):,.2f}", cls(x), x["key"], x["rule"], x["why"]] for x in a_bad])
    w(f"**Class (a) is {'empty' if not kinds['a'] else 'NOT empty'}.** How that was tested: the script holds a second, independent version of SPEC sections 4 and 5 "
      "and runs it twice on the SAP tables: on the values as read (which carry the reader's doubts) and on the values the key says are printed. "
      f"It gives the prototype's sheet for {pct(len(items_joined) - len(not_spec), len(items_joined))} invoices and credit notes on the values as read and for "
      f"{pct(len(items_joined) - len(spec_off), len(items_joined))} on the printed values; and A for {sum(x['spec_reader'] == 'A' for x in a_rows)} of the {len(a_rows)} on sheet A. "
      "It ignores units of measure and tells a surcharge line by its words, so it is a check on the result, not on every clause. "
      "It was rewritten for the final SPEC and matched on its first run (three small rules added to both later changed nothing), but its author had already seen the results.\n")
    if spec_off:
        table(["case", "invoice", "prototype", "second version on the printed values"], [[x["case"], x["r"]["invoice_number"], x["r"]["sheet"], x["spec"]] for x in spec_off])
    weak_points(w, table, tables, rows, inv)
    w("### What each left-out rule would have stopped on sheet A\n")
    w("Each rule was run on the sheet-A rows with the lab's master data. \"Needlessly\" = the key posts that document.\n")
    stops = left_out_rules(rows, tables, lab)
    body = []
    for n, hit in sorted(stops.items(), key=lambda kv: (-sum(not x["posts"] for x in kv[1]), len(kv[1]))):
        good, bad = [x for x in hit if not x["posts"]], [x for x in hit if x["posts"]]
        body.append([n, len(good), ", ".join(x["case"] for x in good), len(bad), ", ".join(sorted({x["case"] for x in bad})), money(good) if good else ""])
    table(["rule", "stopped rightly", "cases", "stopped needlessly", "cases", "net kept off A"], body)
    caught = {id(x) for hit in stops.values() for x in hit}
    w(f"Together they stop {sum(id(x) in caught for x in a_bad)} of the {len(a_bad)}. "
      "Tolerance and standing approval are missing from this list because they work the other way: they would bring more documents to posting (section 5).\n")

    w("## 5. Every other disagreement\n")
    rest = [x for x in off if x["r"]["sheet"] != "A"]
    assert len([x for x in off if x["r"]["sheet"] == "A"]) == len(a_bad) - sum(x["also_posts"] for x in a_bad)
    good = [x for x in rest if x["r"]["sheet"] in x["fair"]]
    w(f"{len(rest)} rows outside sheet A do not carry out the key's decision or an accepted alternative. {len(good)} of them come from a rule the prototype leaves out, and are where SPEC puts them. The other {len(rest) - len(good)} are good invoices held back by the prototype's own new checks.\n")
    held = [x for x in rest if x["posts"]]
    w(f"The key posts {len(held)} of them ({', '.join(x['case'] for x in held)}); the other {len(rest) - len(held)} it does not post either, so nothing is posted wrongly from the sheet itself, but the row asks for the wrong next step. D4-022 on F could end in paying twice if the PO were simply increased; its row now warns against that.\n")
    by_rule = defaultdict(list)
    for x in rest:
        by_rule[x["rule"] or "held back by the new last checks"].append(x)
    for rule, xs in sorted(by_rule.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        w(f"**{rule}** ({len(xs)})\n")
        if rule == "credit note matching":
            w(f"- {CREDIT_WHY}. " + ", ".join(f"{x['case']} -> {x['r']['sheet']}" for x in xs))
        else:
            for x in xs:
                w(f"- {x['case']} {x['r']['invoice_number']}: sheet {x['r']['sheet']}, key `{x['key']}`. {x['why'][0].upper() + x['why'][1:]}.")
        w("")
    late = [x for x in inv if x["r"]["sheet"] in x["direct_also"] and x["r"]["sheet"] not in x["direct"]]
    w(f"A further {len(late)} invoices match only an alternative the key accepts, not its first choice: "
      + ", ".join(f"{x['case']} ({x['r']['sheet']}, key `{x['key']}`)" for x in late) + ".\n")

    w("## 6. Reading errors\n")
    diffs = []
    for x in items_joined:
        d = field_differences(facts_of_key(x["item"], {q["po_number"] for q in tables["po_items"]}), facts_of_reader(x["read"]), x["item"]["fields_also_acceptable"])
        diffs += [(x, *one) for one in d]
    changed = [x for x in items_joined if x["spec"] != x["spec_reader"]]
    real = [d for d in diffs if not (d[1] == "bank" and d[2] is None)]
    w(f"The fields the stations use were compared with the printed values for {len(items_joined)} invoices and credit notes "
      f"(number, amounts, currency, VAT numbers, bank account, names, PO numbers, line quantities, prices and amounts).\n")
    w(f"- Differences: {len(diffs)}. {len(diffs) - len(real)} are account numbers of suppliers without an IBAN, which the key does not record and the reader reads as printed.")
    w(f"- Other differences: {len(real)}" + (": " + "; ".join(f"{x['case']} {k}: printed {a}, read {b}" for x, k, a, b in real) if real else "") + ".")
    w(f"- The second version of the stations was run once on the printed values and once on the read values. Sheets that change: **{len(changed)}**"
      + (" (" + "; ".join(f"{x['case']}: {x['spec']} with the printed values, {x['spec_reader']} as read" for x in changed) + ")" if changed else "") + ".")
    if changed:
        w("  " + " ".join(f"{x['case']}: the reader gave the document type with confidence {x['read']['doc_type_confidence']}, under the 0.90 limit; "
                          "its type and fields are right." for x in changed if x["read"]["doc_type_confidence"] < 0.9)
          + " " + " ".join(f"{x['case']}: the reader marked {', '.join(x['read']['unsure_fields'])} as unsure; the values are right."
                           for x in changed if x["r"]["reason_code"] == "unsure_reading"))
    w(f"- Prototype against the second version on the same read values: {len(not_spec)} different.\n")

    w("## 7. What this check cannot show\n")
    for line in (
        "The emails are invented and clean. Real scans, layouts and mail chains are harder; the reading figures will be lower.",
        "SAP is invented and small. Units, partial reversals, limit items and several receipts per line hardly occur, so those clauses of SPEC are nearly untested here.",
        "One family of models wrote the mail, wrote the key and read the mail. Shared blind spots do not show.",
        "The reader's rules were adjusted after looking at these same emails (`reader/EVAL.md`), so its result is optimistic.",
        "The mix of cases was chosen to be difficult. The share of wrong rows on sheet A is not a forecast for the real mailbox.",
        "The mapping between the two vocabularies is a judgement. It is written out in the script so it can be disputed row by row.",
        "The key itself is unsure in many cases; its author lists them in the day notes.",
    ):
        w("- " + line)
    text = "\n".join(out) + "\n"
    (HERE / "CROSSCHECK.md").write_text(text, encoding="utf-8", newline="\n")
    print(text)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--lab", type=Path, default=Path.home() / "Documents" / "pp1_lab")
    lab = ap.parse_args().lab
    report(*build(lab), lab)
