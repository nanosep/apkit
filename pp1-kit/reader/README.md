# reader: emails in, `invoices` table out

The only step where a language model works. One call per document, no tools, a fixed answer structure. Everything after it is plain code.

## Run it

From the kit's root folder:

```
python -m reader.read --input <folder with .eml files> --out invoices.json
```

| option | meaning |
|---|---|
| `--model` | default `claude-haiku-5-5` |
| `--cache <dir>` | where the answers are kept; default `reader_cache` beside `--out`. Same model + prompt + content = no new call |
| `--workers N` | documents read at the same time, default 4 |
| `--limit N` | only the first N emails |
| `--backend module:function` | use another model service (below) |
| `--failed-to-sheet-0` | a document without a valid answer becomes an `unreadable` row with the error in `reader_notes` |
| `--per-file <file>` | also write the rows as each file gave them, before copies of one invoice are joined |

Without `--failed-to-sheet-0`, one document without a valid answer (3 attempts) means: nothing is written, exit code 1, the document is named. Run again and only the missing documents are asked.

Needs Python 3.10+, `pymupdf`, `lxml`, and `openpyxl` for Excel attachments. The cache holds what the documents say: treat it like the invoices themselves.

Tests, without any model call: `python -m unittest tests.test_reader`.

## What happens to one email

1. `prepare.py` lists the documents: each attachment, and the email text (`__body__`).
2. Each file is opened in memory. E-invoice data (UBL, CII, also inside a ZUGFeRD / Factur-X PDF) is read by code. A PDF gives its text plus a picture of page 1 and of every page without text. Scans, photos and TIF give pictures. Word, Excel, HTML and text files give text.
3. The model reads the document (`prompt.txt`, `schema.json`). For e-invoice data it is asked only what the data does not say: freight, the kind of each line, purchase orders written in free text, and the totals the PDF page shows (`prompt_xml.txt`, `schema_xml.json`).
4. An answer that breaks the schema is rejected and asked again with the reason. A valid answer that looks misread (a quantity a thousand times off its amount, a bank account whose check digits fail) gets one second look; what comes back is taken as it is.
5. Code adds doubts, never changes a value: net + tax against gross, lines against net, quantity x price against amount, invoice and PO number present in the PDF's text, data against page. A failed check puts the field in `unsure_fields` and a sentence in `reader_notes`.
6. Files of one email that show the same invoice become one row (`merge.py`; its header states exactly when two files count as the same invoice).
7. The table is checked against `contracts/tables.json` and written.

With attachments beside it, the email text gives a row only when the model says it is itself a document (a reminder, a question). Cover notes are counted, not written.

## Swap the backend

A backend is one function: `backend(system: str, content: list, model: str) -> {"text": ..., "cost_usd": ...}`. The exact interface is at the top of `model.py`. Put your function in any importable module and pass `--backend my_module:my_function`, or set `READER_BACKEND`. It must accept PNG images, give the model no tools, and raise `BackendError` when it has no answer. After a swap, read a known set of documents again and compare: accuracy belongs to the model, not to this code.

## What the fields mean

`contracts/tables.json` defines them. Points worth knowing:

| field | note |
|---|---|
| `doc_id` | hash of Message-ID, file name and position in the file. Same email, same id, wherever the file is saved |
| `received_at` | last `Received` header, else `Date`; in UTC |
| `file_name` | two attachments with one name: the second gets `#2`. A file inside an attached email: `message/file.pdf` |
| `doc_type` | `unreadable` with confidence 1.0: code could not open the file, the reason is in `reader_notes`. `other`: pro forma, delivery note, quotation, customs paper, download link... |
| `doc_type_confidence` | the model's own estimate; 1.0 when it comes from e-invoice data |
| `invoice_number` | on a reminder or question: the invoice it talks about, when there is exactly one |
| `po_item` | only when printed words make it a position of the order. The model must copy those words; code drops a number that has only a column head such as "Pos." |
| `conflicting_fields` | where two files of the email, or the data inside a PDF and its own page, show this invoice with different values. Both values are in `reader_notes`: `CONFLICT gross_amount: 9401.00 (a.xml) / 8453.00 (a.pdf)`. Ways of writing do not count: separators, spaces, a VAT number without its country, day and month swapped, the minus of a credit note. When one file lists more PO numbers than the other, that is no conflict: the row gets them all |
| `unit` | as printed; e-invoice data uses codes (`KGM`, `H87`), a PDF may say `KG`, `EA` |
| `unsure_fields` | the model's doubts plus the failed checks of code |
| `read_source` | `xml` also for a PDF whose embedded data was used |

## Known limits

- A joined row takes its fields from the data file. What the data file leaves empty is filled from the other file, and `reader_notes` says so. Lines always come from one file.
- A bank account whose check digits fail is treated as misread, not as a conflict, when another file gives a good one.
- A PDF with e-invoice data inside costs two calls: its page is read too and compared with the data, field by field. The row carries the data; a difference goes to `conflicting_fields`, as between two files (`1270.50 (data in a.pdf) / 1149.50 (page of a.pdf)`).
- An email text beside attachments that is only an unusual cover note may give a row of type `other`. The rule prefers a needless row to a lost question.
- FatturaPA and other XML dialects have no parser; the model reads their XML as text. The signature of a `.p7m` file is not checked.
- Archives (`.zip`), old `.doc` / `.xls`, Outlook `.msg` files and locked PDFs are not opened: they become `unreadable` rows.
- At most 10 page pictures and 60,000 characters per document. When something is cut, `reader_notes` says so.
- An inline picture under 400 pixels on one side counts as a logo; the run prints a NOTE for each.
- A fraudulent copy of a real supplier's invoice reads as an ordinary `invoice`. The reader cannot know the supplier's real bank account; comparing `vendor_iban` with the vendor record can.
- Links are never followed. An invoice behind a link is `other`.
- The model can be wrong without doubt. How often, on invented mail: `EVAL.md`. On real mail: not measured yet.
