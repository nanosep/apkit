# Open questions: what only the work computer can answer

Written at home, where SAP and the real mailbox cannot be seen. Each question says how to find the answer and what changes depending on it. Fill in the **Answer** lines during phase 0 (see `CLAUDE.md`). Write "not found: looked in …" where something does not exist. No real values here: names of systems, tables and columns are fine; vendor names, amounts and document numbers are not.

Questions marked **Nano** are decisions, not facts: ask.

## A. The computer

**1. What can run here?**
How to find out: `python tools\discover.py`.
What changes: with Python and openpyxl the kit runs as it is. Without the right to install packages, check which of the needed ones are already there; the core needs only the standard library and openpyxl. Without Python at all, stop and tell Nano: the core would have to be rewritten as Excel macros, which is a different project.
**Answer:**

**2. Where may the prototype keep its files, and where do the finished workbooks go?** (Nano)
What changes: nothing in the code; a path in the daily command.
**Answer:**

## B. The invoices

**3. Where are the incoming invoices, physically?**
A shared mailbox in Outlook, a folder of saved files, a document library, a table from a tool that already reads them? How many arrive per day?
How to find out: ask Nano; look at one day's worth.
What changes: the input adapter. A folder of `.eml` or PDF files goes straight to the kit's reader. A mailbox needs an export step first (by hand at the beginning).
**Answer:**

**4. Does a reading step already exist, and what does it output?**
Nano said the mailbox is already opened and the invoices and text are read. Find that output: which fields, in what format, per document or per email, with or without confidence, with or without invoice lines.
How to find out: look at its output for five different documents; compare field by field with table `invoices` in `contracts\tables.json`.
What changes: if it already gives supplier, number, dates, amounts and purchase-order numbers, write a mapping and use the kit's reader only for what is missing (document type and its confidence, freight, line kinds, position per line). If it gives only text, the kit's reader does the whole job.
**Answer:**

**5. Which AI may read real invoices on this computer?** (Nano)
What changes: `reader\model.py` has one small function to replace. Options in order of least effort: the `claude` command line already used by the kit; another approved service with an API; no model at all for now (then only documents whose data is already structured can be processed, and the rest go to sheet 0).
**Answer:**

## C. SAP

**6. Where does the count of 1,711 invoices in six classes come from?** (Nano)
A report, a spreadsheet, a query? Is it today's backlog or the inflow of a period? Does it list the invoices one by one with their purchase order?
What changes: it is the answer sheet for phase 2. If it lists invoices, the comparison is row by row. If it is only six totals, the comparison is by totals and weaker. It also tells how each class was defined, which may differ from `SPEC.md`.
**Answer:**

**7. How can purchase-order data be read?**
Try in this order and stop at the first that works and is fresh enough:
1. A data warehouse or reporting layer that already holds purchase orders, goods receipts and invoices (ask Nano which exist; a table that is a day old is fine for a daily run).
2. List exports a person can already run and save to Excel (purchase orders by vendor or number, purchase-order history, vendor invoices).
3. Table display with export.
4. Scripting, only to repeat an export that works by hand.
How to find out: ask Nano what is used today for this kind of analysis; `tools\discover.py` reports what is installed.
What changes: which mapping files in `adapters\work\mappings\` are finished, or whether a query replaces them.
**Answer:**

**8. Which columns carry the facts the stations need?**
For ten purchase orders that a person knows well, find in the chosen source: ordered quantity and value per item; received quantity and value; invoiced quantity and value; whether a receipt is required before invoicing; deleted or blocked items; service items and their entry sheets; value-limit (framework) items; requisitioner, purchasing group, plant.
How to find out: export those ten and read them next to the SAP screens with the person.
What changes: the mapping files, and the list of assumptions in each template (each is written there with the check that verifies it).
**Answer:**

**9. How do history rows show reversals and returns?**
The core expects a reversal as a row with negative quantity and value. Find how the source marks them (a sign, a debit/credit flag, a movement type).
What changes: one transform in the history mapping. Getting this wrong makes every "received" figure wrong, so check it on a purchase order that has a known reversal.
**Answer:**

**10. Where are invoices that SAP already holds, and in which statuses?**
The core needs posted, paid, parked, blocked, reversed and returned ones, with the supplier's invoice number as stored. Find whether parked invoices are in the same source as posted ones.
What changes: the `sap_invoices` mapping; station 2 (already in SAP) depends on it.
**Answer:**

**11. How is the supplier recognised?**
The core looks for the supplier by VAT number, then bank account, then name. Find where the vendor master holds VAT numbers and bank accounts and whether they can be exported.
What changes: a lot. An invoice with a PO whose supplier is not recognised goes to sheet 0 (`vendor_unknown`), and a ready invoice whose printed bank account is not on the record goes to sheet 0 (`bank_account_differs`). Without VAT numbers suppliers are found by name only, which is weaker; without bank accounts on record the bank check says `no_record` and protects nothing. Count how many documents of the phase-1 sample land on sheet 0 for these two reasons and report it.
**Answer:**

**12. Do parked invoices count as "already invoiced" on a purchase order?** (Nano, with the team)
The default shows them and does not count them (`count_parked_as_invoiced` in the config).
**Answer:**

**16. Can the SAP user the prototype runs under post anything?** (Nano)
The kit's guard refuses every transaction that is not on its read-only list, but it only sees calls made through it. The real protection is a SAP user that cannot post.
How to find out: ask Nano which user will be used and what it is allowed to do; if a display-only role exists, ask for it.
What changes: with a display-only user, scripted exports are safe to automate. With a user that can post, keep scripting to exports a person starts and watches, and never leave it running unattended.
**Answer:**

**17. Which unit codes mean the same?**
The core compares quantities only when the invoice's unit and the order's unit are equal after mapping through a table of equivalent codes (`unit_synonyms` in the config; the built-in groups are in `SPEC.md` section 8). E-invoices print UN/ECE codes (`H87`, `C62`), SAP prints its own (`ST`, `EA`, `PC`, and language-dependent ones).
How to find out: list the distinct units in `po_items` and in the `invoices` of the sample; every pair that means the same and is not in the table is added to the config.
What changes: without it, correct invoices are compared on values only and more of them need a look.
**Answer:**

**18. Does accounts payable put a prefix in front of the supplier's invoice number when it books a reversal or a correction?** (Nano, with the team)
The config key `sap_reference_prefixes` (default `RE`, `CO`, taken from the earlier design) makes station 2 recognise such a booking as the same invoice.
How to find out: ask the team; look at the reference field of ten reversed or corrected invoices.
What changes: the list in the config. An empty list switches the rule off.
**Answer:**

**19. How often do invoices print the position of the order on each line?**
The core ties each invoice line to an order item by the printed position, else by a unique price, else by a unique text. When none works and the order has several items, the invoice can reach sheet A only if it bills exactly everything available; otherwise it goes to sheet 0 (`lines_not_matched`).
How to find out: after phase 1, count results by `match_basis` and `paired_by`, and count `lines_not_matched`.
What changes: if many correct invoices end there, the pairing needs another rung (material number, order text in another language) before the tool is useful. Report the counts; do not add a rung without Nano.
**Answer:**

## D. Meaning

**13. What does "freight" mean here?** (Nano)
Invoices from carriers, freight lines on goods invoices, or both? Are freight costs booked against framework purchase orders with a value limit?
What changes: today freight is a tag on every row and a view of sheet 3. If carriers bill against framework purchase orders, many "PO used up" rows (sheet F) will be carriers: count them before changing anything.
**Answer:**

**14. In which language does the team want the workbook?** (Nano)
`language` in the config: `es` or `en`. The workbook is for the accounts-payable team in India, so the brief assumes `en`. Confirm.
**Answer:**

**15. Which kinds of purchase order exist here that `SPEC.md` does not describe?**
Scheduling agreements, consignment, third-party, subcontracting, invoicing plans, evaluated receipt settlement, anything else.
How to find out: count purchase-order items by category and type in the source.
What changes: each unknown kind is sent to sheet 0 with a clear reason until the spec covers it. Do not let it fall into A to F by accident.
**Answer:**

**20. Where are invoices stored once they leave the mailbox, if anywhere?** (Nano)
Nano is not sure this is settled. Is there an archive, a document library, an attachment to the SAP document, or nothing yet?
How to find out: ask Nano and the team; follow one posted invoice back to its file.
What changes: nothing in this prototype, which only reads. Write down what exists; do not design storage.
**Answer:**

**21. Which real cases do the stations not cover?**
The stations were designed at home from six classes Nano gave (A to F) and from invented mail. Nano does not rule out a station more, or a station fewer.
How to find out: on the real sample of phase 1, list the kinds of case that land on "0 Look at by hand", or on a tab where the team would not expect them, as counts by kind.
What changes: each kind is a proposal to Nano for a new station, a new reason or a removed one. See "Who may change what" in `CLAUDE.md`.
**Answer:**


## E. Known limits, decided on purpose

These rules of the earlier design are **not** in this prototype. On invented mail with a known answer, they explain every document that reached sheet A and that a senior specialist would not post (7 of 30 there; the mail was built to be hard, so this is not a forecast). They are the candidates for the next version, in this order of how many they would have stopped: the amount above which a purchase order without receipt obligation still needs someone to confirm delivery; the buyer's name on the invoice; a blocked vendor; an intercompany invoice; an invoice dated in the future. Tolerances for price and quantity, tax codes, approval routes for invoices without a purchase order and the matching of credit notes are also out. Do not add any of them here: collect, during phases 2 to 4, the real cases that would have needed them, as counts by kind.
