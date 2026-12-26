"""The synthetic backlog: valid, exact in its volumes, repeatable, and with facts that really say what is planted.

    python -m unittest tests.test_synthetic

The checks recompute each planted answer from the written files with small functions of their own. They do not use the
classifier (core/) nor anything the generator remembers beyond answer.json.
"""
import json
import re
import tempfile
import unittest
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from itertools import chain
from pathlib import Path
from types import SimpleNamespace

from contracts.validate import validate_table
from demo.synthetic.make_synthetic import CLASS_SHAPES, OTHER_SHAPES, main

TABLES = ("invoices", "po_items", "po_history", "sap_invoices", "vendors", "companies")
COUNTS = {"A": 166, "B": 35, "C": 47, "D": 743, "E": 158, "F": 562, "0": 124, "1": 220, "2": 90, "3": 160}
CENT, ZERO = Decimal("0.01"), Decimal(0)
KEY_FIELDS = {"invoice_number", "invoice_date", "net_amount", "gross_amount", "currency", "po_numbers", "vendor_vat",
              "vendor_iban", "lines"}
SAME_UNIT = {code: name for name, codes in {"piece": "EA PC PCE ST C62 H87", "kilo": "KG KGM"}.items()
             for code in codes.split()}
LAST_CHECKS = ("missing_fields", "unsure_reading", "vendor_unknown", "possible_duplicate", "parked_on_order",
               "bank_account_differs")
WEIGHED = (*LAST_CHECKS, "lines_not_matched")
HOLDS = {"posted", "paid", "parked", "blocked"}


def load(folder, name):
    return json.loads((Path(folder) / f"{name}.json").read_text(encoding="utf-8"))


def ref(text):
    return re.sub(r"[\s\-./\\_]", "", text.upper()).lstrip("0")


def code(text):
    return re.sub(r"[\s\-.]", "", text.upper())


def unit(text):
    return SAME_UNIT.get((text or "").upper(), (text or "").upper())


def asked(line):
    """The unit price of a line: printed, or what amount and quantity give."""
    if line["unit_price"] is not None:
        return Decimal(line["unit_price"])
    return Decimal(line["amount"]) / Decimal(line["quantity"]) if line["quantity"] and line["amount"] else None


def positive(value):
    return max(value, ZERO)


class Facts:
    """What the tables say about one document, added up without any help."""

    def __init__(self, folder):
        self.t = {n: load(folder, n) for n in TABLES}
        self.answer = {a["doc_id"]: a for a in load(folder, "answer")}
        self.items = defaultdict(list)
        for row in self.t["po_items"]:
            self.items[row["po_number"]].append(row)
        self.sums = defaultdict(Decimal)
        for h in self.t["po_history"]:
            side = "inv" if h["event"] == "IR" else "rec"
            self.sums[h["po_number"], h["po_item"], side, "v"] += Decimal(h["value"])
            self.sums[h["po_number"], h["po_item"], side, "q"] += Decimal(h["quantity"] or 0)
        self.sap = defaultdict(list)
        for row in self.t["sap_invoices"]:
            self.sap[ref(row["reference"])].append(row)
        self.look()

    def docs(self, *sheets):
        return [(d, self.answer[d["doc_id"]]) for d in self.t["invoices"] if self.answer[d["doc_id"]]["sheet"] in sheets]

    @staticmethod
    def net(doc):
        if doc["net_amount"] is not None:
            return Decimal(doc["net_amount"])
        return Decimal(doc["gross_amount"]) - Decimal(doc["tax_amount"])

    def numbers(self, doc):
        """Every PO number on the paper, as stored in SAP when it exists: (existing, missing)."""
        seen = [re.sub(r"\s", "", n) for n in doc["po_numbers"] + [l["po_number"] for l in doc["lines"] if l["po_number"]]]
        seen = list(dict.fromkeys(n if n in self.items else n.lstrip("0") for n in seen))
        return [n for n in seen if n in self.items], [n for n in seen if n not in self.items]

    def printed(self, doc):
        return self.numbers(doc)[0]

    def valid_pos(self, doc, ans):
        vendor = ans["vendor_id"]
        return [n for n in self.printed(doc)
                if vendor is None or vendor in (self.items[n][0]["vendor_id"], self.items[n][0]["invoicing_party_id"])]

    def active(self, numbers):
        return [i for n in numbers for i in self.items[n] if not i["deleted"] and not i["blocked"]]

    def room(self, item):
        return positive(Decimal(item["net_value"]) - self.sums[item["po_number"], item["po_item"], "inv", "v"])

    def waiting(self, item):
        """Received and not yet invoiced, in value."""
        key = item["po_number"], item["po_item"]
        return positive(self.sums[(*key, "rec", "v")] - self.sums[(*key, "inv", "v")]) if item["gr_required"] else self.room(item)

    def adds_up(self, doc):
        return abs(sum(Decimal(l["amount"]) for l in doc["lines"] if l["amount"]) - self.net(doc)) <= CENT

    def read_lines(self, doc, active):
        """Steps 1 to 3 of the match: (basis, paired_by, {item index: core lines}, core amount, charges by kind)."""
        net, lines = self.net(doc), [l for l in doc["lines"] if l["amount"] is not None]
        assert not lines or self.adds_up(doc), doc["doc_id"]
        assert not any(Decimal(l["amount"]) < 0 and (l["quantity"] or l["po_item"]) for l in lines), "a return line"
        lines = [l for l in lines if Decimal(l["amount"]) >= 0]  # what is left out is a discount
        usable = bool(lines)
        charges = {"freight": ZERO, "surcharge": ZERO}
        if not usable:
            return ("single_item", None, {0: []}, net, charges) if len(active) == 1 else ("total", None, None, net, charges)
        plain = lambda text: " ".join(re.findall(r"\w+", (text or "").lower()))
        spots, named = [], []  # the item each line is paired with; the items its price or text names
        for line in lines:
            near = [n for n, i in enumerate(active) if line["po_number"] in (None, i["po_number"])]
            by_text = [n for n in near if plain(line["text"]) == plain(active[n]["item_text"])]
            ways = {
                "position": [n for n in near if line["po_item"] == active[n]["po_item"]],
                "price": [n for n in near if asked(line) is not None and active[n]["net_price"]
                          and asked(line) == Decimal(active[n]["net_price"])
                          and unit(line["unit"]) in ("", unit(active[n]["unit"]))],
                "text": by_text}
            if len(ways["price"]) == 1 and ways["price"] == by_text != ways["position"] and ways["position"]:
                ways = {}
            elif len(ways["price"]) == 1 and by_text and ways["price"][0] not in by_text:
                ways["price"] = ways["text"] = []
            named.append({f[0] for w, f in ways.items() if w != "position" and len(f) == 1})
            spots.append(next(((w, f[0]) for w, f in ways.items() if len(f) == 1), (None, None)))
        taken = {n for l, (_, n) in zip(lines, spots) if l["kind"] not in charges and n is not None}
        carrier = doc["freight"] == "carrier_invoice" or all(l["kind"] in charges for l in lines)
        paired, used = defaultdict(list), set()
        for line, (way, n), names in zip(lines, spots, named):
            own_item = n in names and n not in taken
            if line["kind"] in charges and not own_item and not (
                    carrier if line["kind"] == "freight" else len(lines) == 1):
                charges[line["kind"]] += Decimal(line["amount"])
                continue
            used.add(way)
            paired[n].append(line)
        core = [l for g in paired.values() for l in g]
        if not core:
            return "single_item", None, {0: []}, net - sum(charges.values()), charges
        rest = sum(Decimal(l["amount"]) for l in core)
        if None not in used:
            return "item", next(w for w in ("text", "price", "position") if w in used), dict(paired), rest, charges
        return ("single_item", None, {0: core}, rest, charges) if len(active) == 1 else ("total", None, None, rest, charges)

    def match(self, doc, ans):
        active = self.active(self.valid_pos(doc, ans))
        basis, paired_by, paired, core, charges = self.read_lines(doc, active)
        v = SimpleNamespace(basis=basis, paired_by=paired_by, core=core, charges=charges, net=self.net(doc), billed=None)
        v.items = active if paired is None else [active[n] for n in sorted(paired)]
        v.need = v.dearer = None
        if paired is not None:
            groups = [paired[n] for n in sorted(paired)]
            v.need = [sum(Decimal(l["amount"]) for l in g) if g else core for g in groups]
            counted = [[l for l in g if l["kind"] not in charges] for g in groups]
            if all(g and all(l["quantity"] for l in g) for g in counted) and all(
                    i["item_category"] != "limit" and all(unit(l["unit"]) in ("", unit(i["unit"])) for l in g)
                    for i, g in zip(v.items, groups)):
                v.billed = [sum(Decimal(l["quantity"]) for l in g) for g in counted]
            # what the printed unit prices ask above the order; None when a dearer line has no quantity
            v.dearer = []
            for item, group in zip(v.items, groups):
                above = [(asked(l) - Decimal(item["net_price"]), l["quantity"]) for l in group
                         if asked(l) is not None and item["net_price"] and unit(l["unit"]) in ("", unit(item["unit"]))
                         and asked(l) > Decimal(item["net_price"])]
                v.dearer.append(None if any(q is None for _, q in above) else sum(p * Decimal(q) for p, q in above))
        return v

    def look(self):
        """Judge the documents in order of arrival; one planted on A takes what it bills out of the PO."""
        self.view, self.takers = {}, defaultdict(list)
        self.taken = defaultdict(Decimal)
        for doc in sorted(self.t["invoices"], key=lambda d: (d["received_at"], d["doc_id"])):
            ans = self.answer[doc["doc_id"]]
            if ans["reason_code"] == "missing_fields" and ans["shape"] != "no_currency" or not (
                    ans["vendor_id"] or ans["sheet"] in "ABCDF"):
                continue
            if ans["sheet"] not in "ABCDF" and ans["reason_code"] not in WEIGHED:
                continue
            v = self.view[doc["doc_id"]] = self.match(doc, ans)
            v.rooms, v.waiting = [self.room(i) for i in v.items], [self.waiting(i) for i in v.items]
            v.available = [min(a, b) for a, b in zip(v.rooms, v.waiting)]
            v.open = [self.open_quantity(i) if v.billed else None for i in v.items]
            v.pieces = [self.waiting_quantity(i) for i in v.items]
            v.free = [Decimal(i["net_value"]) == 0 for i in v.items]
            v.on_order = {n: [(self.room(i), self.waiting(i)) for i in self.active([n])]
                          for n in {i["po_number"] for i in v.items}}
            v.taken = sum(self.taken[i["po_number"], i["po_item"]] for i in v.items)
            if ans["sheet"] != "A":
                continue
            for number in {i["po_number"] for i in v.items}:
                self.takers[number].append(doc["doc_id"])
            left = v.net
            for n, item in enumerate(v.items):
                part = min(left, v.available[n]) if v.basis == "total" else v.need[n]
                left -= part
                price, key = Decimal(item["net_price"] or 0), (item["po_number"], item["po_item"])
                self.sums[(*key, "inv", "v")] += part
                self.sums[(*key, "inv", "q")] += v.billed[n] if v.billed else part / price if price else 0
                self.taken[key] += part

    def open_quantity(self, item):
        return Decimal(item["quantity"]) - self.sums[item["po_number"], item["po_item"], "inv", "q"]

    def waiting_quantity(self, item):
        key = item["po_number"], item["po_item"]
        return positive(self.sums[(*key, "rec", "q")] - self.sums[(*key, "inv", "q")])


class Synthetic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temp.name)
        for name, args in (("one", []), ("two", []), ("other", ["--seed", "8"]), ("small", ["--scale", "0.05"])):
            assert main(["--out", str(cls.folder / name), *args]) == 0
        cls.sets = {n: Facts(cls.folder / n) for n in ("one", "other", "small")}

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def each(self, *sheets):
        for name, facts in self.sets.items():
            for doc, ans in facts.docs(*sheets):
                self.where = f"set {name}: {ans}"
                yield facts, doc, ans

    where = ""

    def _formatMessage(self, msg, standardMsg):
        """Every failure names the document, its shape and its traits."""
        return f"{super()._formatMessage(msg, standardMsg)}\n{self.where}"

    # ---- form ----------------------------------------------------------------------------------------------------
    def test_tables_validate(self):
        for name in ("one", "small"):
            for table in TABLES:
                self.assertEqual(validate_table(table, load(self.folder / name, table)), [], (name, table))

    def test_planted_counts(self):
        facts = self.sets["one"]
        rows = list(facts.answer.values())
        self.assertEqual(Counter(a["sheet"] for a in rows), COUNTS)
        self.assertEqual(sum(COUNTS[c] for c in "ABCDEF"), 1711)
        shapes = Counter((a["sheet"], a["shape"]) for a in rows)
        self.assertEqual(shapes, {(s, k): n for t in (CLASS_SHAPES, OTHER_SHAPES) for s, v in t.items() for k, n in v.items()})
        self.assertEqual(set(facts.answer), {d["doc_id"] for d in facts.t["invoices"]})

    def test_same_seed_same_bytes(self):
        for path in sorted((self.folder / "one").rglob("*.json")):
            twin = self.folder / "two" / path.relative_to(self.folder / "one")
            self.assertEqual(path.read_bytes(), twin.read_bytes(), path.name)
        self.assertNotEqual((self.folder / "one/invoices.json").read_bytes(), (self.folder / "other/invoices.json").read_bytes())

    def test_one_vendor_company_currency_per_po(self):
        for facts in self.sets.values():
            for number, items in facts.items.items():
                self.assertEqual(len({(i["vendor_id"], i["company_code"], i["currency"]) for i in items}), 1, number)
                self.assertFalse(re.search(r"\s|^0", number))
            keys = {(i["po_number"], i["po_item"]) for i in facts.t["po_items"]}
            self.assertTrue(all((h["po_number"], h["po_item"]) in keys for h in facts.t["po_history"]))

    def test_dates(self):
        as_of = date.fromisoformat(load(self.folder / "one", "config")["as_of"])
        ages = defaultdict(list)
        for doc, ans in self.sets["one"].docs(*COUNTS):
            age = (as_of - date.fromisoformat(doc["received_at"][:10])).days
            self.assertTrue(0 <= age <= 90, (doc["doc_id"], age))
            ages[ans["sheet"]].append(age)
        middle = {s: sorted(v)[len(v) // 2] for s, v in ages.items()}
        self.assertGreater(min(middle["D"], middle["F"]), max(1.5 * middle["A"], middle["B"], middle["C"]))
        for table, fields in (("po_history", ["posting_date"]), ("sap_invoices", ["posting_date", "payment_date"])):
            for row in self.sets["one"].t[table]:
                for field in fields:
                    self.assertLessEqual(row[field] or "", as_of.isoformat())

    # ---- the supplier and stations 1 to 4 ------------------------------------------------------------------------
    def test_vendor_is_found_as_planted(self):
        for facts, doc, ans in self.each(*(s for s in COUNTS if s != "1")):
            if doc["doc_type"] == "unreadable":
                continue
            def ids(test):
                return [v["vendor_id"] for v in facts.t["vendors"] if test(v)]
            by_vat = ids(lambda v: doc["vendor_vat"] and v["vat"] and code(v["vat"]) == code(doc["vendor_vat"]))
            by_bank = ids(lambda v: doc["vendor_iban"] and code(doc["vendor_iban"]) in map(code, v["bank_accounts"]))
            how = ans["vendor_found_by"]
            if how == "vat":
                self.assertEqual(by_vat, [ans["vendor_id"]])
                continue
            self.assertNotEqual(len(by_vat), 1)
            if how == "bank_account":
                self.assertEqual(by_bank, [ans["vendor_id"]])
                continue
            self.assertEqual(by_bank, [])
            first = doc["vendor_name"].split()[0].lower()
            if how is None:
                self.assertFalse(any(n.lower().startswith(first) for v in facts.t["vendors"]
                                     for n in [v["name"], *v["other_names"]]))
            elif how == "po":
                self.assertEqual(len(facts.printed(doc)), 1)
                self.assertEqual(facts.items[facts.printed(doc)[0]][0]["vendor_name"].split()[0].lower(), first)

    def test_bank_account_check(self):
        for facts, doc, ans in self.each(*COUNTS):
            record = next((v["bank_accounts"] for v in facts.t["vendors"] if v["vendor_id"] == ans["vendor_id"]), None)
            printed, check = code(doc["vendor_iban"] or ""), ans["bank_account_check"]
            self.assertEqual(check is None, record is None)
            if check in ("match", "differs"):
                self.assertTrue(printed and record)
                self.assertEqual(any(printed in code(known) and len(printed) >= 8 for known in record), check == "match")
            elif check == "not_printed":
                self.assertFalse(printed)
            elif check == "no_record":
                self.assertTrue(printed and not record)
        checks = Counter((a["sheet"], a["bank_account_check"]) for a in self.sets["one"].answer.values())
        for sheet in "0BCDEF23":
            self.assertGreater(checks[sheet, "differs"], 0, sheet)
        self.assertGreater(sum(n for (_, c), n in checks.items() if c == "no_record"), 0)

    def test_sheets_0_and_1(self):
        for facts, doc, ans in self.each("0"):
            if ans["reason_code"] == "unreadable":
                self.assertEqual(doc["doc_type"], "unreadable")
            elif ans["reason_code"] == "unsure_type":
                self.assertLess(doc["doc_type_confidence"], 0.9)
            elif ans["reason_code"] == "missing_fields" and ans["shape"] != "no_currency":
                missing = doc["invoice_number"] is None or (doc["net_amount"] is None and doc["tax_amount"] is None)
                self.assertTrue(missing or Decimal(doc["net_amount"]) <= 0 or not facts.adds_up(doc))
                if ans["shape"] in ("lines_do_not_add_up", "negative_line_and_wrong_sum"):  # judged late, so it must come past station 4
                    self.assertTrue(facts.active(facts.valid_pos(doc, ans)) and not facts.adds_up(doc))
            elif ans["reason_code"] == "vendor_unknown":
                self.assertTrue(doc["po_numbers"])
                self.assertEqual(ans["vendor_id"] is None, ans["shape"] != "look_alike_vat")
            elif doc["doc_id"] in facts.view:
                pass  # ready, or not matched: see the tests of stations 5 to 7
            elif ans["reason_code"] == "files_disagree":
                self.assertTrue(doc["conflicting_fields"] and doc["invoice_number"] and facts.net(doc) > 0)
            else:  # it must have come past station 4
                currencies = {i["currency"] for i in facts.active(facts.valid_pos(doc, ans))}
                self.assertTrue(currencies)
                if ans["reason_code"] == "credit_note":
                    back = [l for l in doc["lines"] if l["amount"] and Decimal(l["amount"]) < 0
                            and (l["quantity"] or l["po_item"])]
                    self.assertTrue(doc["doc_type"] == "credit_note" or back and facts.adds_up(doc))
                else:
                    self.assertNotEqual(currencies, {doc["currency"]})
        for _, doc, _ in self.each("1"):
            self.assertNotIn(doc["doc_type"], ("invoice", "credit_note", "unreadable"))
            self.assertGreaterEqual(doc["doc_type_confidence"], 0.9)

    @staticmethod
    def same_number(number, doc, row):
        """Equal once cleaned, or equal but for a prefix RE or CO and then also in gross or date."""
        stored = ref(row["reference"])
        if stored == number:
            return True
        bare = lambda text: text[2:].lstrip("0") if text[:2] in ("RE", "CO") else None
        return len(number) >= 4 and (bare(stored) == number or bare(number) == stored) and (
            row["gross_amount"] == doc["gross_amount"] or row["invoice_date"] == doc["invoice_date"])

    def test_only_sheet_2_is_already_known(self):
        for facts in self.sets.values():
            seen = []
            for doc in sorted(facts.t["invoices"], key=lambda d: (d["received_at"], d["doc_id"])):
                ans = facts.answer[doc["doc_id"]]
                if ans["sheet"] == "1" or ans["shape"] != "no_currency" and ans["reason_code"] in (
                        "unreadable", "unsure_type", "missing_fields", "files_disagree"):
                    if doc["invoice_number"]:  # an earlier copy counts wherever it landed
                        seen.append((doc["doc_type"], ref(doc["invoice_number"]), ans["vendor_id"], doc["gross_amount"]))
                    continue
                self.assertGreaterEqual(doc["doc_type_confidence"], 0.9)
                self.assertEqual(doc["conflicting_fields"], [])
                number, credit = ref(doc["invoice_number"]), doc["doc_type"] == "credit_note"
                self.assertTrue(credit or facts.net(doc) > 0, doc["doc_id"])
                rows = [r for r in facts.t["sap_invoices"] if r["status"] in HOLDS and r["is_credit_note"] in (credit, None)
                        and self.same_number(number, doc, r)]
                if ans["vendor_id"]:
                    in_sap = any(r["vendor_id"] == ans["vendor_id"] for r in rows)
                else:
                    in_sap = any(r["gross_amount"] == doc["gross_amount"] for r in rows)
                same = [o for o in seen if o[:2] == (doc["doc_type"], number)
                        and (o[2] == ans["vendor_id"] if o[2] and ans["vendor_id"] else o[3] == doc["gross_amount"])]
                expected = "already_in_sap" if in_sap else "repeated_in_batch" if same else None
                self.assertEqual(ans["reason_code"] if ans["sheet"] == "2" else None, expected, (doc["doc_id"], ans))
                seen.append((doc["doc_type"], number, ans["vendor_id"], doc["gross_amount"]))

    def test_sheets_3_and_e_and_the_way_past_them(self):
        for _, doc, _ in self.each("3"):
            self.assertEqual(doc["po_numbers"], [])
        for facts, doc, ans in self.each("A", "B", "C", "D", "E", "F"):
            (found, missing), reason = facts.numbers(doc), ans["reason_code"]
            self.assertTrue(doc["po_numbers"] and ans["vendor_id"])
            self.assertEqual(bool(missing), reason == "po_not_found")
            if missing:
                continue
            mine = facts.valid_pos(doc, ans)
            self.assertEqual(mine != found, reason == "po_other_vendor")
            if mine != found:
                continue
            buyers = [c["company_code"] for c in facts.t["companies"]
                      if (doc["buyer_vat"] == c["vat"] if doc["buyer_vat"] else doc["buyer_name"] == c["name"])]
            here = [n for n in mine if not buyers or facts.items[n][0]["company_code"] == buyers[0]]
            self.assertEqual(here != mine, reason == "po_other_company")
            if here != mine:
                continue
            empty = [n for n in here if not facts.active([n])]
            alive = {i["po_item"] for i in facts.active(here)}
            dead = {i["po_item"] for n in here for i in facts.items[n]} - alive
            printed_dead = dead & {l["po_item"] for l in doc["lines"] if l["po_number"] in (None, *here)}
            if reason == "po_deleted_or_blocked":
                self.assertTrue(empty or printed_dead)
            else:
                self.assertFalse(printed_dead or empty)
                self.assertLessEqual({doc["currency"]} - {None}, {facts.items[n][0]["currency"] for n in mine})

    # ---- stations 5 to 7 -----------------------------------------------------------------------------------------
    def looked(self, *sheets):
        for facts, doc, ans in self.each(*sheets):
            yield facts.view[doc["doc_id"]], ans

    def test_lines_are_paired_as_planted(self):
        for v, ans in chain(self.looked("A", "B", "C", "D", "F"), self.ready_but()):
            self.assertEqual((v.basis, v.paired_by), (ans["match_basis"], ans["paired_by"]))
        shapes = Counter((a["sheet"], a["paired_by"]) for a in self.sets["one"].answer.values())
        for sheet in "ABCDF":
            for way in ("position", "price", "text"):
                self.assertGreater(shapes[sheet, way], 0, (sheet, way))

    def ready_but(self):
        """Documents that pass all seven questions and are kept off sheet A by one of the last checks."""
        rows = [(v, a) for facts in self.sets.values() for k, v in facts.view.items() for a in [facts.answer[k]]
                if a["reason_code"] in LAST_CHECKS]
        self.assertTrue(rows)
        for v, ans in rows:
            self.where = str(ans)
            self.assertFalse(self.no_room(v))
            yield v, ans

    def test_traps_are_really_there(self):
        """Shapes whose point is easy to lose without changing the answer."""
        for facts, doc, ans in self.each("A", "B", "C", "D", "F"):
            v, lines = facts.view[doc["doc_id"]], doc["lines"]
            prices = {Decimal(i["net_price"]) for i in v.items if i["net_price"]}
            if ans["shape"] == "price_and_text_disagree":
                self.assertTrue(all(Decimal(l["unit_price"]) in prices for l in lines if l["amount"]))
            elif ans["shape"] == "text_differs_in_punctuation":
                self.assertFalse({l["text"].upper() for l in lines} & {i["item_text"].upper() for i in v.items})
            elif ans["shape"] == "dear_line_beside_a_cheap_line":
                self.assertLessEqual(v.net, sum(q * Decimal(i["net_price"]) for q, i in zip(v.billed, v.items)))
            elif ans["shape"] == "cheap_goods_do_not_pay_freight":
                self.assertLessEqual(v.net, sum(q * Decimal(i["net_price"]) for q, i in zip(v.billed, v.items)))
            elif ans["shape"] == "negative_line":
                self.assertTrue(any(Decimal(l["amount"]) < 0 for l in lines if l["amount"]))
                if ans["sheet"] == "B":
                    self.assertLess(v.net, sum(v.available))
            elif ans["shape"].startswith("discount"):
                self.assertLess(v.net, v.core)
                self.assertTrue(ans["sheet"] == "A" or v.net <= sum(v.available) + CENT)
            elif ans["shape"] == "position_contradicted":
                self.assertTrue(all(l["po_item"] and l["unit_price"] for l in lines if l["amount"]))
            elif ans["shape"].startswith("dear_price"):
                self.assertTrue(v.billed is None and v.core <= sum(v.available) and max(prices))

    @staticmethod
    def no_room(v):
        """The ways station 5 can say no."""
        if v.billed:
            return any(want > have or want * Decimal(i["net_price"]) > room + CENT
                       for want, have, i, room in zip(v.billed, v.open, v.items, v.rooms))
        if v.basis == "total":
            return sum(v.rooms) <= CENT
        return (any(room <= CENT and not free for room, free in zip(v.rooms, v.free))
                or all(i["item_category"] == "limit" for i in v.items) and v.core > sum(v.rooms) + CENT)

    @staticmethod
    def gap(v, more=0):
        """What is billed above what can be, item by item. `more`: value given back to a single touched item."""
        charges = sum(v.charges.values())
        if v.basis == "total":
            everything = sum(v.available) + more
            return v.net - everything if v.core > everything + CENT else charges
        if v.billed:
            over = [max(need - (q * Decimal(i["net_price"])).quantize(CENT), dear)
                    for need, q, i, dear in zip(v.need, v.billed, v.items, v.dearer)]
        else:
            over = [max(need - have - more, dear or ZERO) for need, have, dear in zip(v.need, v.available, v.dearer)]
        return sum(map(positive, over)) + charges

    @staticmethod
    def matched(v):
        """On totals, the lines matter not only when exactly everything available is billed and nothing is missing."""
        open_ = sum(r - a for i, r, a in zip(v.items, v.rooms, v.available) if i["gr_required"])
        return v.basis != "total" or v.core > sum(v.available) + CENT or (
            abs(v.core - sum(v.available)) <= CENT and open_ <= CENT)

    @staticmethod
    def lacking(v):
        """The touched items that wait for a receipt."""
        if v.billed:
            return [i for i, want, have in zip(v.items, v.billed, v.pieces) if i["gr_required"] and have < want]
        if v.basis == "total":
            return [i for i, room, have in zip(v.items, v.rooms, v.available) if i["gr_required"] and room > have + CENT]
        return [i for i, need, have in zip(v.items, v.need, v.waiting) if i["gr_required"] and have + CENT < need]

    def test_f_has_no_room(self):
        lost_to_an_earlier_one = 0
        for v, ans in self.looked("F"):
            if self.no_room(v):
                continue
            # room is left, but only the money an earlier invoice of this run took makes the difference
            lost_to_an_earlier_one += 1
            self.assertEqual(len(v.items), 1)
            self.assertGreater(v.taken, 0)
            self.assertGreater(self.gap(v), CENT)
            self.assertLessEqual(self.gap(v, v.taken), CENT)
            self.assertGreaterEqual(v.waiting[0], v.rooms[0] - CENT)
        self.assertGreater(lost_to_an_earlier_one, 0)

    def test_a_b_c_d_have_room(self):
        for v, _ in self.looked("A", "B", "C", "D"):
            self.assertFalse(self.no_room(v))

    def test_d_has_nothing_received(self):
        for v, _ in self.looked("D"):
            self.assertTrue(all(i["gr_required"] for i in v.items) and self.lacking(v))
            self.assertLessEqual(sum(v.pieces if v.billed else v.waiting), 0 if v.billed else CENT)

    def test_c_has_part_received(self):
        for v, _ in self.looked("C"):
            self.assertTrue(self.lacking(v))
            self.assertGreater(sum(v.pieces if v.billed else v.waiting), 0 if v.billed else CENT)
            if v.basis == "total":
                self.assertGreater(v.core, sum(v.waiting) + CENT)
            elif not v.billed:
                rooms = {(i["po_number"], i["po_item"]): (w, r) for i, w, r in zip(v.items, v.waiting, v.rooms)}
                self.assertTrue(any(rooms[i["po_number"], i["po_item"]][0] < rooms[i["po_number"], i["po_item"]][1] - CENT
                                    for i in self.lacking(v)))

    def test_a_and_b_are_received_and_only_b_has_a_gap(self):
        for v, ans in chain(self.looked("A", "B"), self.ready_but()):
            self.assertTrue(self.matched(v))
            if v.billed or (v.basis == "total" and v.core <= sum(v.waiting) + CENT):
                self.assertEqual(self.lacking(v), [])
            elif v.basis == "total":
                self.assertLessEqual(sum(v.rooms) - sum(v.available), CENT)
            else:  # what is short is short for good: all that was ordered is received
                for room, have, need in zip(v.rooms, v.waiting, v.need):
                    self.assertTrue(have + CENT >= need or have >= room - CENT)
            unknown_size = bool(not v.billed and v.dearer and None in v.dearer)
            if ans["sheet"] in "A0":
                self.assertFalse(unknown_size)
                self.assertLessEqual(self.gap(v), CENT)
                self.assertLessEqual(sum(v.charges.values()), CENT)
                continue
            self.assertTrue(unknown_size or self.gap(v) > CENT and self.gap(v, v.taken) > CENT)
            sums = {"freight_lines": v.charges["freight"], "surcharge_lines": v.charges["surcharge"],
                    "freight_and_surcharge_lines": sum(v.charges.values())}
            explained = next((k for k, x in sums.items() if x and abs(x - self.gap(v)) <= CENT), "unexplained")
            self.assertEqual(ans["gap_explained_by"], explained)

    def test_lines_not_matched(self):
        for facts in self.sets.values():
            for key, v in facts.view.items():
                if facts.answer[key]["reason_code"] == "lines_not_matched":
                    self.where = str(facts.answer[key])
                    self.assertFalse(self.matched(v) or self.no_room(v))
                    self.assertGreater(sum(v.waiting), CENT)
                    self.assertLessEqual(v.core, sum(v.waiting) + CENT)

    @staticmethod
    def claimed(facts, v):
        """True when a PO cannot carry this document and the invoices parked on it."""
        for number in {i["po_number"] for i in v.items}:
            parked = [Decimal(r["net_amount"]) for r in facts.t["sap_invoices"]
                      if r["status"] == "parked" and r["po_number"] == number]
            here = [n for n, i in enumerate(v.items) if i["po_number"] == number]
            takes = sum(v.need[n] for n in here) if v.need else v.core
            everything = sum(min(facts_room, wait) for facts_room, wait in v.on_order[number])
            if parked and takes + sum(parked) > everything + CENT:
                return True
        return False

    def test_last_checks_before_a(self):
        """Every document that is ready fails exactly the check it was planted for, and sheet A fails none."""
        for facts in self.sets.values():
            earlier = []
            for doc in sorted(facts.t["invoices"], key=lambda d: (d["received_at"], d["doc_id"])):
                ans = facts.answer[doc["doc_id"]]
                self.where = str(ans)
                same = (ans["vendor_id"], doc["invoice_date"], doc["gross_amount"])
                number = ref(doc["invoice_number"] or "")
                if ans["sheet"] == "A" or ans["reason_code"] in LAST_CHECKS and doc["doc_id"] in facts.view:
                    twins = [r for r in facts.t["sap_invoices"] if r["status"] in HOLDS and not r["is_credit_note"]
                             and (r["vendor_id"], r["invoice_date"], r["gross_amount"]) == same
                             and ref(r["reference"]) != number]
                    twins += [e for e in earlier if e[:3] == same and e[3] != number and e[4] != doc["email_id"]]
                    twins += [r for r in facts.sap[number] if r["status"] in HOLDS and r["vendor_id"] != same[0]
                              and r["gross_amount"] == same[2]]
                    v = facts.view[doc["doc_id"]]
                    keys = KEY_FIELDS | ({"tax_amount"} if doc["net_amount"] is None else set())
                    record = next(r["vat"] for r in facts.t["vendors"] if r["vendor_id"] == ans["vendor_id"])
                    weak = ans["vendor_found_by"] in ("name", "po") and doc["vendor_vat"]
                    checks = [("missing_fields", doc["currency"] is None),
                              ("unsure_reading", bool(keys & set(doc["unsure_fields"]))),
                              ("vendor_unknown", bool(weak and code(doc["vendor_vat"]) != code(record or ""))),
                              ("possible_duplicate", bool(twins)),
                              ("parked_on_order", self.claimed(facts, v)),
                              ("bank_account_differs", ans["bank_account_check"] in ("differs", "no_record"))]
                    self.assertEqual(ans["reason_code"], next((reason for reason, holds in checks if holds), "ready"))
                earlier.append((*same, number, doc["email_id"]))

    def test_who_name(self):
        for facts, doc, ans in self.each(*COUNTS):
            if ans["sheet"] in "CD":
                item = self.lacking(facts.view[doc["doc_id"]])[0]
                self.assertEqual(ans["who_name"], item["requisitioner"] or item["plant"])
            elif ans["sheet"] in "BFE" and ans["reason_code"] != "po_not_found":
                people = {(i["requisitioner"], i["purchasing_group"]) for n in facts.printed(doc)
                          for i in facts.items[n] if ans["sheet"] == "E" or n in facts.valid_pos(doc, ans)}
                self.assertEqual(len({p[0] for p in people} if ans["sheet"] == "E" else people), 1)
                person, group = people.pop()
                self.assertEqual(ans["who_name"], {"B": group, "F": person or group, "E": person}[ans["sheet"]])
            else:
                self.assertIsNone(ans["who_name"])

    def test_only_competing_invoices_share_a_po_with_an_a(self):
        for facts, doc, ans in self.each("A", "B", "C", "D", "F"):
            takers = {t for i in facts.view[doc["doc_id"]].items for t in facts.takers[i["po_number"]]}
            if ans["shape"] == "competing_for_one_receipt":
                self.assertTrue(takers)
            else:
                self.assertLessEqual(takers, {doc["doc_id"]})


if __name__ == "__main__":
    unittest.main()
