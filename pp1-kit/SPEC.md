# SPEC: what the prototype does, exactly

Written 2026-12-24. This file and `contracts/tables.json` are the two sources of truth. Where they and the code disagree, the code is wrong.

## 1. In one paragraph

Every document read from the invoice mailbox is asked seven yes/no questions, always in the same order. The first question answered "no" decides the sheet the document lands on. A document that passes all seven lands on sheet A, ready to post. The output is one Excel workbook: one sheet per landing place, each row carrying the reason, who has to act and the SAP facts that prove it. **The prototype never posts, never changes anything in SAP and never sends a message.** It applies no tolerance and no exception rule: it compares facts.

## 2. Data in, data out

The core reads six tables and writes one. Shapes are in `contracts/tables.json`; check them with `python contracts/validate.py <table> <file>`.

| Table | Who writes it | What it is |
|---|---|---|
| `invoices` | reader / input adapter | one row per document read from the mailbox |
| `po_items` | SAP adapter | purchase-order items |
| `po_history` | SAP adapter | goods receipts (GR), accepted service entries (SES) and posted invoices (IR) per PO item |
| `sap_invoices` | SAP adapter | vendor invoices SAP already holds, any status |
| `vendors` | SAP adapter | vendor master (name, VAT, bank accounts) |
| `companies` | SAP adapter, optional | our own companies |
| `results` | core | one row per document: sheet, reason, who acts, evidence |

The core never talks to SAP or to a model. It is pure: same tables in, same `results` out.

Identifiers are compared exactly as text. The adapters must therefore write each one the same way in every table: `vendor_id`, `po_number`, `po_item` and `company_code` without leading zeros and without spaces. Vendor, company code and currency are the same on every item of one purchase order; the core stops the run with a clear message if they are not.

## 3. Words

- **Document**: one row of `invoices`.
- **Ordered value** of a PO item: `net_value`.
- **Invoiced value** of a PO item: sum of `value` over its `IR` rows in `po_history` (posted invoices only; reversals are negative and cancel out).
- **Received value** of a PO item: sum of `value` over its `GR` and `SES` rows. Same for **received quantity** and **invoiced quantity** with `quantity`.
- **Active item**: a PO item with `deleted = false` and `blocked = false`.
- **Room**, **received not yet invoiced** and **available** on an item: defined in section 5, "Figures per PO item". They are counted item by item and never netted across items: an item invoiced beyond its order does not eat another item's room or receipt.
- **Clean reference**: an invoice number in upper case with spaces, dashes, dots, slashes and underscores removed, then leading zeros removed. Used only to compare, never shown. A reference stored in SAP also equals the document's when it is the document's clean reference with one of the prefixes of config `sap_reference_prefixes` in front, zeros after the prefix ignored (accounts payable books reversals and corrections under the supplier's number with such a prefix). The same holds the other way round (the document prints the prefixed number, SAP holds the plain one). A prefixed match counts only when the document's clean reference has at least four characters **and** the two also agree on the gross amount or on the invoice date: an old `CO1234` must not swallow today's unrelated `1234`.
- **Clean VAT / bank account**: upper case, no spaces, dots or dashes. Two VAT numbers are also equal when one is the other with a two-letter country code in front (`ES12345678` and `12345678`).
- **Clean name**: lower case, accents folded; single letters joined by dots or slashes are first glued together (`B.V.` → `bv`, `A/S` → `as`, `S.p.A.` → `spa`); then punctuation becomes a space, legal-form words are dropped, also when written as two single letters at the end of the name (`B. V.`, `S A`) (`gmbh, ag, bv, b.v., nv, n.v., sa, s.a., sl, s.l., srl, ltd, limited, inc, llc, sas, sarl, spa, s.p.a., oy, ab, as, aps, kg, co, company, & co`), spaces collapsed.
- **Cent**: amounts are compared as decimals; two amounts are equal when they differ by 0.01 or less.

## 4. Before the stations: who is the supplier

For every document, find the vendor in `vendors`, in this order, and record how:

1. `vat`: the printed supplier VAT, cleaned, equals exactly one vendor's cleaned `vat`.
2. `bank_account`: the printed bank account, cleaned, is in exactly one vendor's `bank_accounts`.
3. `name`: the printed name, cleaned, equals exactly one vendor's cleaned `name` or one of its `other_names`.
4. `po`: none of the above worked, the document prints exactly one PO number that exists, and the cleaned printed name shares its first word (at least 4 letters) with the cleaned name of that PO's vendor.

Several vendors match at a step → that step fails and the next one is tried. Nothing works → the vendor is unknown (`vendor_id` null). An unknown vendor does not stop a document at stations 1 to 3 (a reminder or an invoice without a PO is still sorted), but it stops it at station 4.

## 5. The seven stations

For each document, ask in order. Stop at the first "no".

### Station 1: is it an invoice we can work with?

| Condition, tested in this order | Sheet | reason_code |
|---|---|---|
| `doc_type` is `unreadable` | 0 | `unreadable` |
| `doc_type_confidence` < `min_type_confidence` (config, default 0.90) | 0 | `unsure_type` |
| `doc_type` is neither `invoice` nor `credit_note` | 1 | `not_invoice` |
| `invoice_number` is null (or cleans to nothing), or `net_amount` and `gross_amount` are both null | 0 | `missing_fields` |
| the amount used for matching (see below) is zero or negative on a document of type `invoice` | 0 | `missing_fields` (detail says the amount is not positive) |
| `conflicting_fields` is not empty (two files of the same email show this invoice and disagree, or the data embedded in a PDF disagrees with its own page) | 0 | `files_disagree` (detail names the fields) |
| otherwise | go on | |

When `net_amount` is null and `gross_amount` is not, the document goes on and the amount used for matching is `gross_amount − tax_amount` when `tax_amount` is known; otherwise → sheet 0, `missing_fields`.

### Station 2: is it new in SAP?

Compare the document's clean reference with the clean `reference` of `sap_invoices` rows **of the same vendor** whose `status` is `posted`, `paid`, `parked` or `blocked`. An invoice is compared only with rows whose `is_credit_note` is false or null, a credit note only with rows whose `is_credit_note` is true or null: an invoice and its credit note may share a number.

- A match → sheet 2, `already_in_sap`. Evidence lists every matching SAP document (a paid one first).
- No match in SAP, but an earlier document **of this same run** (earlier `received_at`, then `doc_id`) has the same vendor, the same `doc_type` (an invoice and its credit note may share a number) and the same clean reference → sheet 2, `repeated_in_batch`, wherever the earlier document landed; the evidence names the first document and its sheet (`first_doc_id`, `first_sheet`). An earlier copy waiting on sheet 0 still counts: otherwise the same invoice could be posted once from sheet 0 and once from sheet A. When the vendor of **either** document is unknown, "the same vendor" means the same gross amount to the cent (the net amount when a gross is missing on either side): one copy may show a readable VAT number and the other not.
- Vendor unknown: compare the clean reference **and** the gross amount (to the cent; the net amount when a gross is missing on either side) against all `sap_invoices` rows of any vendor. A match → sheet 2, `already_in_sap`, with `vendor_matched_by_reference = true` in the evidence.
- A matching row with status `reversed` or `returned` is not a duplicate: go on, and carry those rows in the evidence of whatever sheet the document lands on (`earlier_returned`).

### Station 3: does it carry a PO number?

- `po_numbers` is empty → sheet 3. `reason_code` is `no_po`.
- Otherwise go on.

### Station 4: does the PO exist, and is it this supplier's?

**First: an unknown supplier stops here.** When section 4 found no vendor → sheet 0, `vendor_unknown`. Nothing can be posted, and no purchase order can be said to be "this supplier's", while we do not know who the supplier is. The evidence carries what is printed (name, VAT number, bank account), the vendor of the printed PO when it exists, and `possible_duplicates`: every `sap_invoices` row, of any vendor, with the same clean reference.

Then look up **every** purchase-order number the document prints, in the header and on any line (exact match after removing spaces; also try without leading zeros). **All of them must be valid.** A number is valid when it exists, belongs to this vendor (as `vendor_id` or `invoicing_party_id`), belongs to the buyer's company when that can be told, and has at least one active item.

| Condition, tested in this order over all printed numbers | Sheet | reason_code |
|---|---|---|
| a printed number does not exist | E | `po_not_found` |
| a printed PO is neither this vendor's nor has it as invoicing party | E | `po_other_vendor` |
| `companies` is given, the buyer is recognised (by `buyer_vat`, then clean `buyer_name`; a VAT number shared by several companies falls back to the name) and a printed PO belongs to another `company_code` | E | `po_other_company` |
| every item of a printed PO is deleted or blocked | E | `po_deleted_or_blocked` |
| an invoice line prints a position that exists on its PO and that item is deleted or blocked; or a line's clean text equals the text of a deleted or blocked item of a printed PO and of no active item | E | `po_deleted_or_blocked` (the evidence names the position in `positions`) |
| otherwise | go on; **the valid POs** are all the printed ones | |

An invoice that bills partly on a purchase order that is not valid cannot be sorted by the valid part alone: the whole document waits on sheet E. The evidence lists which printed numbers were valid (`po_found`) and which were not (`po_numbers_not_found` and, for the other reasons, `po_printed` with the reason), and always includes `candidates`: up to 3 other POs of the same vendor that have room, closest first by |room − invoice net|. A printed position that does not exist on its PO at all is ignored for pairing, with a note.

**Credit notes and currencies stop here.** A document with `doc_type = credit_note` that reaches this point → sheet 0, `credit_note` (matching a credit note needs rules that do not exist yet). A document whose `currency` is not null and differs from the currency of the valid POs → sheet 0, `currency_differs`. Valid POs in more than one currency → sheet 0, `currency_differs`, as well.

### Stations 5, 6 and 7: the match

**The rule above all others: sheet A means "can be posted without looking". Whenever the facts do not prove that, the document goes somewhere else.** (Rewritten twice on 2026-12-24, after two rounds of an independent review found ways onto sheet A that the earlier texts allowed.)

A document reaches sheet A only when **all** of this is proven: the supplier is known; every printed PO is valid; it is not already in SAP nor repeated in the run; its files agree with each other; and either every line is tied to a PO item on which there is enough room, enough receipt and a price not above the order's, or the order has a single item that covers it, or the invoice bills exactly everything that is available on the order; and it passes the six last checks of "Before sheet A" below. Everything else lands on the sheet of the first question that fails, or on sheet 0 when no question can be answered.

Let **N** be the invoice net amount used for matching.

#### Figures per PO item

All per item, never netted across items, and including what earlier documents of this run took (see "Several invoices on one PO"):

- `room` = ordered value − invoiced value, never below 0.
- `received_not_invoiced` (RNI) = received value − invoiced value, never below 0. For an item with `gr_required = false`: RNI = `room`.
- `available` = min(RNI, `room`): what an invoice can bill on this item today. A receipt larger than the order does not create room.
- The same three in quantities where the item has them: `open_qty`, `rnq`, `available_qty`.
- A **free item** (ordered value 0) has no value room by nature: value-room tests skip it, and billing an amount on it is an amount gap.

#### Step 1: are the invoice lines usable?

Lines that print no amount ("1 pallet", a text line) are dropped first: they bill nothing.

The remaining lines are usable when there is at least one positive line and all of them, negative ones included, add up to N to the cent.

- Lines that do **not** add up to N → sheet **0**, `missing_fields`, with the two figures in the detail: either a line was not read or the invoice contradicts itself, and neither can be posted without looking.
- No line left → the invoice is treated as having no lines and judged on its net, with a note saying why.
- A line with a negative amount that prints a position, or whose `kind` is `goods` or `service`, is a **return**, not a discount ("Discount, 1, −10.00" is a discount: a quantity alone does not make a return): the invoice carries a credit inside it → sheet **0**, `credit_note`, with a detail saying so (matching credits needs rules that do not exist yet).
- Any other line with a negative amount is a **discount line**: it is neither paired nor a charge. The other lines are used as usual (they add up to more than N by the discounts). A discount never offsets a gap, and an invoice with a discount line takes from the order what its positive lines bill.

The **unit price of a line** is the one it prints; when it prints none but prints a quantity and an amount, it is the amount divided by the quantity.

#### Step 2: pair every line with a PO item

With usable lines, try for each line, of whatever kind, in this order, among the active items of the valid POs (only within the line's own `po_number` when it prints one):

1. **position**: the line prints a `po_item` that is an active item.
2. **price**: the line prints a `unit_price` equal to the `net_price` of exactly one active item, their units do not contradict, and the line's clean text, if it equals the clean text of any active item, equals that item's.
3. **text**: the line's clean text equals the clean `item_text` of exactly one active item.

A line that names one item by its text at another item's price is not paired at all, with a note. The same holds for a printed position: when the line's price and its text each name exactly one item and both name the same item, which is **not** the printed position, the line is not paired. "Clean text" is the clean name of section 3 without dropping legal-form words. Units "contradict" as defined in step 4.

#### Step 3: core lines and charges

- Lines of `kind` `goods`, `service` or `other` are **core lines** (discount lines apart).
- A `freight` line is a core line when the document is a carrier's invoice (`freight` is `carrier_invoice`, or every positive line is of kind freight or surcharge), or when its price or its text names a PO item on which no other core line of this invoice is paired (the order has its own transport item), whether or not it also prints that position. A printed position alone does not make it core: suppliers print the goods' position on the carriage line. Otherwise it is a **charge**.
- A `surcharge` line is a core line only when it is paired by price or by text with a PO item on which no other core line of this invoice is paired, or when it is the invoice's only positive line. Otherwise it is a **charge**: also on a carrier's invoice, where a fuel surcharge printed under the transport's position stays a charge.
- `charges` = sum of the charge lines. `N_core` = the sum of the core lines, which is N − `charges` + the discounts: a discount does not reduce what the invoice bills on the order. Without usable lines, `charges` = 0 and `N_core` = N. Only the test against a value limit uses N itself.

The **match basis** is then:

- `item`: every core line is paired. The evidence carries `paired_by`: the weakest method used (`position`, `price` or `text`).
- `single_item`: not `item`, and the valid POs have exactly one active item. Every core line counts against it (with no usable lines: the whole N). An invoice with no core line at all (only charges) on a one-item order has this basis too.
- `total`: everything else. The invoice does not say which positions it bills.

The **touched items** are those that received at least one core line (`single_item`: the one item; `total`: all active items). `need` of a touched item = sum of its core lines' amounts (`single_item` without usable lines: N). `IQ` of a touched item = sum of the quantities of its core lines of kind goods, service or other, known only when each of them prints a quantity; an item whose only core lines are freight or surcharge lines has no known `IQ` (value form).

#### Step 4: quantity form or value form

The **quantity form** is used when all of this holds: basis `item` or `single_item`; lines usable; no touched item is `limit`; for every touched item the ordered quantity, the PO price and every history quantity are known and `IQ` is known; no earlier document of this run took a value from a touched item without a known quantity; no core line prints a unit different from its item's unit (compared without case, after mapping each unit through the table of equivalent unit codes, so that `EA`, `PCE`, `ST`, `C62` and `H87` are all "piece" and `KG` and `KGM` are both "kilogram"; a missing unit is not a difference; a code the table does not know is equal only to itself); and not (`count_parked_as_invoiced` is true and there is a parked invoice on a valid PO: parked invoices carry no quantities). Otherwise the **value form** is used. The invoice's own unit price is not needed for the quantity form.

#### Station 5: is there room on the PO?

- Quantity form, per touched item: `IQ` ≤ `open_qty`, and the value of that quantity at the PO price (`IQ` × `net_price`) ≤ `room` + 0.01. Either fails → sheet **F**, `po_used_up`, with `over_by` and `over_by_quantity`.
- Value form, basis `item` or `single_item`: every touched item that is not free has `room` > 0.01. Else → **F**.
- Value form, basis `total`: the rooms of the active items add up to more than 0.01. Else → **F**.
- Limit items have no price, so an invoice larger than what is left of the limit is a question of room: when every touched item is a `limit` item and N (the whole net: a limit has to carry everything the invoice bills, discounts deducted) exceeds their room by more than 0.01 → **F**, with `over_by`.

#### Station 6: is it received?

Items with `gr_required = false` never fail this station.

- Quantity form: every touched item with `gr_required = true` has `rnq` ≥ `IQ` → go on. Otherwise: the `rnq` of all touched items with `gr_required = true` add up to 0 → sheet **D**, `nothing_received`; else → sheet **C**, `partly_received`.
- Value form, basis `item` or `single_item`: a touched item is covered when RNI + 0.01 ≥ its `need` (`single_item`: ≥ `N_core`). Every touched item with `gr_required = true` covered → go on. Otherwise:
  - the RNI of all touched items with `gr_required = true` add up to 0.01 or less → **D**;
  - some uncovered item has RNI < `room` − 0.01 (more can still be received on it) → **C**;
  - otherwise (everything ordered on the uncovered items is received and the invoice is still larger) → go on; station 7 decides.
- Value form, basis `total`: let R = sum of RNI over the active items and U = sum over the active items with `gr_required = true` of (`room` − `available`), the part of the order that is open and not received.
  - R ≤ 0.01 → **D**: nothing on the whole order is received, whatever the invoice bills.
  - `N_core` > R + 0.01 and U > 0.01 → **C**: more is billed than everything received so far, and more can still be received.
  - otherwise go on.

#### Station 7: does the amount fit?

The gap is built item by item and never netted: an item billed below its price does not pay for another billed above it, and it does not pay for a freight line either.

- **In every form, a price above the order's is a gap.** For each core line tied to an item (basis `item` or `single_item`) whose unit price (printed, or amount ÷ quantity) is above the item's `net_price`, units not contradicting: the excess, (line price − PO price) × line quantity, counts in that item's gap; when the line has no quantity the document goes to B all the same, with the two prices in `item_detail`, a note, and `gap` null if nothing else gives it a size. This holds whatever else is missing (a history quantity, a line of kind `other`, a discount line on the invoice).
- Quantity form: for each touched item, expected = `IQ` × `net_price` rounded to the cent, and its gap = `need` − expected, never below 0 (and not below the price excess above). Gap = sum of the items' gaps + `charges`.
- Value form, basis `item` or `single_item`: for each touched item, its gap = `need` − `available`, never below 0 (`single_item`: `N_core` − `available`), and not below the price excess above. Gap = sum of the items' gaps + `charges`.
- Value form, basis `total`: let AV = sum of `available` over the active items.
  - `N_core` > AV + 0.01 → Gap = N − AV (more is billed than the whole order can carry today).
  - `N_core` within 0.01 of AV, and U ≤ 0.01 → Gap = `charges` (the invoice bills exactly everything that is available, so it does not matter that it names no positions).
  - otherwise → sheet **0**, `lines_not_matched`: the invoice bills part of the order and nothing says which part. The evidence lists the lines that could not be paired and, per active item, what is available.
- Gap > 0.01 → sheet **B**, `amount_gap`, **unless** an earlier document of this run took from a touched item (`taken_by_earlier` is not empty) and the document would have no gap without that: then → sheet **F**, `po_used_up`, with a note that an earlier invoice of this run used the order. Purchasing cannot settle that; the requester or the buyer can.
- Gap ≤ 0.01 → the document is **ready**, subject to "Before sheet A".
- `gap_explained_by`: `freight_lines` when the freight charge lines sum to the gap (to the cent), `surcharge_lines` when the surcharge charge lines do, `freight_and_surcharge_lines` when both together do, else `unexplained`.

An invoice that bills **less** than what is received is ready (partial billing is normal), as long as its lines are tied to items or the order has a single item.

#### Before sheet A: six last checks

A document that is ready goes to sheet **A**, `ready`, unless one of these holds; then it goes to sheet **0** with that reason, carries every key sheet A would carry, and takes nothing from the order. Tested in this order; each has a config switch, on by default (section 8). There are six.

1. `missing_fields`: no currency is printed on the document (the amounts cannot be compared with the order's with certainty).
2. `unsure_reading`: the reader marked one of the **key fields** as unsure (`invoice_number`, `invoice_date`, `net_amount`, `gross_amount`, `currency`, `po_numbers`, `vendor_vat`, `vendor_iban`, `lines`, and `tax_amount` when the net was computed from gross and tax); the detail names them.
3. `vendor_unknown`: the supplier was recognised only by name or through the PO, and the invoice prints a VAT number that the vendor's record does not confirm (the record holds another number, or none). The detail says so. A look-alike of a real supplier prints the real name and its own VAT number.
4. `possible_duplicate`: SAP holds an invoice with the same invoice date and the same gross amount under **another** reference for the same vendor, or the same clean reference and the same gross amount under **another** vendor (status `posted`, `paid`, `parked` or `blocked`); or an earlier document of this run from another email has the same vendor, date and gross under another reference. The evidence lists them in `possible_duplicates`.
5. `parked_on_order`: a parked invoice sits on a purchase order this document bills, and the order cannot carry both: on that PO, what this document takes plus the net amounts of the parked invoices exceeds what is available on its active items. The evidence carries `parked_on_po`. (Whoever parked the earlier invoice has already claimed that receipt.)
6. `bank_account_differs`: the bank account printed on the invoice is not confirmed by the vendor's record: the record holds other accounts (`differs`) or none at all (`no_record`). An invoice that asks to be paid into an account we cannot confirm is the one thing that must never be posted without looking.

**What every sheet-A document satisfies** (the core asserts it before writing A, and stops with an error naming the document if it does not hold): the vendor is known; every printed PO is valid; `charges` ≤ 0.01; in the quantity form, for every touched item `IQ` ≤ `available_qty`, `IQ` × `net_price` ≤ `room` + 0.01 and `need` ≤ `IQ` × `net_price` + 0.01; in the value form on `item` or `single_item`, for every touched item `need` ≤ `available` + 0.01 and no core line prices above the order; on `total`, `N_core` is within 0.01 of the sum of `available` and U ≤ 0.01; and none of the six last checks that are switched on holds.

### Several invoices on one PO in the same run

Documents are judged in order of arrival (`received_at`, then `doc_id`). A document that lands on sheet **A** takes what it bills out of the purchase order for the rest of the run: per touched item its `need` in value and, in the quantity form, its `IQ`; on basis `single_item` the whole N; on basis `total` everything available. When a value is taken from an item in the value form, the quantity taken is the value divided by the PO price when the item has a price above 0; when it has none (a limit item, a free item), no quantity is known, and for the rest of the run that item is judged in the value form only (step 4). Documents on any other sheet take nothing. The figures shown for later documents (`invoiced_value`, the room of `candidates`) include what earlier documents of the run took, and the sentence says how much. The later document's evidence carries `taken_by_earlier` (list of {doc_id, value}) and the note "an earlier invoice of this run takes part of the receipt".

### Parked invoices on the same PO

Parked invoices are not in `po_history`. For sheets F, D, C, B and A the evidence carries `parked_on_po`: the `sap_invoices` rows with `status = parked` and a `po_number` among the valid POs (count and total). With config `count_parked_as_invoiced = true` (default **false**) their `net_amount` (or gross when net is null) is added to the invoiced value, spread over the items in proportion to room. Whether parked invoices should count is a question for AP; the default shows them and does not count them.

## 6. Who acts, and the evidence each sheet carries

| Sheet | reason_code | who_acts | Evidence keys (all present; null when unknown) |
|---|---|---|---|
| 0 | `unreadable`, `unsure_type`, `missing_fields`, `files_disagree`, `vendor_unknown`, `lines_not_matched`, `unsure_reading`, `possible_duplicate`, `parked_on_order`, `bank_account_differs`, `credit_note`, `currency_differs` | `ap` | `detail` (what is missing or doubtful), `po_currency` (for `currency_differs`); for `bank_account_differs` also `bank_account_printed`, `bank_accounts_on_record` (list); for `possible_duplicate` also `possible_duplicates` (list, same shape as `sap_documents`, plus `doc_id` for a document of the run); the reasons of "Before sheet A" also carry every key sheet A would carry; for `vendor_unknown` also `printed_vendor` ({name, vat, bank_account}), `po_vendor_name` and `possible_duplicates`; for `lines_not_matched` also `match_basis`, `invoice_net`, `unpaired_lines` (list of {text, quantity, unit_price, amount}) and `items_available` (list of {po_number, po_item, item_text, net_price, available}) |
| 1 | `not_invoice` | `ap` | `doc_type`, `mentions_invoice` (an invoice number the text refers to, when the reader gave one in `invoice_number`) |
| 2 | `already_in_sap`, `repeated_in_batch` | `ap` | `sap_documents` (list of {doc_number, status, posting_date, payment_date, gross_amount, currency}), `first_doc_id`, `first_sheet`, `vendor_matched_by_reference` |
| 3 | `no_po` | `ap` | `vendor_open_pos` (up to 3 POs of the vendor with room: {po_number, room, requisitioner}), `is_carrier` |
| E | `po_not_found`, `po_other_vendor`, `po_other_company`, `po_deleted_or_blocked` | `supplier_or_requester` | `po_printed`, `po_found`, `po_vendor_name`, `po_company_code`, `candidates` (list of {po_number, room, requisitioner}) |
| F | `po_used_up` | `requester_or_buyer` | `match_basis`, `ordered_value`, `invoiced_value`, `room`, `invoice_net`, `over_by`, `over_by_quantity`, `posted_against_po` (list of {reference, doc_number, posting_date, value}), `parked_on_po`, `requisitioner`, `purchasing_group` |
| D | `nothing_received` | `receiving` | `match_basis`, `ordered_value`, `received_value`, `invoiced_value`, `received_not_invoiced`, `invoice_net`, `missing_value`, `missing_quantity`, `needs` (`GR` or `SES`), `requisitioner`, `plant`, `delivery_date`, `days_waiting`, `parked_on_po` |
| C | `partly_received` | `receiving` | same keys as D |
| B | `amount_gap` | `purchasing` | `match_basis`, `expected_value`, `invoice_net`, `gap` (null only when a line prices above the order and prints no quantity), `gap_explained_by`, `unpaired_charges` (list of {text, amount, kind}), `item_detail` (list of {po_item, po_price, invoice_price, quantity}), `purchasing_group`, `requisitioner`, `parked_on_po` |
| A | `ready` | `ap` | `match_basis`, `paired_by`, `po_number`, `items` (list of {po_number, po_item, quantity, value, gr_documents}; `gr_documents` lists every receipt and reversal of the item with its sign, so a cancelled receipt is seen as cancelled), `invoice_net`, `received_not_invoiced`, `room_after`, `parked_on_po` |

Every evidence object of a document whose vendor is known also carries `bank_account_check`: `match` (the printed bank account is on the vendor's record; a national account number of at least 8 characters that is contained in a recorded IBAN, or the reverse, counts as the same account), `differs` (it is printed and is not on the record), `not_printed`, or `no_record` (a bank account is printed and the vendor has none on record). Nothing printed is `not_printed` whatever the record holds. `differs` adds the note "the bank account printed on the invoice is not on the vendor's record". On sheets other than A it is only shown. A document that would land on A with `differs` goes to sheet 0 instead (section 5, "Before sheet A"), unless the team turns that off in the config.

Every evidence object of a document whose vendor is known and that passed station 2 also carries `possible_duplicates` (the list of last check 4, empty when there is none), on **every** sheet, with the note "same supplier, date and amount exist under another number" when it is not empty. It moves a document only off sheet A; on the other sheets it is a warning, and on sheet F the sentence mentions it: a duplicate of a posted invoice usually finds its order used up, and enlarging the order would pay it twice.

Every evidence object that carries `match_basis` also carries `paired_by` (`position`, `price` or `text` when the basis is `item`; null otherwise), on every sheet, so the reader of the row sees how the lines were matched to the order.

Every evidence object also carries `po_numbers_not_found` (list) and `earlier_returned` (list) when they apply, and `notes` (list of short strings for anything unusual, for example "PO has 3 active items; compared on totals").

`who_name`: for D and C the requisitioner of the first touched item **that lacks the receipt** (else its plant); for F the requisitioner, else the purchasing group; for B the purchasing group; for E the requisitioner of the purchase order that was found, when one was found (`po_other_vendor`, `po_other_company`, `po_deleted_or_blocked`), and null for `po_not_found`; else null.

`parked_on_po` is always an object `{count, total, documents}`: `documents` is a list of {reference, doc_number, net_amount, gross_amount, currency}; `count` 0 and an empty list when there is none. Credit notes are left out of it.

`days_waiting` = days between `received_at` and the run date (`as_of` in the config, default today).

`reason_text` is one sentence built from the facts, in the workbook language, for example: "Pedido 4500012345 agotado: pedido 10.000,00, ya facturado 10.000,00; esta factura (1.250,00) no cabe." No sentence may state anything that is not in the evidence. In particular the sentence for `amount_gap` mentions freight or surcharge lines only when the invoice has such lines.

## 7. The workbook

One `.xlsx` file per run, written with openpyxl. Sheets in this order, grouped by who acts:

1. `Resumen` / `Summary`
2. `A` ready to post (AP)
3. `D` nothing received, `C` partly received (receiving)
4. `F` PO used up (requester or buyer)
5. `E` PO not valid: not found, another vendor's, another company's, or deleted (supplier or requester)
6. `B` amount gap (purchasing)
7. `3` no PO, `2` already in SAP, `1` not an invoice, `0` look at by hand (AP)

Sheet titles are short and in the workbook language (config `language`: `es` default, `en`), for example `A Lista para contabilizar`, `D Sin entrada`. All texts come from one labels file so a language can be added without touching code.

Every sheet: first the **common columns**, in this order so that the three a clerk needs are on screen without scrolling: received date, days waiting, supplier, invoice number, bank account check (empty when the vendor is unknown; "differs" stands out), **reason**, **who acts**, **name**, then net, gross, currency, PO, invoice date, SAP vendor id, freight, credit note; then the **sheet's own columns** from its evidence (one column per scalar evidence key; lists rendered as short readable text), then the **source columns** (sender, subject, file, doc_id, unsure fields, how the supplier was recognised). Header row frozen and filterable, readable column widths, amounts as real numbers with two decimals, dates as real dates, rows sorted by days waiting (longest first) and then by amount (largest first). Sheets D and C are additionally sorted by `who_name` so one person's rows sit together. An empty sheet is still written, with its header. Sheet 0 holds many different reasons, so it carries a short "kind of case" column near the front and is sorted by it, the money-relevant kinds first (bank account, possible duplicate, files disagree, unsure reading, vendor unknown, lines not matched, then the rest). Sheet 2 shows where the first copy is (`first_sheet`).

`Resumen`: run date; count and total net per sheet; count per who acts; count of freight documents per sheet; per sheet, sheet A first, how many documents print a bank account that is not on the vendor's record; sheet 0 broken down by kind of case, with the number of documents that were ready to post and were held back by the four last checks; and **what changed since the previous run** when a previous `results` file is given: documents that moved from one sheet to another (especially "moved to A"), new documents, documents no longer present.

## 8. Config (one JSON file, every key optional)

| Key | Default | Meaning |
|---|---|---|
| `language` | `es` | workbook language, `es` or `en` |
| `as_of` | today | run date used for days waiting |
| `min_type_confidence` | 0.90 | below this, station 1 sends the document to sheet 0 |
| `count_parked_as_invoiced` | false | see section 5 |
| `cent` | 0.01 | two amounts that differ by this or less are equal |
| `bank_mismatch_blocks_a` | true | a document that would be ready to post but prints a bank account that is not on the vendor's record goes to sheet 0 |
| `possible_duplicate_blocks_a` | true | same vendor, date and gross under another number keeps a ready document off sheet A |
| `unsure_fields_block_a` | true | a key field marked unsure by the reader keeps a ready document off sheet A |
| `missing_currency_blocks_a` | true | no currency printed keeps a ready document off sheet A |
| `weak_vendor_match_blocks_a` | true | a supplier recognised only by name or PO, with a printed VAT number the record does not confirm, keeps a ready document off sheet A |
| `parked_blocks_a` | true | a parked invoice that already claims the order keeps a ready document off sheet A |
| `key_fields` | see section 5 | the fields whose doubt keeps a document off sheet A |
| `sap_reference_prefixes` | `["RE", "CO"]` | prefixes accounts payable puts in front of a supplier's invoice number when it books a reversal or a correction; to be confirmed at work |
| `unit_synonyms` | built-in table | extra groups of equivalent unit codes, added to the built-in ones (piece: EA, PCE, PC, PCS, ST, STK, C62, H87, UN, UNIT; kilogram: KG, KGM; gram: G, GRM; tonne: T, TO, TNE; litre: L, LTR; metre: M, MTR; hour: H, HR, HUR, STD; day: DAY, TAG; box: BX, KAR, CT; pallet: PAL, PF, PX) |

## 9. Out of scope, on purpose

Tolerances of any kind; posting below an amount; tax codes; approval routes for invoices without a PO; judging a bank-account change (the account is compared with the record; a mismatch only keeps the document off sheet A); checking the buyer's name or the invoice arithmetic; matching credit notes; converting currencies; sending anything to anyone; writing to SAP.

## 10. Cases that look odd and where they go

| Case | Where it goes |
|---|---|
| Several invoices in one file | The reader writes one `invoices` row per invoice. |
| One invoice, several POs | Evaluated once over all valid POs together. |
| Invoice lines print no position | Paired by a unique price, then by a unique text. If a line still has no item and the order has several, the invoice is judged on totals: it reaches A only when it bills exactly everything available on the order; otherwise D, C, B or F when the totals prove it, else sheet 0, `lines_not_matched`. |
| The supplier cannot be recognised | With a PO printed: sheet 0, `vendor_unknown`. Without a PO: sheet 3 as usual. |
| One of several printed POs is not valid | Sheet E for the whole document. |
| A line priced above the order, hidden by another priced below | Not hidden: gaps are counted item by item. |
| The order has its own transport item | A freight line paired with it is what that item bills, not a charge. |
| Same supplier, date and amount under another number | Would it be ready to post: sheet 0, `possible_duplicate`. |
| An invoice already booked under the supplier's number with a prefix (a correction) | Found at station 2 through `sap_reference_prefixes`. |
| The reader is not sure of the amount | Would it be ready to post: sheet 0, `unsure_reading`. |
| Carrier's invoice (only freight lines) | Its lines are what it bills, not extra charges. |
| Lines that do not add up to the net | Sheet 0. |
| A negative line (a discount) | Left out of the pairing; the other lines are used; it never offsets a gap. So an invoice at list price with a discount line down to the order's net price shows as B: a known limit, to be counted at work. |
| Invoice and order in truly different units | Compared on values; the price cannot be checked, and such an invoice can still reach A. A known limit, to be counted at work. |
| A line's text names an item that is deleted on the order | Sheet E. |
| No line with an amount | Judged on the net. |
| A line prints no unit price | Amount ÷ quantity is used, for pairing and for the price check. |
| A parked invoice already claims the receipt | Would this one be ready to post: sheet 0, `parked_on_order`. |
| Recognised by name only, with a VAT number the record does not confirm | Would it be ready to post: sheet 0, `vendor_unknown`. |
| Free item on the order | No value room is asked of it; an amount billed on it is a gap. |
| A later invoice no longer fits because an earlier one of the run took the order | Sheet F. |
| Service PO | Station 6 counts SES rows as receipts. |
| Item without receipt obligation (`gr_required = false`) | Station 6 passes; station 7 compares the price (quantity form) or the room (value form). |
| Limit item (value only) | Value form in stations 6 and 7. |
| PO found but another vendor's or another company's | Sheet E with that reason and candidates. |
| Deleted or blocked item | Not active; if nothing active is left, sheet E. |
| Invoice bills less than received | Sheet A. |
| Currency differs from the PO | Sheet 0. |
| Credit note | Stations 1–4 as usual, then sheet 0. |
| Same invoice twice in one run | The second one → sheet 2. |
| One invoice sent as a data file and as its PDF picture in one email | One row. If the two disagree on any field → sheet 0, `files_disagree`. |
| The bank account printed is not the one on record | Would it be ready to post: sheet 0. On any other sheet: stays there, with a warning. |
| Unit codes that mean the same (`H87` on an e-invoice, `EA` on the order) | Treated as equal through the unit table. |
| Fuel surcharge on a carrier's invoice | A charge: the freight lines are compared with the order and the surcharge shows as a gap. |
| Two different invoices that need the same receipt, in one run | The older one takes it; the newer one is judged on what is left (section 5, "Several invoices on one PO"). |
| Invoice in bags, order in kilos | Units differ, so quantities are not compared: value form. |
| The position printed on the invoice is deleted | Sheet E. |
| Invoice larger than what is left of a value limit | Sheet F. |
| Earlier copy was returned or reversed | Not a duplicate; goes on, with a note. |
