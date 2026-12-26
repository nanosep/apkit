# Synthetic backlog with a planted answer

Invented mailbox documents, the invented SAP facts behind them, and the sheet each one must land on. Nothing here is real: bank accounts carry the impossible check digits 00 and VAT numbers start with 00.

    python -m demo.synthetic.make_synthetic --out demo/synthetic/data                      (seed 7, full size)
    python -m demo.synthetic.make_synthetic --out demo/synthetic/data_small --scale 0.05   (about 110 documents)
    python -m unittest tests.test_synthetic

The same seed and scale give byte-identical files. Do not edit the output; change the generator and run it again.

| File | What it is |
|---|---|
| `invoices`, `po_items`, `po_history`, `sap_invoices`, `vendors`, `companies` | the six input tables |
| `config.json` | `as_of` 2026-12-21; documents arrive in the 90 days before |
| `answer.json` | per `doc_id`: `sheet`, `reason_code`, `shape`, `why`; also `match_basis`, `paired_by`, `gap_explained_by`, `who_name` (sheets B to F), `vendor_id`, `vendor_found_by`, `bank_account_check` (null when the vendor is unknown) and `traits` |

The generator works backwards: it chooses the sheet, then builds facts that leave the spec only that answer. It does not import the classifier, so a disagreement between the two means that one of them misread the spec.

## Volumes

The six class totals (1,711) are the user's own count. **The split over shapes and every volume on sheets 0 to 3 are invented.** With `--scale`, each sheet's total is rounded and its shapes share it.

| Sheet | Total | Shapes |
|---|---|---|
| A | 166 | `single_item` 15, `discount_on_totals` 3, `freight_with_position_price_and_text` 3, `equivalent_unit_code` 3, `price_and_text_disagree` 1, `text_differs_in_punctuation` 2, `items_printed` 12, `paired_by_price` 6, `paired_by_text` 6, `items_on_totals` 8, `same_price_on_two_items` 3, `same_text_on_two_items` 2, `service_entry` 12, `value_limit` 9, `no_receipt_needed` 7, `several_pos` 6, `partial_billing` 6, `reversal_in_history` 4, `parked_on_po` 3, `competing_for_one_receipt` 24, `one_item_over_invoiced` 3, `unit_differs` 3, `quantity_without_unit_price` 2, `freight_on_its_own_position` 3, `carrier_invoice` 6, `only_freight_lines` 2, `no_lines_read` 3, `negative_line` 3, `free_item` 3, `position_contradicted` 1, `lines_of_kind_other` 2 |
| B | 35 | `single_item` 1, `carrier_with_fuel_surcharge` 1, `items_printed` 1, `paired_by_price` 1, `paired_by_text` 1, `items_on_totals` 1, `free_item_without_quantity` 1, `service_entry` 1, `no_receipt_needed` 1, `several_pos` 1, `freight_explains_gap` 1, `freight_does_not_explain` 1, `surcharge_explains_gap` 1, `freight_under_goods_position` 1, `reversal_in_history` 1, `parked_on_po` 1, `competing_for_one_receipt` 1, `dear_line_beside_a_cheap_line` 2, `cheap_goods_do_not_pay_freight` 2, `dear_price_without_quantity` 3, `dear_price_in_value_form` 3, `only_surcharge_lines` 3, `lines_of_kind_other` 1, `negative_line` 1, `quantity_without_unit_price` 1, `freight_prints_only_a_position` 2 |
| C | 47 | `single_item` 1, `equivalent_unit_code` 1, `carrier_with_fuel_surcharge` 1, `price_and_text_disagree` 2, `text_differs_in_punctuation` 1, `items_printed` 3, `discount_brings_net_under_the_receipt` 3, `paired_by_price` 2, `paired_by_text` 2, `items_on_totals` 3, `same_price_on_two_items` 1, `same_text_on_two_items` 1, `service_entry` 3, `several_pos` 3, `value_limit` 2, `freight_line` 3, `reversal_in_history` 2, `parked_on_po` 1, `competing_for_one_receipt` 6, `unit_differs` 1, `carrier_invoice` 2, `no_lines_read` 1, `negative_line` 1, `position_contradicted` 1 |
| D | 743 | `single_item` 337, `equivalent_unit_code` 4, `carrier_with_fuel_surcharge` 2, `price_and_text_disagree` 2, `text_differs_in_punctuation` 2, `items_printed` 80, `paired_by_price` 30, `paired_by_text` 24, `items_on_totals` 44, `same_price_on_two_items` 6, `same_text_on_two_items` 4, `service_entry` 84, `value_limit` 26, `several_pos` 20, `freight_line` 16, `parked_on_po` 16, `reversal_in_history` 10, `unit_differs` 4, `competing_for_one_receipt` 3, `quantity_without_unit_price` 3, `carrier_invoice` 8, `only_freight_lines` 2, `no_lines_read` 6, `negative_line` 5, `position_contradicted` 2, `lines_of_kind_other` 2, `freight_prints_only_a_position` 1 |
| E | 158 | `po_not_found` 61, `po_other_vendor` 26, `po_deleted_or_blocked` 22, `po_other_company` 18, `printed_position_is_deleted` 6, `two_pos_each_invalid` 4, `legal_form_with_a_slash` 3, `one_po_not_found_among_several` 6, `bad_po_only_on_a_line` 3, `one_po_of_another_vendor` 3, `one_po_of_another_company` 3, `one_po_deleted_among_several` 3 |
| F | 562 | `single_item` 158, `equivalent_unit_code` 1, `price_and_text_disagree` 1, `text_differs_in_punctuation` 1, `value_limit` 120, `limit_too_small` 14, `billed_beyond_order` 12, `earlier_billed_dearer` 8, `items_printed` 50, `paired_by_price` 14, `paired_by_text` 12, `items_on_totals` 32, `same_price_on_two_items` 4, `same_text_on_two_items` 2, `service_entry` 48, `no_receipt_needed` 18, `parked_on_po` 14, `several_pos` 14, `freight_line` 8, `reversal_in_history` 8, `competing_for_one_receipt` 8, `carrier_invoice` 6, `no_lines_read` 4, `negative_line` 4, `position_contradicted` 1 |
| 0 | 124 | `vendor_unknown` 24, `lines_not_matched` 12, `bank_account_differs` 5, `possible_duplicate` 9, `unsure_reading` 7, `no_currency` 4, `competing_for_one_receipt` 2, `unsure_type` 5, `unreadable` 5, `lines_do_not_add_up` 4, `negative_line_and_wrong_sum` 2, `return_line` 3, `files_disagree` 5, `credit_note` 4, `credit_note_of_batch_invoice` 3, `currency_differs` 4, `valid_pos_in_two_currencies` 2, `missing_number` 3, `missing_amounts` 3, `missing_net_and_tax` 2, `amount_not_positive` 3, `look_alike_vat` 5, `parked_on_order` 5, `bank_account_without_record` 3 |
| 1 | 220 | `reminder` 62, `statement` 48, `payment_question` 40, `advertising` 28, `other` 24, `bank_change` 10, `suspicious` 8 |
| 2 | 90 | `sap_paid` 23, `sap_posted` 20, `sap_parked` 14, `sap_blocked` 4, `sap_two_documents` 2, `sap_reference_with_prefix` 6, `unknown_vendor_same_number_and_gross` 4, `repeated_in_batch` 8, `unknown_vendor_twice` 3, `copy_with_unreadable_vendor` 3, `first_copy_on_sheet_0` 3 |
| 3 | 160 | `supplier_without_po` 89, `carrier_without_po` 54, `unknown_vendor_without_po` 8, `credit_note_without_po` 6, `same_invoice_later_with_po` 3 |

## Shapes that reach the match, and the rule behind each

**Which item a line bills** is what decides most answers, so every rung of the pairing ladder (SPEC section 5, step 3) is planted on sheets A, B, C, D and F, and so is the failure of each. `paired_by` in the answer is the weakest rung used. No two items of a PO share a text or a price unless the shape says so.

| Shape | What is built | Rule |
|---|---|---|
| `single_item` | one item; its line prints the position, the PO price, the PO text, or nothing that pairs it | basis `item`, or `single_item` when nothing pairs. Amount and quantity give a price, so lines paired by text, or by nothing, print the amount only (value form) unless they are dearer |
| `items_printed` | 2 to 4 items, a position on every line; outside A one in five prints no quantities | basis `item` by position; value form without quantities. In F one used-up position is enough |
| `paired_by_price`, `paired_by_text` | 2 to 4 items without positions; every line has the price, or the text, of one item | basis `item` |
| `items_on_totals` | the supplier's own words and no PO price | nothing pairs: basis `total`. A only when the invoice bills exactly everything available and nothing is still to come; C when it bills more than is received |
| `same_price_on_two_items`, `same_text_on_two_items` | the price, or the text, fits more than one item | the rung fails: basis `total` |
| `price_and_text_disagree` | every line names one item, or a text that fits two, and prints another's price | not paired at all: basis `total` |
| `text_differs_in_punctuation` | the item's text with other punctuation; on A another open item would make it C if the text did not pair | "clean text" |
| `free_item_without_quantity` | an amount and no quantity on a free item, alone or beside goods | B, not D |
| `service_entry` | service item with accepted entries; one in three is a lump sum without quantity | SES count as receipts |
| `value_limit`, `limit_too_small` | framework order; many F invoices share one used-up order. In the second, something is left but less than the invoice | value form; more than the limit has left is F |
| `limit_and_freight_line` | the limit covers the work exactly and a freight line comes on top | the freight is a charge: B, `freight_lines` |
| `no_receipt_needed` | `gr_required = false`. Not possible in C or D | station 6 passes |
| `several_pos` | 2 or 3 POs on one invoice, by position, by price or with nothing that pairs | judged once over all valid POs |
| `partial_billing` | bills less than is received, on lines tied to an item | A |
| `reversal_in_history` | a receipt or an invoice cancelled by negative rows | only the sums count |
| `parked_on_po` | a parked invoice sits on the same PO; on A the receipt carries both | shown, not counted. When it does not carry both: sheet 0, `parked_on_order` |
| `freight_line`, `freight_explains_gap`, `freight_under_goods_position`, `surcharge_explains_gap`, `freight_and_surcharge_explain`, `freight_does_not_explain` | a freight or surcharge line beside goods lines, with or without their position; in the last one the goods are dearer too | such a line is a charge, and a charge always shows as a gap: never A |
| `freight_on_its_own_position` | the order has its own transport item and the freight line meets it by price or text | a core line, not a charge |
| `freight_with_position_price_and_text` | the same, and its position is printed too | still a core line |
| `freight_prints_only_a_position` | the same, but only the position is printed | a charge |
| `dear_line_beside_a_cheap_line`, `cheap_goods_do_not_pay_freight` | the net is not above the order, but one line is, or there is a freight line | gaps are never netted: B |
| `dear_price_without_quantity`, `dear_price_in_value_form` | the value fits because more is received, but a printed unit price is above the order's | value form still looks at prices: B |
| `carrier_invoice`, `only_freight_lines` | every line is freight, from a carrier or from another supplier | freight lines are core lines; their quantity does not count, so value form |
| `carrier_with_fuel_surcharge` | a carrier's trips and a fuel surcharge | the surcharge is a charge: never A |
| `no_lines_read` | no line with an amount | judged on the net |
| `negative_line` | a discount line (text and amount only); on B it brings the net below the order's value and must not hide a dearer line | left out, the other lines are used |
| `discount_on_totals` | nothing pairs; the positive lines bill exactly everything available | a discount does not reduce what is billed: A |
| `discount_brings_net_under_the_receipt` | the net fits the receipt, but the line before the discount does not | C |
| `position_contradicted` | the line's price and text name one item and its position another | not paired: basis `total` |
| `lines_of_kind_other` | the goods line has kind `other` | counts like goods |
| `only_surcharge_lines` | a carrier bills fuel and toll and nothing else | all charges: B, on basis `single_item` |
| `free_item` | samples at price 0; billed at nothing (A) or at 1.50 (B) | no value room is asked of a free item |
| `billed_beyond_order` | money is left, but more pieces are billed than the order has open: received beyond the order, received exactly, or no receipt required | station 5: F |
| `earlier_billed_dearer` | the pieces are open, but earlier invoices cost more than the PO price and used the money | station 5: F |
| `one_item_over_invoiced` | an item nobody bills now is invoiced far beyond its order | items are never netted |
| `equivalent_unit_code` | the order says EA, the invoice H87 or C62; in B more is still to come | the same unit: quantity form |
| `unit_differs` | billed in packs of 25, ordered in single units | value form |
| `quantity_without_unit_price` | pieces and amount, no unit price | the price is amount / quantity; it pairs the line and is compared with the PO |
| `competing_for_one_receipt` | 19 pairs and 2 trios that need the same receipt, by different sellers and forms, three of them on a limit order. In two pairs the gap exists only because of the first invoice (F); in one the later invoice is too dear anyway (B); in two the first lands on sheet 0 and takes nothing | judged in order of arrival; only A takes from the PO |

`who_name` on C and D is the requisitioner of the first item that lacks the receipt. Many orders with several items have different requisitioners there, so taking simply the first item shows up as an error.

No other document shares a purchase order with one that lands on A.

Sheet E holds the station 4 table. One wrong number among several (`one_po_...`, or `bad_po_only_on_a_line`) sends the whole document there. In `two_pos_each_invalid` the vendor question is asked first; in `printed_position_is_deleted` other items are alive; `legal_form_with_a_slash` prints AS for A/S.

Sheet 0 holds three groups:

- **Cannot be judged:** the shapes of station 1, plus credit notes, currencies, `lines_do_not_add_up`, `negative_line_and_wrong_sum`, `return_line` (a negative line with a quantity, a position or both; reason `credit_note`) and `vendor_unknown` (its PO may be anything: ready, waiting, used up or missing).
- **`lines_not_matched`:** no line can be paired and the invoice bills part of what is received; or exactly what is received while another item is still to come; or a part plus a freight line.
- **Ready but for one last check:** `no_currency`, `unsure_reading`, `look_alike_vat` (known only by name or PO, with a VAT number the record does not confirm; reason `vendor_unknown`), `possible_duplicate` (a third each: SAP has it under another number, SAP has the number under another vendor, or an earlier document of the batch, `same_invoice_later_with_po` on sheet 3), `parked_on_order`, `bank_account_differs` and `bank_account_without_record`. They keep `match_basis` and `paired_by`.

On sheet 2, `sap_reference_with_prefix` has RE or CO in front in SAP (sometimes with zeros after it) or on the paper. `unknown_vendor_twice` and `copy_with_unreadable_vendor` are recognised by number and gross. In `first_copy_on_sheet_0` the first copy waits on sheet 0 and the clean second one is still a repetition.

The answers assume the default config.

## Traits

Small oddities laid over a shape that must **not** change its answer. A wrong answer can be traced to its shape first and its traits second.

- **Supplier:** `vendor_unknown` (nothing leads to a vendor; only on sheets 0, 2 and 3), `vat_on_two_vendor_records` (the bank account decides), `billed_by_invoicing_party`.
- **Bank account:** `bank_account_not_on_record` (a known vendor prints another account). On sheets other than A it moves nothing. About one vendor in sixty has no account on record at all; when nothing is printed the answer is `not_printed`. `national_account_number` prints only the national part of the IBAN, which is a match.
- **PO number:** `po_printed_with_spaces`, `po_printed_with_leading_zeros` (the lines keep the plain number).
- **Paper:** `line_without_amount` (dropped), `no_currency_printed` (not on A), `net_from_gross_minus_tax`, `two_lines_same_price`, `positions_without_quantities`, `one_cent_boundary` (one cent over, or one cent of room).
- **PO:** `earlier_invoices_on_po`, `po_shared_in_batch`, `deleted_or_blocked_item_beside`.
- **Not a duplicate:** `unrelated_prefixed_number_in_sap` (another gross and another date), `earlier_copy_returned_or_reversed`, `same_number_from_another_vendor_in_sap`, `credit_note_in_sap_with_same_number`, `invoice_in_sap_with_same_number` (for a credit note), `first_copy_read_as_another_type` (that copy is on sheet 0 as `unsure_type`, and only documents of the same type are compared).
- **Description only:** the remaining ones say which variant of an E, 1 or 2 document was built.

Extra open POs and old paid invoices that no document mentions are added as background.

No doubtful case is left: every one found while writing this set has been decided in `SPEC.md` and planted above.
