# Cross-check: the prototype's sheets against the lab's answer key

- **What was compared:** where the prototype put 211 documents from 177 invented emails, against an older answer key written the way a senior accounts-payable specialist would decide.
- **Headline:** the prototype agrees on 164 of 211 (77.7 %); on invoices and credit notes alone, 83 of 130 (63.8 %). Of 26 documents on sheet A (ready to post), the key would post 20 and not 6; all 6 need a rule the prototype leaves out on purpose.
- **What the numbers cannot show:** how it will do on real mail and real SAP. The mail is invented and clean, SAP is invented, the cases were picked to be hard, and one family of models wrote and read the mail.

Written by `demo/lab/crosscheck.py`; every count is computed by that script. Input: `out/results.json`, `tables/`, and the key of the five lab days. The mapping between the two vocabularies, one reason per row, is at the top of the script (`ACTION_SHEETS`, `CASE_RULE`, `DOCUMENT_SHEETS`).

## 0. What changed since the first version of this check

The rules were changed and the prototype run again. 5 of 233 documents moved.

| case | invoice | net | was | is | reason | key | does the key agree with the move? |
|---|---|---|---|---|---|---|---|
| D2-022 | 2026/0418 | EUR 2,875.00 | A | 0 | unsure_reading | propose_post | no, the key posts it once a person has confirmed the reading |
| D2-033 | RG2026/10603 | EUR 14,700.00 | A | 0 | parked_on_order | propose_post | no, the key posts it |
| D2-038 | F-26-00731 | (none) 4,980.00 | A | 0 | missing_fields | return_to_supplier 7.3 | yes |
| D3-035 | 5104388 | DKK 85,600.00 | F | 2 | already_in_sap | stop_duplicate 7.9 | yes |
| D4-006 | VS/26/01931 | EUR 1,140.00 | A | 0 | parked_on_order | propose_post | no, the key posts it (the key is doubtful here) |

|  | first run | now |
|---|---|---|
| rows that agree (accepted), same mapping for both | 165 of 211 (78.2 %) | 164 of 211 (77.7 %) |
| documents on sheet A | 30 | 26 |
| of those, the key would not post | 7 of 30 (23.3 %) | 6 of 26 (23.1 %) |
| documents the key posts that are on sheet A | 23 of 32 (71.9 %) | 20 of 32 (62.5 %) |

- **Saved:** 1 wrong document taken off sheet A (D2-038, no currency printed), and D3-035 is now stopped as already in SAP instead of by luck.
- **Cost:** 3 documents the key posts now wait on sheet 0 (D2-022, D2-033, D4-006), worth EUR 18,715.00 net. D2-022 is a fair price: the specialist confirms that scan too. D4-006 is arguably right to wait. D2-033 is a plain false alarm.
- **Sheet A lost more good documents than bad ones.** Of the new checks only the currency one stopped a wrong document in this lab. The others guard against cases this lab does not have on sheet A.

## 1. What could be joined

|  | count |
|---|---|
| emails in the key | 179 |
| emails with at least one row | 177 |
| rows of the prototype | 233 |
| rows joined to an invoice or credit note of the key | 127 |
| rows joined to an invoice for another group company (the key has a document, no fields) | 3 |
| rows joined to a document that is not an invoice | 81 |
| **rows joined** | **211** |
| rows the key does not list | 22 |
| invoices and credit notes in the key | 128 |
| of those, without a row | 1 |
| documents in the key (a PDF and its XML count once) | 210 |

- **Not in the prototype's output:** D2-002, D4-020. Each shares its Message-ID with another email of the key (D1-003 = D2-002; D3-045 = D4-020); the reader reads such an email once, and its rows carry the arrival time of one of the two. The key asks for exactly that (link to the first case), so nothing is lost. Invoice without a row for this reason: 1260046935 (D2-002).
- **Rows the key does not list:** all 22 are the text of an email whose attachments are the listed documents. They went to sheet 1 (12) and sheet 0 (10). They are left out of the agreement figures.

## 2. Agreement

Three readings of "agrees", from hard to lenient:

- **first choice**: the sheet carries out the key's own decision;
- **accepted**: or one of the alternatives the key accepts;
- **own rules**: or, where the key decides by a rule the prototype leaves out, the sheet is the one SPEC gives for the printed facts. This says the prototype does what it was told, not that a specialist would do the same; for those rows it is high by construction unless the core has a fault.

|  | rows | first choice | accepted | own rules |
|---|---|---|---|---|
| **all joined rows** | 211 | 150 of 211 (71.1 %) | 164 of 211 (77.7 %) | 208 of 211 (98.6 %) |
| invoices and credit notes | 130 | 72 of 130 (55.4 %) | 83 of 130 (63.8 %) | 127 of 130 (97.7 %) |
| other documents | 81 | 78 of 81 (96.3 %) | 81 of 81 (100.0 %) | 81 of 81 (100.0 %) |
| the seven questions cover it | 153 | 145 of 153 (94.8 %) | 151 of 153 (98.7 %) | 151 of 153 (98.7 %) |
| the seven questions cover it (invoices only) | 72 | 67 of 72 (93.1 %) | 70 of 72 (97.2 %) | 70 of 72 (97.2 %) |
| the key uses a rule the prototype leaves out | 51 | 0 of 51 (0.0 %) | 8 of 51 (15.7 %) | 51 of 51 (100.0 %) |
| an earlier document of the run took from the PO | 7 | 5 of 7 (71.4 %) | 5 of 7 (71.4 %) | 6 of 7 (85.7 %) |

The three groups do not overlap; a row touched by consumption is counted only there. Of its 7 rows the consumption changes the sheet of 2: D2-032 (2026-0481) is F, alone it would be A; D4-006 (VS/26/01931) is 0, alone it would be A.

The high figure for other documents is easy to get: any mail that is not an invoice belongs on sheet 1, whatever the key does with it next.

## 3. Key decision against prototype sheet

Invoices and credit notes:

| key decision | A | B | C | D | E | F | 0 | 1 | 2 | 3 | all |
|---|---|---|---|---|---|---|---|---|---|---|---|
| propose_post | 20 | 1 |  |  | 1 | 2 | 3 |  |  | 5 | 32 |
| to_approve 6.1 |  |  |  |  |  |  |  |  | 1 | 9 | 10 |
| review_desk | 1 |  |  |  |  | 1 | 3 |  | 1 | 3 | 9 |
| credit_note_rules |  |  |  |  |  |  | 6 |  |  | 2 | 8 |
| stop_iban_mismatch |  |  |  |  |  |  | 4 |  |  | 3 | 7 |
| link_to_first_case |  |  |  |  |  |  |  |  | 7 |  | 7 |
| stop_duplicate 7.9 |  |  |  |  |  |  |  |  | 4 |  | 4 |
| park_and_ask 3.1 |  |  | 1 | 1 |  | 2 |  |  |  |  | 4 |
| door2 |  |  |  |  |  |  |  |  | 4 |  | 4 |
| park_and_ask 1.1 |  | 4 |  |  |  |  |  |  |  |  | 4 |
| return_to_supplier 7.6 |  |  |  |  |  |  |  |  |  | 4 | 4 |
| intercompany_path | 1 | 1 |  |  |  |  |  |  |  | 2 | 4 |
| park_and_ask 2.11 |  |  |  |  |  | 3 |  |  |  |  | 3 |
| park_and_ask 4.4 |  |  |  | 2 | 1 |  |  |  |  |  | 3 |
| ask_sourcing_no_return |  | 1 |  |  |  |  | 1 |  |  | 1 | 3 |
| park_and_ask 4.2 | 2 |  |  |  |  |  |  |  | 1 |  | 3 |
| return_to_supplier 7.18 |  |  |  |  | 1 | 1 |  |  |  | 1 | 3 |
| forward_to_other_company |  |  |  |  | 1 |  |  |  |  | 2 | 3 |
| return_to_supplier 7.13 |  |  |  |  |  |  |  |  |  | 2 | 2 |
| return_to_supplier 7.3 |  |  |  |  |  |  | 1 |  |  | 1 | 2 |
| return_to_supplier 7.4 | 1 |  |  |  |  |  |  |  |  |  | 1 |
| park_and_ask 2.6 |  |  |  |  | 1 |  |  |  |  |  | 1 |
| ask_sourcing_currency 2.7 |  |  |  |  |  |  | 1 |  |  |  | 1 |
| return_to_supplier 7.15 |  |  |  |  |  |  |  |  |  | 1 | 1 |
| to_approve |  |  |  |  |  |  |  |  |  | 1 | 1 |
| return_to_supplier 7.5 |  |  |  |  |  |  |  |  |  | 1 | 1 |
| vendor_master_request | 1 |  |  |  |  |  |  |  |  |  | 1 |
| vendor_master_request 5.6 |  |  |  |  |  |  |  |  |  | 1 | 1 |
| return_to_supplier 7.1 |  |  |  |  |  |  | 1 |  |  |  | 1 |
| return_to_supplier 7.2 |  |  |  |  |  |  |  |  |  | 1 | 1 |
| park_and_ask 3.1 2.3 |  |  | 1 |  |  |  |  |  |  |  | 1 |
| **all** | 26 | 7 | 2 | 3 | 5 | 9 | 20 |  | 18 | 40 | 130 |

Other documents:

| key label and decision | 0 | 1 | all |
|---|---|---|---|
| Not an invoice: backup |  | 17 | 17 |
| Advertising: no_action_advertising |  | 14 | 14 |
| Other: review_desk | 4 | 8 | 12 |
| Reminder: door2 | 1 | 9 | 10 |
| Payment question: door2 | 1 | 7 | 8 |
| Not an invoice: keep_not_an_invoice |  | 5 | 5 |
| Suspicious: report_phishing | 4 | 1 | 5 |
| Statement: statement_answer |  | 4 | 4 |
| Bank change: bank_change_to_vendor_master | 1 | 2 | 3 |
| Unreadable: return_to_supplier | 3 |  | 3 |

Counted as agreement, but worth knowing: in 31 of the sheet-1 rows the key wants somebody to act (16 door2, 8 review_desk, 4 statement_answer, 2 bank_change_to_vendor_master, 1 report_phishing). Sheet 1 says only "not an invoice".

## 4. Sheet A: every document the key would not post

26 documents are on sheet A. The key posts 20 of them and would not post **6** (23.1 %), worth EUR 25,880.00, GBP 5,390.00, ZAR 236,000.00 net.

| class | count |
|---|---|
| (a) prototype wrong under its own SPEC | 0 |
| (b) the key uses a rule out of scope | 6 |
| (c) consumption across days | 0 |
| (d) the key is doubtful | 0 |

| case | invoice | net | class | key | rule left out | why it reached A |
|---|---|---|---|---|---|---|
| D1-014 | 2026-0472 | EUR 4,600.00 | b | return_to_supplier 7.4 | buyer name or VAT | buyer printed as 'Torvale Ingredients Belgium NV' (previous owner); the VAT number is ours, so station 4 recognises the company and nothing looks at the name |
| D2-029 | HT-2026-0322 | EUR 3,460.00 | b | park_and_ask 4.2 | two-way limit | EUR 3,460.00 on an item without receipt obligation; above EUR 3,000 Operations must confirm the delivery first |
| D3-020 | ICR-2026-0031 | EUR 17,820.00 | b | intercompany_path | intercompany | sold by Northwind Deutschland, a group company; receipt and price are right, the path is not |
| D3-022 | QIT-INV-000806 | GBP 2,450.00 | b | park_and_ask 4.2 | two-way limit | GBP 2,450.00 on an item without receipt obligation; above GBP 2,000 Operations must confirm the delivery first |
| D3-030 | SI-008841 | GBP 2,940.00 | b | vendor_master_request | vendor blocked or not set up | vendor V1305 is blocked for posting; the `vendors` table has no such field, so the core cannot know |
| D3-036 | INV00045871 | ZAR 236,000.00 | b | review_desk | invoice date | dated 2026-12-19, received 2026-12-09; no station looks at the date |

**Class (a) is empty.** How that was tested: the script holds a second, independent version of SPEC sections 4 and 5 and runs it twice on the SAP tables: on the values as read (which carry the reader's doubts) and on the values the key says are printed. It gives the prototype's sheet for 127 of 127 (100.0 %) invoices and credit notes on the values as read and for 125 of 127 (98.4 %) on the printed values; and A for 26 of the 26 on sheet A. It ignores units of measure and tells a surcharge line by its words, so it is a check on the result, not on every clause. It was rewritten for the final SPEC and matched on its first run (three small rules added to both later changed nothing), but its author had already seen the results.

| case | invoice | prototype | second version on the printed values |
|---|---|---|---|
| D2-022 | 2026/0418 | 0 | A |
| D4-016 | 880061472026 | 0 | 3 |

### The last checks before sheet A, one by one

| check | held back | rightly (key does not post) | needlessly (key posts) |
|---|---|---|---|
| no currency printed | 1 | D2-038 |  |
| key field marked unsure | 1 |  | D2-022 |
| supplier not confirmed | 0 |  |  |
| possible duplicate | 0 |  |  |
| parked invoice claims the order | 2 |  | D2-033, D4-006 |
| bank account not on record | 2 | D1-006, D2-014 |  |

"Held back" = the document would be on A without the last checks. The bank account check already existed in the first version.

### Two documents checked again

- **D3-035 is fixed.** 5104388 (DKK 85,600.00) is on sheet 2, matched to the paid document of 2026-11-04 through the CO prefix. Judged alone, without the rest of the run, it is also 2, so it no longer depends on D3-004. One gap in the row: the sentence and the evidence do not show SAP's own number CO5104388, only the supplier's, so a clerk who searches SAP for 5104388 finds the returned row first.
- **D4-022 is now visible.** AM-26-3170 stays on F (its order is used up), but the row names the earlier invoice AM-26-3107 (posted, same date, same gross EUR 3,717.12). The sentence the clerk reads: "Pedido 4500033177 (posición 10) agotado: pedido 3.072,00, ya facturado 3.072,00; esta factura (3.072,00) no cabe. Puede ser un duplicado de la factura AM-26-3107 de SAP: compruébalo antes de ampliar el pedido." It still counts as a disagreement below, because the key sends it to a person or stops it as a duplicate, and 'who acts' on F is the requester or buyer, not AP. Rows with this warning in the whole run: 1 (D4-022), so it raised no false alarm.

### What got worse, or stays open

- **A corrected invoice is now stuck.** F-26-00731 came without a currency (D2-038, now rightly on 0) and again corrected (D4-028). The corrected one is on sheet 2 as a repeat of the first. Before, one copy was on A; now none is. If the clerk returns the first and drops the second as a repeat, the carrier is not paid. D3-044 and D4-034 are the same pattern.
- **A false alarm by the parked check.** D2-033 (EUR 14,700.00) waits because of a parked invoice of EUR 9,000.00, which is exactly the value of line 20, a locked line this invoice does not bill. The check compares whole orders because the parked row names no line.
- **Closed:** PO 4500033250 is no longer over-claimed: EUR 3,420.00 on A plus EUR 3,420.00 parked, against an order of EUR 6,840.00.

### What each left-out rule would have stopped on sheet A

Each rule was run on the sheet-A rows with the lab's master data. "Needlessly" = the key posts that document.

| rule | stopped rightly | cases | stopped needlessly | cases | net kept off A |
|---|---|---|---|---|---|
| two-way limit | 2 | D2-029, D3-022 | 0 |  | EUR 3,460.00, GBP 2,450.00 |
| buyer name or VAT | 1 | D1-014 | 0 |  | EUR 4,600.00 |
| vendor blocked for posting | 1 | D3-030 | 0 |  | GBP 2,940.00 |
| intercompany | 1 | D3-020 | 0 |  | EUR 17,820.00 |
| invoice date in the future | 1 | D3-036 | 0 |  | ZAR 236,000.00 |

Together they stop 6 of the 6. Tolerance and standing approval are missing from this list because they work the other way: they would bring more documents to posting (section 5).

## 5. Every other disagreement

41 rows outside sheet A do not carry out the key's decision or an accepted alternative. 38 of them come from a rule the prototype leaves out, and are where SPEC puts them. The other 3 are good invoices held back by the prototype's own new checks.

The key posts 9 of them (D1-003, D2-019, D2-022, D2-033, D3-003, D4-003, D4-006, D4-007, D4-017); the other 32 it does not post either, so nothing is posted wrongly from the sheet itself, but the row asks for the wrong next step. D4-022 on F could end in paying twice if the PO were simply increased; its row now warns against that.

**credit note matching** (8)

- credit note: parked by SPEC, never on A. D1-013 -> 0, D2-021 -> 3, D2-026 -> 0, D3-008 -> 0, D3-027 -> 3, D4-005 -> 0, D4-018 -> 0, D4-021 -> 0

**approval (standing approval)** (4)

- D1-003 1260046935: sheet 3, key `propose_post`. Sheet 3 asks for approval; the specialist posts under the standing approval.
- D2-019 EN-2026-0131-NWF: sheet 3, key `propose_post`. Sheet 3 asks for approval; the specialist posts under the standing approval.
- D3-003 1260047290: sheet 3, key `propose_post`. Sheet 3 asks for approval; the specialist posts under the standing approval.
- D4-003 EN-2026-0142-NWF: sheet 3, key `propose_post`. Sheet 3 asks for approval; the specialist posts under the standing approval.

**buyer name or VAT** (4)

- D2-032 2026-0481: sheet F, key `return_to_supplier 7.18`. The order was taken by D1-014, which the key returns; buyer VAT number missing.
- D3-017 2026-0486: sheet E, key `return_to_supplier 7.18`. Buyer VAT number of NL01 on a BE01 invoice: stopped on E, 'PO of another company'.
- D3-029 KH0045319: sheet 3, key `return_to_supplier 7.5`. Buyer printed as the sister brand; no PO, so sheet 3.
- D4-014 2026/0471: sheet 3, key `return_to_supplier 7.18`. Old buyer name and no buyer VAT number; no PO, so sheet 3.

**buyer outside our companies** (3)

- D2-040 A/2026/1207: sheet E, key `forward_to_other_company`. For Northwind LLC (US); E because its PO is not in SAP.
- D3-042 TF/INV/1052: sheet 3, key `forward_to_other_company`. For a South African sister company; no PO, so sheet 3.
- D4-031 QIT-INV-000815: sheet 3, key `forward_to_other_company`. For the Irish sister company; no PO, so sheet 3.

**held back by the new last checks** (3)

- D2-022 2026/0418: sheet 0, key `propose_post`. Poor scan with net amount and supplier VAT marked unsure; read correctly. The specialist posts it once a person has confirmed those fields, so the detour is short.
- D2-033 RG2026/10603: sheet 0, key `propose_post`. Held for a parked invoice on the same PO, but that one bills line 20, which is locked; line 10, billed here, has its whole receipt free.
- D4-006 VS/26/01931: sheet 0, key `propose_post`. Held for a parked invoice that already claims the rest of the order; the key posts it, but its author admits the order was over-billed (day-5 notes).

**intercompany** (3)

- D2-050 IC-US01-2026-0467: sheet B, key `intercompany_path`. Group company invoice with a gap of USD 120.00: B.
- D4-026 ICR-2026-0038: sheet 3, key `intercompany_path`. Group company invoice without PO: 3.
- D4-045 NWZA-IC-0063: sheet 3, key `intercompany_path`. Group company invoice without PO: 3.

**bank account on a document without PO** (2)

- D3-018 RE-2026-09034: sheet 3, key `stop_iban_mismatch`. New bank account; no PO, so sheet 3 with 'bank account differs' shown.
- D4-015 HT-2026-0341: sheet 3, key `stop_iban_mismatch`. New bank account; no PO, so sheet 3 with 'bank account differs' shown.

**corrected resubmission** (2)

- D4-028 F-26-00731: sheet 2, key `park_and_ask 4.2`. The corrected copy is filed as a repeat of D2-038, which now waits on sheet 0 for its missing currency: neither copy is on its way to posting.
- D4-034 D26.10561: sheet 2, key `to_approve 6.1`. The corrected copy (now dated) is filed as a repeat of D3-044, which waits on sheet 3.

**duplicate beyond vendor + number** (2)

- D2-030 HB-10422: sheet 2, key `review_desk`. A genuine new invoice (other date, amount and PO) carries the number of a paid one and is filed as already in SAP: it would not be paid until somebody looks.
- D4-022 AM-26-3170: sheet F, key `review_desk`. A second bill for a posted invoice, under a new number; sheet F asks for a PO increase, and granting it pays twice. The sheet is still F, but the row now warns of the duplicate and names the earlier invoice.

**invoice arithmetic** (2)

- D1-016 KH0045279: sheet 3, key `return_to_supplier 7.13`. Lines add up to 787.00, the net says 877.00; it has no PO, and SPEC compares lines with net only at the match (station 5).
- D4-033 TF/INV/1061: sheet 3, key `return_to_supplier 7.13`. 3 x 4,350.00 billed as 13,500.00; it has no PO, so no quantity or price is compared.

**tolerance** (2)

- D4-007 FV/0471/12/2026: sheet F, key `propose_post`. 22,088 KG billed and received, 22,000 ordered: SPEC says used up; the specialist posts or asks about price.
- D4-017 2026-12-0491: sheet B, key `propose_post`. CHF 140.00 over the PO price goes to purchasing; the specialist posts inside the tolerance.

**vendor blocked or not set up** (2)

- D3-031 AM-26-3244: sheet 3, key `vendor_master_request 5.6`. Vendor not set up for BE01; no PO, so sheet 3.
- D4-040 VS/26/01919: sheet 3, key `stop_iban_mismatch`. Recognised by its bank account as V0618, the inactive double of V1184, so the bank check says 'match' and the warning is lost.

**critical or government vendor** (1)

- D3-014 RG2026/10619: sheet B, key `ask_sourcing_no_return`. Line of 1,000 x 9.45 billed as 9,540.00: B sends the 90.00 to purchasing, in practice the same desk the key names.

**invoice date** (1)

- D3-034 D25.10688: sheet 3, key `review_desk`. 13 months old; no PO, so sheet 3; nobody is told the age.

**minimum legal content** (1)

- D3-044 D26.10561: sheet 3, key `return_to_supplier 7.2`. No invoice date printed; no PO, so sheet 3; nobody is told the date is missing.

**supplier VAT missing** (1)

- D2-037 AM-26-3192: sheet 3, key `return_to_supplier 7.15`. Supplier VAT number missing; vendor found by its bank account; sheet 3.

A further 11 invoices match only an alternative the key accepts, not its first choice: D2-006 (F, key `park_and_ask 3.1`), D2-016 (3, key `ask_sourcing_no_return`), D2-049 (3, key `review_desk`), D3-013 (E, key `park_and_ask 4.4`), D3-023 (F, key `propose_post`), D3-028 (E, key `propose_post`), D4-002 (3, key `review_desk`), D4-004 (3, key `propose_post`), D4-016 (0, key `ask_sourcing_no_return`), D4-039 (3, key `return_to_supplier 7.3`), D5-002 (F, key `park_and_ask 3.1`).

## 6. Reading errors

The fields the stations use were compared with the printed values for 127 invoices and credit notes (number, amounts, currency, VAT numbers, bank account, names, PO numbers, line quantities, prices and amounts).

- Differences: 6. 6 are account numbers of suppliers without an IBAN, which the key does not record and the reader reads as printed.
- Other differences: 0.
- The second version of the stations was run once on the printed values and once on the read values. Sheets that change: **2** (D2-022: A with the printed values, 0 as read; D4-016: 3 with the printed values, 0 as read).
  D4-016: the reader gave the document type with confidence 0.8, under the 0.90 limit; its type and fields are right. D2-022: the reader marked vendor_vat, net_amount, tax_amount as unsure; the values are right.
- Prototype against the second version on the same read values: 0 different.

## 7. What this check cannot show

- The emails are invented and clean. Real scans, layouts and mail chains are harder; the reading figures will be lower.
- SAP is invented and small. Units, partial reversals, limit items and several receipts per line hardly occur, so those clauses of SPEC are nearly untested here.
- One family of models wrote the mail, wrote the key and read the mail. Shared blind spots do not show.
- The reader's rules were adjusted after looking at these same emails (`reader/EVAL.md`), so its result is optimistic.
- The mix of cases was chosen to be difficult. The share of wrong rows on sheet A is not a forecast for the real mailbox.
- The mapping between the two vocabularies is a judgement. It is written out in the script so it can be disputed row by row.
- The key itself is unsure in many cases; its author lists them in the day notes.
