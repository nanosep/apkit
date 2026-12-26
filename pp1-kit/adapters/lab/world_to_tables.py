"""Turn the lab's invented SAP (world.json) into the contract tables.

    python -m adapters.lab.world_to_tables --world <world.json> --out <folder>

Writes po_items.json, po_history.json, sap_invoices.json, vendors.json and companies.json. Every mapping decision,
and everything the World holds that the contract has no field for, is explained in adapters/lab/README.md.
"""
import argparse
import json
import sys
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from contracts.validate import validate_table

CENT = Decimal("0.01")

# The World has no carrier flag. These ids are read off the vendor names and the maker's vendor profiles.
CARRIERS = {"V0618", "V1184", "V1196", "V1205", "V1213", "V1238", "V1241", "V1252"}
CARRIER_UNKNOWN = {"V1226"}  # customs forwarder that asks to be set up as a carrier: we do not decide

STATUS = {
    "posted": "posted",
    "paid": "paid",
    "parked": "parked",
    "open": "parked",        # received, not booked: held already, but not in the PO history
    "returned": "returned",
    "rejected": "returned",  # refused: the supplier may send it again
}


def money(value):
    return value.quantize(CENT, ROUND_HALF_UP)


def text(value):
    """Decimal as plain text, never in exponent form."""
    return format(value, "f")


def is_accepted(po, line):
    """A receipt counts unless it is a service whose entry sheet has not been accepted."""
    return po["kind"] == "goods" or line["service_entry_accepted"] is True


def split_by_gross(total, grosses, step):
    """Share a total over invoices in proportion to their gross; the last one takes the remainder."""
    whole, left, parts = sum(grosses), total, []
    for gross in grosses[:-1]:
        part = (total * gross / whole).quantize(step, ROUND_HALF_UP)
        parts.append(part)
        left -= part
    return parts + [left]


def po_items(world):
    names = {v["vendor_id"]: v["name"] for v in world["vendors"]}
    rows = []
    for po in world["purchase_orders"]:
        limit = po["value_limit"]
        if limit is not None and len(po["lines"]) != 1:
            raise ValueError(f"PO {po['po_number']}: a value limit on several lines has no single home")
        for line in po["lines"]:
            category = "limit" if limit is not None else "service" if po["kind"] == "service" else "standard"
            party = po["invoice_presented_by"]
            rows.append({
                "po_number": po["po_number"],
                "po_item": str(line["line"]),
                "company_code": po["company_code"],
                "vendor_id": po["vendor_id"],
                "vendor_name": names.get(po["vendor_id"]),
                "invoicing_party_id": party if party != po["vendor_id"] else None,
                "currency": po["currency"],
                "item_text": line["text"],
                "item_category": category,
                "quantity": None if limit is not None else line["quantity"],
                "unit": None if limit is not None else line["unit"],
                "net_price": None if limit is not None else line["unit_price"],
                "net_value": limit if limit is not None else line["amount"],
                "gr_required": po["gr_based"],
                "deleted": line["deleted"],
                "blocked": line["locked"],
                "delivery_completed": None,
                "final_invoice": None,
                "requisitioner": po["requisitioner"],
                "purchasing_group": po["buyer"],
                "plant": None,
                "delivery_date": None,
                "created_on": None,
            })
    return rows


def po_history(world):
    booked = defaultdict(list)
    for entry in world["invoice_register"]:
        if entry["po_number"] and entry["kind"] == "invoice" and entry["status"] in ("posted", "paid"):
            booked[entry["po_number"]].append(entry)
    rows = []
    for po in world["purchase_orders"]:
        value_only = po["value_limit"] is not None
        for line in po["lines"]:
            price = Decimal(line["unit_price"])
            base = {"po_number": po["po_number"], "po_item": str(line["line"])}

            received = Decimal(line["received_quantity"])
            if received and is_accepted(po, line):
                rows.append({**base, "event": "GR" if po["kind"] == "goods" else "SES", "doc_number": None,
                             "posting_date": None, "quantity": None if value_only else text(received),
                             "value": text(money(received * price)), "reference": None})

            invoiced = Decimal(line["invoiced_quantity"])
            if invoiced:
                entries = sorted(booked[po["po_number"]], key=lambda e: (e["invoice_date"], e["invoice_number"]))
                grosses = [Decimal(e["gross"]) for e in entries] or [Decimal(1)]
                quantities = split_by_gross(invoiced, grosses, Decimal("0.001"))
                values = split_by_gross(money(invoiced * price), grosses, CENT)
                references = [e["invoice_number"] for e in entries] or [None]
                for reference, quantity, value in zip(references, quantities, values):
                    rows.append({**base, "event": "IR", "doc_number": None, "posting_date": None,
                                 "quantity": None if value_only else text(quantity), "value": text(value),
                                 "reference": reference})
    return rows


def sap_invoices(world):
    return [{
        "vendor_id": e["vendor_id"],
        "reference": e["invoice_number"],
        "doc_number": None,
        "fiscal_year": None,
        "company_code": e["company_code"],
        "invoice_date": e["invoice_date"],
        "posting_date": None,
        "gross_amount": e["gross"],
        "currency": e["currency"],
        "status": STATUS[e["status"]],
        "payment_date": e["payment_date"],
        "po_number": e["po_number"],
        "net_amount": None,
        "is_credit_note": e["kind"] == "credit_note",
    } for e in world["invoice_register"]]


def vendors(world):
    known = {v["vendor_id"] for v in world["vendors"]}
    if not CARRIERS | CARRIER_UNKNOWN <= known:
        raise ValueError("the carrier list in this adapter does not belong to this World")
    return [{
        "vendor_id": v["vendor_id"],
        "name": v["name"],
        "other_names": list(v["name_aliases"]),
        "vat": v["vat"],
        "bank_accounts": [b["iban"] or b["account_number"] for b in v["bank_accounts"]],
        "company_codes": list(v["company_codes"]),
        "is_carrier": None if v["vendor_id"] in CARRIER_UNKNOWN else v["vendor_id"] in CARRIERS,
    } for v in world["vendors"]]


def companies(world):
    return [{
        "company_code": c["code"],
        "name": c["legal_name"],
        "other_names": list(c["former_names"]),
        "vat": c["vat"],
        "currency": c["currency"],
    } for c in world["company_codes"]]


def convert(world):
    return {
        "po_items": po_items(world),
        "po_history": po_history(world),
        "sap_invoices": sap_invoices(world),
        "vendors": vendors(world),
        "companies": companies(world),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Lab World to contract tables.")
    parser.add_argument("--world", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    tables = convert(json.loads(args.world.read_text(encoding="utf-8")))
    problems = [p for name, rows in tables.items() for p in validate_table(name, rows)]
    if problems:
        print("\n".join(problems))
        return 1
    args.out.mkdir(parents=True, exist_ok=True)
    for name, rows in tables.items():
        body = json.dumps(rows, ensure_ascii=False, indent=1) + "\n"
        (args.out / f"{name}.json").write_text(body, encoding="utf-8", newline="\n")
        print(f"{name}: {len(rows)} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
