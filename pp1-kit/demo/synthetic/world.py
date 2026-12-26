"""The invented SAP behind the synthetic backlog: companies, vendors, purchase orders, history, invoice register.

Nothing here is real. Bank accounts carry the check digits 00 and VAT numbers start with 00, so neither can belong
to anybody. This module does not know the classifier; it only stores facts and keeps them consistent.
"""
import random
import re
import unicodedata
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

AS_OF = date(2026, 12, 21)
CENT = Decimal("0.01")


def money(value):
    return Decimal(value).quantize(CENT, ROUND_HALF_UP)


def txt(value):
    return None if value is None else format(value, "f")


def clean_reference(reference):
    return re.sub(r"[ \-./\\_]", "", reference.upper()).lstrip("0")


COMPANIES = [  # code, name, other names, country, VAT, currency, share of the volume
    ("1000", "Halvorn Alimentaria S.L.", ["Brisamar Ingredientes S.L."], "ES", "ESB00417733", "EUR", 26),
    ("2000", "Halvorn Zutaten GmbH", ["Tannfeld Aromen GmbH"], "DE", "DE001948277", "EUR", 22),
    ("3000", "Halvorn Ingredienten B.V.", [], "NL", "NL001733905B01", "EUR", 18),
    ("4000", "Halvorn Flavour Works Ltd", ["Old Quay Flavours Ltd"], "GB", "GB001552846", "GBP", 12),
    ("5000", "Halvorn Smag ApS", [], "DK", "DK00338127", "DKK", 9),
    ("6000", "Halvorn Smaki Sp. z o.o.", [], "PL", "PL0018840265", "PLN", 8),
    ("7000", "Halvorn Arômes SA", [], "CH", "CHE001664902", "CHF", 5),
]
PEOPLE = {
    "1000": ["Nerea Olmedilla", "Iker Zubialde", "Marta Quiroga", "Pau Ferrandis", "Lidia Encinar", "Hugo Baztán"],
    "2000": ["Anke Lührsen", "Jonas Pfeilsticker", "Svenja Drossel", "Till Hagenbuch", "Ruth Ackerknecht"],
    "3000": ["Femke Oosterling", "Joris Kaldenbach", "Maaike Tersteeg", "Bram Wolvekamp", "Sjoerd Hiemstra"],
    "4000": ["Imogen Thackwray", "Callum Braithwell", "Priya Nandakumar", "Owen Sedgemoor"],
    "5000": ["Astrid Kjeldgaard", "Mikkel Tofthøj", "Signe Ravnborg"],
    "6000": ["Kinga Wrzosek", "Tomasz Bielawny", "Ola Jarzębska"],
    "7000": ["Corentin Vuadens", "Seraina Caflisch"],
}
RATE = {"ES": 21, "DE": 19, "NL": 21, "GB": 20, "DK": 25, "PL": 23, "CH": 8}
CURRENCY_FACTOR = {"EUR": Decimal(1), "GBP": Decimal(1), "CHF": Decimal(1), "DKK": Decimal(7), "PLN": Decimal(4)}

FORMS = {"ES": ["S.L.", "S.A.", "SL"], "DE": ["GmbH", "AG", "KG"], "NL": ["B.V.", "BV"], "GB": ["Ltd", "Limited"],
         "DK": ["ApS", "A/S"], "PL": ["Sp. z o.o."], "CH": ["SA", "AG"], "FR": ["SAS", "SARL"], "IT": ["S.r.l.", "S.p.A."],
         "BE": ["NV", "SRL"]}
SAFE_FORMS = {"SL", "GmbH", "AG", "KG", "BV", "Ltd", "Limited", "ApS", "SA", "SAS", "SARL", "NV", "SRL"}
TRADE = {
    "goods": {"ES": ["Envases", "Almidones", "Azúcares", "Aromas"], "DE": ["Verpackung", "Stärke", "Pektin", "Etiketten"],
              "NL": ["Verpakkingen", "Zetmeel", "Suikers"], "GB": ["Packaging", "Botanicals", "Starches", "Labels"],
              "DK": ["Emballage", "Mejeri"], "PL": ["Opakowania", "Skrobia"], "CH": ["Essences", "Aromen"],
              "FR": ["Emballages", "Sucres", "Arômes"], "IT": ["Imballaggi", "Farine"], "BE": ["Kartonnage", "Suikers"]},
    "service": {"ES": ["Mantenimiento", "Laboratorio", "Limpiezas"], "DE": ["Anlagenservice", "Prüflabor", "Reinigung"],
                "NL": ["Onderhoud", "Laboratorium", "Uitzendwerk"], "GB": ["Plant Services", "Analytical", "Calibration"],
                "DK": ["Maskinservice", "Laboratorium"], "PL": ["Serwis", "Laboratorium"], "CH": ["Laboratoire", "Technik"],
                "FR": ["Maintenance", "Analyses"], "IT": ["Impianti", "Analisi"], "BE": ["Techniek", "Onderhoud"]},
    "carrier": {"ES": ["Transportes"], "DE": ["Spedition"], "NL": ["Transport"], "GB": ["Haulage"], "DK": ["Fragt"],
                "PL": ["Transport"], "CH": ["Transports"], "FR": ["Transports"], "IT": ["Trasporti"], "BE": ["Transport"]},
}
CATALOGUE = {
    "goods": [("Native corn starch, 25 kg bag", "KG", 0.7, 1.9), ("Citrus pectin HM", "KG", 8, 16),
              ("Folding box 250 g, printed", "PC", 0.09, 0.45), ("Orange oil, cold pressed", "KG", 14, 38),
              ("Stretch film 23 my", "ROL", 6, 14), ("Maltodextrin DE 18", "KG", 0.9, 2.4),
              ("Vanilla extract 2-fold", "KG", 60, 190), ("Label roll 100x150", "ROL", 11, 29),
              ("Spare part, dosing pump", "PC", 85, 620), ("Lab glassware set", "SET", 30, 140),
              ("Sugar EU2, big bag", "KG", 0.6, 1.1), ("Drum 200 l, open top", "PC", 24, 58),
              ("Filter cartridge 10 in", "PC", 12, 44), ("Safety gloves, box", "BOX", 7, 22)],
    "service": [("Maintenance hours, line 2", "H", 38, 92), ("Microbiology analysis", "PC", 28, 145),
                ("Agency staff, weekday hours", "H", 24, 41), ("Calibration visit", "PC", 120, 480),
                ("Cleaning, production hall", "H", 19, 34), ("Inspection of pressure vessels", "PC", 160, 700)],
    "carrier": [("Full load, domestic", "TRP", 310, 980), ("Groupage delivery", "TRP", 60, 240),
                ("Temperature controlled trip", "TRP", 420, 1450), ("Warehouse handling, pallet", "PAL", 4, 15)],
}
REFERENCE_STYLES = ["{y}/{n:04d}", "INV-{n:05d}", "RG{y}-{n:05d}", "{n:08d}", "F{yy}/{n:05d}", "FV/{n:04d}/{m:02d}/{y}",
                    "{y}-{m:02d}-{n:04d}", "A.{y}.{n:04d}", "SI{n:06d}", "{yy}{n:05d}", "FA {y} {n:04d}", "TX_{n:06d}"]
SYLLABLES = (["Bral", "Cor", "Dun", "Fal", "Gor", "Hest", "Jor", "Kol", "Lam", "Mor", "Nex", "Ost", "Pel", "Quin",
              "Rav", "Sol", "Tor", "Ulv", "Var", "Wes", "Yst", "Zer"],
             ["a", "e", "i", "o", "u", "an", "en", "ar", "or", "il"],
             ["bek", "dal", "fjord", "gast", "holt", "lund", "mar", "nia", "quet", "rone", "sund", "tona", "vark", "zola"])


class World:
    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.vendors, self.companies = [], []
        self.po_items, self.po_history, self.sap_invoices = [], [], []
        self.po_numbers, self.reserved = set(), set()
        self._words, self._references, self._digits = set(), set(), set()
        self._docs = 5100000000
        self.company = {}
        for code, name, others, country, vat, currency, share in COMPANIES:
            row = {"company_code": code, "name": name, "other_names": others, "vat": vat, "currency": currency}
            self.companies.append(row)
            self.company[code] = {**row, "country": country, "share": share}

    # ---- small helpers -------------------------------------------------------------------------------------------
    def chance(self, p):
        return self.rng.random() < p

    def digits(self, count):
        while True:
            value = "".join(self.rng.choice("0123456789") for _ in range(count))
            if value not in self._digits:
                self._digits.add(value)
                return value

    def word(self):
        """An invented first word, used once in the whole data set, so that names never meet by accident."""
        while True:
            word = "".join(self.rng.choice(part) for part in SYLLABLES)
            if word not in self._words:
                self._words.add(word)
                return word

    def day(self, first, last):
        last = min(last, AS_OF)
        first = min(first, last)
        return first + timedelta(days=self.rng.randint(0, (last - first).days))

    def document_number(self):
        self._docs += self.rng.randint(1, 40)
        return str(self._docs)

    def vat(self, country):
        body = {"ES": "B00{6}", "DE": "00{7}", "NL": "00{7}B01", "GB": "00{7}", "DK": "00{6}", "PL": "00{8}",
                "CH": "E00{7}", "FR": "00{9}", "IT": "00{9}", "BE": "00{8}"}[country]
        return country + re.sub(r"\{(\d+)\}", lambda m: self.digits(int(m.group(1))), body)

    def bank_account(self, country):
        return f"{country}00{self.digits(18)}"

    # ---- vendors -------------------------------------------------------------------------------------------------
    def add_vendor(self, group, company_codes=None, country=None, form=None, **fields):
        rng = self.rng
        if company_codes is None:
            codes = list(self.company)
            shares = [self.company[c]["share"] for c in codes]
            company_codes = sorted({rng.choices(codes, shares)[0] for _ in range(rng.choice([1, 1, 2, 3]))})
        if country is None:
            country = (self.company[company_codes[0]]["country"] if self.chance(0.8)
                       else rng.choice(["FR", "IT", "BE", "DE", "NL", "ES"]))
        first = self.word()
        form = form or rng.choice(FORMS[country])
        row = {
            "vendor_id": str(100000 + 7 * len(self.vendors) + rng.randint(0, 6)),
            "name": f"{first} {rng.choice(TRADE[group][country])} {form}",
            "other_names": [f"{self.word()} {rng.choice(TRADE[group][country])}"] if self.chance(0.15) else [],
            "vat": self.vat(country) if self.chance(0.95) else None,
            "bank_accounts": [self.bank_account(country) for _ in range(rng.choice([1, 1, 1, 2]))],
            "company_codes": company_codes,
            "is_carrier": True if group == "carrier" else None if self.chance(0.1) else False,
        }
        row.update(fields)
        vendor = {"row": row, "group": group, "country": country, "form": form, "first": first, "twin": False,
                  "style": rng.choice(REFERENCE_STYLES), "next": rng.randint(1100, 7000),
                  "weight": 1 / (1 + rng.paretovariate(0.9)) if self.chance(0.7) else rng.paretovariate(1.1)}
        vendor["weight"] = min(vendor["weight"], 14)
        self.vendors.append(vendor)
        return vendor

    def add_twin(self, vendor):
        """A second master record with the same VAT number and another bank account (an old record nobody closed)."""
        twin = self.add_vendor(vendor["group"], vendor["row"]["company_codes"], vendor["country"],
                               vat=vendor["row"]["vat"])
        twin["weight"] = 0
        twin["twin"] = vendor["twin"] = True
        return twin

    def reference(self, vendor, when):
        """Next invoice number in the vendor's own style. No two generated numbers are equal once cleaned."""
        while True:
            vendor["next"] += self.rng.randint(1, 9)
            ref = vendor["style"].format(y=when.year, yy=when.year % 100, m=when.month, n=vendor["next"])
            if clean_reference(ref) not in self._references:
                self._references.add(clean_reference(ref))
                return ref

    def tax_rate(self, vendor_country, company_code):
        country = self.company[company_code]["country"]
        return Decimal(RATE[country] if vendor_country == country else 0) / 100

    # ---- purchase orders -----------------------------------------------------------------------------------------
    def po_number(self, after=""):
        while True:
            number = f"45{self.rng.randint(10_000_000, 10_099_999)}"
            if number <= after:
                if after < "4510095000":
                    continue
                number = str(int(after) + self.rng.randint(1, 400))
            if number not in self.po_numbers and number not in self.reserved:
                self.po_numbers.add(number)
                return number

    def missing_po_number(self, near=None):
        """A number that no PO has and that will never be given to one; `near`: a typo of that number."""
        while True:
            if near:
                at = self.rng.randint(4, 9)
                number = near[:at] + self.rng.choice("0123456789") + near[at + 1:]
            else:
                number = f"45{self.rng.randint(20_000_000, 89_999_999)}"
            if number not in self.po_numbers:
                self.reserved.add(number)
                return number

    def make_po(self, vendor, company_code, items, created, delivery, currency=None, party=None, like=None,
                mixed=False):
        """items: list of dicts (text, unit, category, quantity, price, value, gr_required, deleted, blocked).

        like: another PO whose people this one shares, and whose number comes before this one's (POs on one invoice).
        mixed: every item may have its own requisitioner.
        """
        rng = self.rng
        number = self.po_number(like["number"] if like else "")
        people = PEOPLE[company_code]
        requisitioner = rng.choices(people, range(len(people), 0, -1))[0] if self.chance(0.95) else None
        if like:
            requisitioner = like["who"]
        group, plant = f"{company_code[0]}{rng.choice('AABC')}1", f"{company_code[:2]}{rng.choice(['10', '10', '20'])}"
        group = like["group"] if like else group
        po = {"who": requisitioner, "group": group, "plant": plant, "number": number, "vendor": vendor, "company": company_code, "party": party, "created": created,
              "currency": currency or self.company[company_code]["currency"], "items": []}
        for index, spec in enumerate(items, 1):
            item = {"no": str(index * 10), "deleted": False, "blocked": False, **spec}
            item["who"] = rng.choice(people) if mixed else requisitioner
            po["items"].append(item)
            limit = item["category"] == "limit"
            self.po_items.append({
                "po_number": number, "po_item": item["no"], "company_code": company_code,
                "vendor_id": vendor["row"]["vendor_id"], "vendor_name": vendor["row"]["name"],
                "invoicing_party_id": party["row"]["vendor_id"] if party else None, "currency": po["currency"],
                "item_text": item["text"], "item_category": item["category"],
                "quantity": None if limit else txt(Decimal(item["quantity"])), "unit": None if limit else item["unit"],
                "net_price": None if limit else txt(item["price"]), "net_value": txt(item["value"]),
                "gr_required": item["gr_required"], "deleted": item["deleted"], "blocked": item["blocked"],
                "delivery_completed": False, "final_invoice": False, "requisitioner": item["who"],
                "purchasing_group": group, "plant": plant, "delivery_date": delivery.isoformat(),
                "created_on": created.isoformat()})
        return po

    def event(self, po, item, kind, quantity, value, when, reference=None, number=None):
        self.po_history.append({
            "po_number": po["number"], "po_item": item["no"], "event": kind,
            "doc_number": number or self.document_number(), "posting_date": when.isoformat(),
            "quantity": None if quantity is None else txt(Decimal(quantity)), "value": txt(money(value)),
            "reference": reference})

    def receive(self, po, item, quantity, value, when):
        """quantity None: a value-only entry. Services and limits get an entry sheet, goods a goods receipt."""
        self.event(po, item, "GR" if item["category"] == "standard" else "SES", quantity, value, when)

    def post_invoice(self, po, parts, when, reversed_on=None):
        """parts: list of (item, quantity or None, value). Books the history rows and the register row together."""
        biller = po["party"] or po["vendor"]
        reference, number = self.reference(biller, when), self.document_number()
        for item, quantity, value in parts:
            self.event(po, item, "IR", quantity, value, when, reference, number)
        if reversed_on:
            number_back = self.document_number()
            for item, quantity, value in parts:
                self.event(po, item, "IR", None if quantity is None else -quantity, -value, reversed_on, reference,
                           number_back)
        net = sum(value for _, _, value in parts)
        status = "reversed" if reversed_on else "paid" if (AS_OF - when).days > 40 else "posted"
        self.register(biller, reference, net, po["company"], po["currency"], status, when, po["number"], number=number)
        return reference

    def register(self, vendor, reference, net, company, currency, status, when, po_number=None, number=None,
                 credit=False, gross=None):
        booked = status in ("posted", "paid", "blocked", "reversed")
        gross = money(net * (1 + self.tax_rate(vendor["country"], company))) if gross is None else gross
        row = {
            "vendor_id": vendor["row"]["vendor_id"], "reference": reference,
            "doc_number": None if status == "returned" else number or self.document_number(),
            "fiscal_year": None if status == "returned" else str(when.year), "company_code": company,
            "invoice_date": (when - timedelta(days=self.rng.randint(1, 8))).isoformat(),
            "posting_date": when.isoformat() if booked else None, "gross_amount": txt(gross), "currency": currency,
            "status": status,
            "payment_date": self.day(when + timedelta(days=10), when + timedelta(days=40)).isoformat()
            if status == "paid" else None,
            "po_number": po_number, "net_amount": txt(money(net)), "is_credit_note": credit}
        self.sap_invoices.append(row)
        return row
