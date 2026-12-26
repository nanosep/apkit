# Lab adapter: the invented SAP as contract tables

    python -m adapters.lab.world_to_tables --world <world.json> --out <folder>
    python -m unittest tests.test_lab_adapter

Reads the lab's `world.json` (an invented company) and writes `po_items`, `po_history`, `sap_invoices`, `vendors` and `companies`. If the World is not at `Documents/pp1_lab/world/world.json`, set `PP1_WORLD` before running the test; without the file the test is skipped.

## Purchase-order items

| World | Contract | Why |
|---|---|---|
| `value_limit` filled | `item_category = limit`, `net_value` = the limit, no quantity, unit or price | The limit is what the invoice is measured against. Two POs, each with one line. |
| `kind = service`, no limit | `service` | |
| `kind = goods` | `standard` | |
| `gr_based` | `gr_required` | The World's flag means "false: match without a receipt". It also holds for services: PO 4500033150 has no receipt obligation and no accepted entry sheet, so station 6 lets it pass. |
| `invoice_presented_by` | `invoicing_party_id`, only when it differs from the vendor | |
| `locked` | `blocked` | |
| `buyer` | `purchasing_group` | The World has the buyer's name, not a group code. |

`plant`, `delivery_date`, `created_on`, `delivery_completed` and `final_invoice` are null: the World does not have them.

## History

- **Receipts.** One row per line with a received quantity: `GR` for goods, `SES` for services. Value = quantity x PO price, to the cent.
- **Entry sheet not accepted.** The contract's `SES` means *accepted*. When `service_entry_accepted` is false no row is written, even if a quantity is received. This affects one line (PO 4500038037, 30 pieces).
- **Invoices.** The line's `invoiced_quantity` x price is shared over the posted and paid invoices the register holds for that PO, in proportion to their gross amounts, so every `IR` row carries a real invoice number. The last invoice takes the rounding remainder. On a PO with several lines the same proportion is used on each line: the World does not say which invoice billed which line.
- **Limit items** carry values without quantities.
- **`invoiced_to_date` is not used**, only checked. It equals the sum of the lines except on three POs (4500033012, 4500033045, 4500034058), where the World has subtracted a posted credit note. Those credit notes are in `sap_invoices` but not in the history, because the World does not say which line they credit. Those POs therefore show no room, where SAP itself would probably show a little.
- Document numbers and posting dates are null: the World has none.

## Register statuses

| World | Contract | Why |
|---|---|---|
| `posted`, `paid`, `parked`, `returned` | the same | |
| `open` (received, not booked yet) | `parked` | It is already held, so a second copy is a duplicate; it is not posted, so it uses no room. |
| `rejected` | `returned` | Refused; the supplier may send it again. |

`blocked` and `reversed` never occur. The register has gross amounts only, so `net_amount` is null and a parked total falls back to gross.

## Vendors

- `is_carrier` is true for eight vendors, read off their names and the lab's vendor profiles (V0618, V1184, V1196, V1205, V1213, V1238, V1241, V1252). It is null for V1226, a customs forwarder that only *asks* to be set up as a carrier, and false for the rest.
- V0618 and V1184 share a name and a VAT number (an old record and the current one). Both are kept, so only the bank account can tell them apart.
- `bank_accounts` holds the IBAN, or the local account number where there is none.

## In the World, with no place in the contract

- PO: outline agreement, framework end date, cost centre and its owner.
- Register: reason code, who a parked invoice waits for, due date, file fingerprint.
- Vendors: country, currency, BIC, mail domains, active flag, posting and payment blocks, "PO required", critical or government, intercompany, standing approval, language.
- Companies: country, address, mailbox. Also the four other group companies: an invoice addressed to one of them has a buyer that is simply not recognised.
- Whole lists: advertising senders, portal suppliers, internal domains, tax codes, VAT rates, tolerances.
