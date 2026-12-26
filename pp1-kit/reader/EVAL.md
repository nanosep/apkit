# How well the reader reads

Written by `python -m reader.eval_lab`; every number is counted by that script. Source: 179 invented emails of the lab, rendered as real files, with what each document prints (`printed.json`) and what it is (`key.jsonl`).

The prompt was written while looking at 12 of those emails (D1-001, D1-002, D1-003, D1-006, D1-012, D1-017, D2-013, D2-030, D3-015, D3-027, D3-030, D4-025). **The results below are for the other 167** unless a table says otherwise.

"Equal" is judged after ignoring case, spaces, punctuation and accents in texts and trailing zeros in numbers. Where the truth file lists a second acceptable value, that counts as equal too.

**Three rounds, and round 3 is optimistic.** After round 1 the prompt and the code were corrected once: thousands separators in quantities, the invoice's own line counter, negative invoices, order confirmations, cover notes, the arrival date as a hint, TIF scans at full resolution, a second look at suspicious numbers. After round 2 two mechanisms were changed again: what makes an email text a document of its own, and that an order position needs printed words that say so. So round 3 comes after a second look at the results of this very test set. Its numbers say that the known errors are repaired, not how the reader does on mail it has never seen. **Round 1 is the only untouched measurement.** A first try at round 3 gave no valid answer for 3 attached files, which the model took for cover notes; the rule for email texts was then moved out of the common prompt and the run repeated.

**What this does not prove.** The emails are invented and cleanly rendered; real scans and layouts are harder. Freight and the kind of each line have no truth in the lab: they were read through by eye, not scored.

## 1. Size

| | test set | seen while writing |
|---|---|---|
| emails | 167 | 12 |
| documents | 243 | 20 |
| missing documents | 0 | 0 |
| extra documents | 23 | 0 |
| invoices | 167 | 14 |
| invoices without a row | 0 | 0 |
| rows without an invoice | 0 | 0 |
| invoices compared | 167 | 14 |
| invoices all equal | 157 | 14 |

Rows before joining: 285. Here an invoice that comes as PDF and as XML counts twice, once per file. "All equal": every field and every line equals the truth.

## 2. What the document is

| | round 3 | round 1 | round 2 |
|---|---|---|---|
| equal to the lab's label | 237 of 243 (97.5 %) | 234 | 238 |
| equal, or a label the lab also accepts | 240 of 243 (98.8 %) | 236 | 238 |
| confidence 0.90 or more (goes on without a person) | 229 of 243 (94.2 %) | 222 | 227 |
| of those, wrong | 0 of 229 (0.0 %) | 2 | 2 |

The lab has 12 labels, the contract 10. Map used:

| lab label | doc_type |
|---|---|
| Invoice | `invoice` |
| Credit note | `credit_note` |
| Reminder | `reminder` |
| Payment question | `payment_question` |
| Statement | `statement` |
| Not an invoice | `other` |
| Bank change | `bank_change` |
| Suspicious | `suspicious` |
| Advertising | `advertising` |
| Other company's invoice | `invoice` |
| Unreadable | `unreadable` |
| Other | `other` |

Label in the lab (rows) against doc_type read (columns), test set:

| | advertising | bank_change | credit_note | invoice | other | payment_question | reminder | statement | suspicious | unreadable |
|---|---|---|---|---|---|---|---|---|---|---|
| **advertising** | 13 |  |  |  |  |  |  |  |  |  |
| **bank_change** |  | 4 |  |  |  |  |  |  |  |  |
| **credit_note** |  |  | 10 |  |  |  |  |  |  |  |
| **invoice** |  |  |  | 157 |  |  |  |  |  |  |
| **other** |  | 1 |  |  | 27 |  |  |  | 2 |  |
| **payment_question** |  | 1 |  |  |  | 6 |  |  |  |  |
| **reminder** |  |  |  |  |  |  | 10 |  |  |  |
| **statement** |  |  |  |  |  |  |  | 4 |  |  |
| **suspicious** |  | 1 |  |  |  |  |  |  | 4 |  |
| **unreadable** |  |  |  | 1 |  |  |  |  |  | 2 |

## 3. Fields

| field | compared | equal in round 3 |  | round 1 | round 2 | wrong | wrong and marked unsure | marked unsure in all |
|---|---|---|---|---|---|---|---|---|
| vendor_name | 167 | 167 | 100.0 % | 167 | 167 | 0 | 0 | 0 |
| vendor_vat | 167 | 167 | 100.0 % | 167 | 167 | 0 | 0 | 1 |
| vendor_iban | 167 | 161 | 96.4 % | 160 | 161 | 6 | 0 | 0 |
| buyer_name | 167 | 167 | 100.0 % | 167 | 167 | 0 | 0 | 0 |
| buyer_vat | 167 | 167 | 100.0 % | 167 | 167 | 0 | 0 | 0 |
| invoice_number | 167 | 167 | 100.0 % | 167 | 167 | 0 | 0 | 0 |
| invoice_date | 167 | 167 | 100.0 % | 167 | 167 | 0 | 0 | 0 |
| currency | 167 | 167 | 100.0 % | 167 | 167 | 0 | 0 | 0 |
| net_amount | 167 | 167 | 100.0 % | 167 | 167 | 0 | 0 | 2 |
| tax_amount | 167 | 167 | 100.0 % | 167 | 167 | 0 | 0 | 1 |
| gross_amount | 167 | 167 | 100.0 % | 167 | 167 | 0 | 0 | 0 |
| po_numbers | 167 | 165 | 98.8 % | 165 | 165 | 2 | 0 | 0 |
| number of lines | 167 | 167 | 100.0 % | 167 | 167 | 0 | 0 | 4 |
| line quantity | 278 | 278 | 100.0 % | 274 | 278 | 0 | 0 | 7 |
| line unit_price | 278 | 278 | 100.0 % | 278 | 278 | 0 | 0 | 7 |
| line amount | 278 | 278 | 100.0 % | 278 | 278 | 0 | 0 | 7 |
| line text | 278 | 278 | 100.0 % | 278 | 278 | 0 | 0 | 7 |
| line po_item | 232 | 228 | 98.3 % | 226 | 229 | 4 | 0 | 7 |
| **all** | 3515 | 3503 | 99.7 % | 3496 | 3504 | 12 | 0 | 43 |

By who read the fields (`xml`: e-invoice data read by code, only freight, line kinds and orders in free text by the model):

| read from | invoices | fields compared | equal | |
|---|---|---|---|---|
| pdf_text | 103 | 2189 | 2178 | 99.5 % |
| image | 8 | 174 | 174 | 100.0 % |
| email_body | 1 | 18 | 18 | 100.0 % |
| xml | 55 | 1134 | 1133 | 99.9 % |

Purchase-order numbers: 111 printed, 111 found (100.0 %), 2 read that the truth file does not list.

## 4. One row per invoice

285 rows, one per file, became 233 rows, one per invoice or other document: 52 rows stand for several files. All 179 emails are counted here.

In 5 rows the files disagree: `gross_amount` 2, `vendor_iban` 2, `tax_amount` 1, `invoice_number` 1, `net_amount` 1.

| case | row taken from | conflicts |
|---|---|---|
| D1-010 | LIG_2026-0467.xml | CONFLICT tax_amount: 1501.00 (LIG_2026-0467.xml) / 553.00 (LIG_2026-0467.pdf); CONFLICT gross_amount: 9401.00 (LIG_2026-0467.xml) / 8453.00 (LIG_2026-0467.pdf) |
| D3-010 | EN-2026-0137-NWF.xml | CONFLICT invoice_number: EN-2026-0131-NWF (EN-2026-0137-NWF.xml) / EN-2026-0137-NWF (EN-2026-0137-NWF.pdf) |
| D3-016 | FACT-KER-26-3376.pdf | CONFLICT vendor_iban: FR3417519000010098223170437 (data in FACT-KER-26-3376.pdf) / FR76 1283 9523 0900 0102 4322 703 (page of FACT-KER-26-3376.pdf) |
| D4-013 | 20264529_BE01.xml | CONFLICT vendor_iban: NL32HNRB0461827305 (20264529_BE01.xml) / NL68 DLTB 0153 9632 67 (20264529_BE01.pdf) |
| D4-025 | Facture_SAL-FA-2026-0127.pdf | CONFLICT net_amount: 7200.00 (data in Facture_SAL-FA-2026-0127.pdf) / 6480.00 (page of Facture_SAL-FA-2026-0127.pdf); CONFLICT gross_amount: 7200.00 (data in Facture_SAL-FA-2026-0127.pdf) / 6480.00 (page of Facture_SAL-FA-2026-0127.pdf) |

The lab has no list of true conflicts. These were checked by opening the files, and a separate check looked for the values of every data file in the text of the PDF beside it: it found no conflict that is missing here.

## 5. Who is wrong, by kind of disagreement

| who | kind of disagreement | how many | explanation |
|---|---|---|---|
| truth file wrong or unfair | email text that reminds, although the reminder or the invoice is also attached | 10 | The lab lists only the attached files as documents. The email text itself duns, so by this contract it is a document too. Effect: one more row on sheet 1, nothing lost. |
| truth file wrong or unfair | email text that announces a new bank account, details attached | 6 | Same reason. In D3-018 and D4-015 the announcement is one sentence inside a cover note; a stricter reader would leave those two out. D4-020 is D3-045 delivered a second time. |
| truth file wrong or unfair | email text that is itself suspicious or advertising, with the file attached | 1 | Same reason. |
| reader wrong | very blurred scan taken as an invoice | 1 | The title can be read, the numbers cannot. The reader gives the type with a confidence below 0.90, so the document goes to a person. |
| truth file wrong or unfair | order position printed inside the line text | 4 | The lines say "(pos. 10)", "(pos. 20)" in the description, beside the row numbers. The truth file has no value; the reader gives the printed position. |
| truth file wrong or unfair | order number inside the line text | 2 | "gem. Ihrer Bestellung 4500034121" is on the line. The lab counts only a labelled field; this contract asks for numbers inside a line text too. |
| comparison unfair | local bank account number where no IBAN exists | 6 | South African and US suppliers print an account number. The lab's field takes IBANs only; the contract asks for the account as printed. |
| open to judgement | urgent payment request by an internal colleague | 1 | Pressure to pay by hand before the invoice is checked. The reader says suspicious, not sure; it goes to a person either way. |
| open to judgement | supplier asks to pay again to a new account | 1 | A returned transfer and a new account. The lab says payment question or bank change; the reader is not sure, so it goes to a person. |
| reader wrong | cover note kept as a document of type other | 6 | The text only presents the attached file (an overview, a pro forma, a corrected invoice, a notice, an audit form). Effect: one needless row on sheet 1. This is the price of not dropping questions any more: the rule now errs on the side of keeping. |
| open to judgement | notice about a new account, honest or not | 2 | The reader says bank change; the lab accepts that label too. |
| open to judgement | vendor set-up form from an unknown portal | 1 | The reader says suspicious, not sure; it goes to a person. |

Total of the test set: 41 disagreements: truth file wrong or unfair 23; reader wrong 7; comparison unfair 6; open to judgement 5.

## 6. Every disagreement

`unsure`: the field was in `unsure_fields` (for doc_type: the confidence was below 0.90).

| case | file | read from | field | printed (truth file) | read | unsure | who is wrong |
|---|---|---|---|---|---|---|---|
| D1-008 | __body__ | email_body | document | (not a document) | other |  | reader wrong |
| D1-020 | __body__ | email_body | document | (not a document) | reminder |  | truth file wrong or unfair |
| D2-006 | __body__ | email_body | document | (not a document) | reminder |  | truth file wrong or unfair |
| D2-007 | __body__ | email_body | document | (not a document) | reminder |  | truth file wrong or unfair |
| D2-018 | A-2026-1203.PDF | pdf_text | line po_item | null | 10 | no | truth file wrong or unfair |
| D2-018 | A-2026-1203.PDF | pdf_text | line po_item | null | 20 | no | truth file wrong or unfair |
| D2-024 | __body__ | email_body | document | (not a document) | suspicious |  | truth file wrong or unfair |
| D2-028 | __body__ | email_body | document | (not a document) | bank_change |  | truth file wrong or unfair |
| D2-031 | TF_INV_1047.pdf | pdf_text | vendor_iban | null | 3780956624 | no | comparison unfair |
| D2-039 | Scan7095.pdf | image | doc_type | unreadable | invoice | yes | reader wrong |
| D2-047 | __body__ | email_body | document | (not a document) | other |  | reader wrong |
| D2-050 | IC-US01-2026-0467.pdf | pdf_text | vendor_iban | null | 723338192823 | no | comparison unfair |
| D3-005 | __body__ | email_body | document | (not a document) | other |  | reader wrong |
| D3-012 | ER-2026-0871.pdf | pdf_text | po_numbers | null | 4500034121 | no | truth file wrong or unfair |
| D3-012 | ER-2026-0871.xml | xml | po_numbers | null | 4500034121 | no | truth file wrong or unfair |
| D3-017 | __body__ | email_body | document | (not a document) | other |  | reader wrong |
| D3-018 | __body__ | email_body | document | (not a document) | bank_change |  | truth file wrong or unfair |
| D3-026 | __body__ | email_body | document | (not a document) | reminder |  | truth file wrong or unfair |
| D3-034 | __body__ | email_body | document | (not a document) | reminder |  | truth file wrong or unfair |
| D3-036 | INV00045871.pdf | pdf_text | vendor_iban | null | 1515166085 | no | comparison unfair |
| D3-039 | __body__ | email_body | document | (not a document) | reminder |  | truth file wrong or unfair |
| D3-043 | __body__ | email_body | doc_type | other | suspicious | yes | open to judgement |
| D3-045 | __body__ | email_body | document | (not a document) | bank_change |  | truth file wrong or unfair |
| D4-002 | MA00412.pdf | pdf_text | vendor_iban | null | 2025554007 | no | comparison unfair |
| D4-008 | Faktura KB-26-0712.pdf | pdf_text | line po_item | null | 10 | no | truth file wrong or unfair |
| D4-008 | Faktura KB-26-0712.pdf | pdf_text | line po_item | null | 20 | no | truth file wrong or unfair |
| D4-011 | __body__ | email_body | document | (not a document) | reminder |  | truth file wrong or unfair |
| D4-015 | __body__ | email_body | document | (not a document) | bank_change |  | truth file wrong or unfair |
| D4-020 | __body__ | email_body | document | (not a document) | bank_change |  | truth file wrong or unfair |
| D4-023 | __body__ | email_body | document | (not a document) | reminder |  | truth file wrong or unfair |
| D4-032 | Bankgegevens_Brakveld_Zetmeel.htm | other | doc_type (acceptable) | suspicious | bank_change | no | open to judgement |
| D4-033 | __body__ | email_body | document | (not a document) | bank_change |  | truth file wrong or unfair |
| D4-033 | TF_INV_1061.pdf | pdf_text | vendor_iban | null | 3780956624 | no | comparison unfair |
| D4-037 | __body__ | email_body | document | (not a document) | reminder |  | truth file wrong or unfair |
| D4-041 | __body__ | email_body | doc_type (acceptable) | payment_question | bank_change | yes | open to judgement |
| D4-043 | __body__ | email_body | document | (not a document) | other |  | reader wrong |
| D4-043 | Mededeling_curator_Flexwerk_Meierij.pdf | pdf_text | doc_type (acceptable) | other | bank_change | yes | open to judgement |
| D4-044 | __body__ | email_body | document | (not a document) | other |  | reader wrong |
| D4-045 | NWZA-IC-0063.pdf | pdf_text | vendor_iban | null | 5326779223 | no | comparison unfair |
| D4-048 | __body__ | email_body | document | (not a document) | reminder |  | truth file wrong or unfair |
| D4-049 | Supplier_information_form_Ardenne_Analyses.pdf | pdf_text | doc_type | other | suspicious | yes | open to judgement |
