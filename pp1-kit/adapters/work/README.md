# Connecting the prototype to the real SAP data

For the Claude Code that works on the company computer. The core needs the tables in `contracts/tables.json`. This folder turns whatever SAP export exists into those tables.

**First rule: assume nothing about SAP until you have looked at a real export.** The mappings here were written on a computer without SAP. Every one is a template, and every statement about SAP in it is an assumption with a check beside it.

**Limits that never move.** Nothing is posted, changed or created in SAP. Nothing is sent to anyone. Real data stays on this computer: keep it in a folder outside any synchronised or shared place, and never copy real rows into this kit, a test or a message. A dry run prints real rows; confirm with the user that company rules let you see them, and until then use `--rows 0`. Errors still quote single cells.

## Order of work

1. Run `python tools/discover.py` and read the report. Ask the user the questions at its end.
2. Choose a source, in this order:
   1. **A data warehouse table** (for example Snowflake), if one exists and is fresh enough. Ask when it was last loaded: a receipt posted this morning that is missing there puts an invoice on sheet D by mistake. Query it read-only, save the result as `.csv` and load that with a mapping.
   2. **List exports** a person runs in SAP and saves to a file (ME2N, ME80FN, MIR5, FBL1N).
   3. **Table display** (SE16N) exported to a file, if the user is allowed to open it.
   4. **Scripting**, only to repeat an export a person can already do by hand, and only through `sap_guard.py`.
3. For each table: dry run, repair the mapping, dry run again, check (below), confirm, write.

| Table | Try first | Otherwise |
|---|---|---|
| `po_items` | `po_items.me2n.json` | `po_items.ekpo_ekko.json` |
| `po_history` | `po_history.me80fn.json` | `po_history.ekbe.json` |
| `sap_invoices` | `sap_invoices.mir5.json` plus `sap_invoices.fbl1n.json` with `--append` | `sap_invoices.rbkp_rseg.json` plus FBL1N |
| `vendors` | `vendors.list.json` | `vendors.lfa1_lfb1_lfbk.json` |
| `companies` | `companies.t001.json` | type the few rows by hand |

Exports must cover **every** PO and vendor of the run, not only open ones. A list cut off at its hit limit looks complete and sends invoices to the wrong sheet. Compare the row count with what SAP shows.

## From export to table

```
python adapters/work/table_from_export.py --mapping adapters/work/mappings/po_items.me2n.json --export "C:\data\me2n.xlsx" --dry-run
python adapters/work/table_from_export.py --mapping ... --export ... --out "C:\data\tables\po_items.json"
```

A second file goes in with `--join ekko="C:\data\ekko.xlsx"`. `--append` adds to a table already written and refuses rows that are already there.

Read the dry run from top to bottom:

1. **Header row**: is it the right one?
2. **Numbers and dates**: `eu` is 1.234,56 and `us` is 1,234.56. When the file cannot tell (`1,000` alone), the loader stops and asks for `number_format` or `date_format`.
3. **Columns**: for each `NOT FOUND`, find the real title under "columns the mapping does not use" and put it in the `from` list. If the column is not in the file at all, change the SAP layout and export again. Do not make a field optional to silence the message, unless the contract allows null and you have told the user what is lost.
4. **Lines left out**: every reason and count must make sense to you.
5. **First rows**: compare two or three with the SAP screen.
6. **Problems**: each names file, row and column. While there is one, nothing is written.

When it is right, change `status` from `TEMPLATE...` to `CONFIRMED <date>, against <file>`. A template refuses to write a table. Keep a copy of the template you changed under a new name if two sources stay in use.

## Checking a finished table

1. `python contracts/validate.py po_items "C:\data\tables\po_items.json"` must say VALID. That proves the shape, not the meaning.
2. Go through `_assumptions` in the mapping and do each check. Write the outcome beside it.
3. **Ten purchase orders a person knows well.** Ask for: one fully received and invoiced, one received in part, one with nothing received, one service PO, one limit PO, one with a cancelled receipt, one with a credit note, one in another currency, one deleted, one priced per 100 or 1000. For each, compare with ME23N and its history tab: ordered value, price per piece, received quantity and value, invoiced quantity and value. All ten must agree to the cent before anyone uses the workbook.
4. Five invoices known to be paid, parked, blocked, cancelled and a credit note must have the right status in `sap_invoices`.

## Mapping format

One JSON file. Keys that start with `_` are comments. An unknown key is an error, so a typo cannot hide.

| Key | Meaning |
|---|---|
| `table` | contract table it feeds |
| `status` | `TEMPLATE...` or `CONFIRMED...` |
| `format`, `delimiter`, `encoding`, `sheet` | only when detection is wrong; `format` is `bordered`, `tab` or `csv` |
| `header_search_rows` | how far down to look for the header (50) |
| `number_format`, `date_format` | `auto`, or `eu` / `us`, or `dmy` / `mdy` |
| `row_key` | fields that every data row has; a row without them is a total (left out) or a problem |
| `keep_rows`, `skip_rows` | lists of `{"why": "...", "when": condition}` |
| `merge_rows_by`, `merge_pick` | rows with the same key become one; different values are a problem unless `merge_pick` says `min`, `max` or `first` |
| `joins` | further files, see below |
| `fields` | one entry for every contract field |

**A field** has one of these sources:

- `"from": ["LIFNR", "Vendor", "Proveedor"]`: the first title found wins. Case, accents, spaces and punctuation do not matter. `"Currency#2"` is the second column with that title. `"ekko:LIFNR"` is a column of a joined file.
- `"constant": null`
- `"concat": [["NAME1"], ["NAME2"]]` with an optional `"separator"`
- `"collect": [["lfbk:IBAN"], ["lfbk:BANKN"]]`: all different values, for list fields
- `"rules": [{"when": condition, "then": value}, ...], "else": value`: first match wins; `"else": "!error"` stops on anything unforeseen

**A condition** is `{"from": [...]}` with `"in": [...]`, `"not_in": [...]`, `"empty": true/false` or `"negative": true/false`. A list of conditions means all of them.

**Changes to the value**, applied from the contract's type without asking (numbers, dates, X flags), plus:

| Setting | Effect |
|---|---|
| `"transform"` | `strip_zeros`, `upper`, `text`, `abs`, `negate`, `invert` (flag); one or a list |
| `"split"` | `{"separator": "/", "part": 0}` or `{"regex": "^(\\S+)"}` |
| `"lookup"` | `{"1": "GR", "2": "IR"}`; other values are a problem unless `"lookup_default"` is given |
| `"signed_by"` | `{"from": ["SHKZG"], "positive": ["S"], "negative": ["H"]}` |
| `"multiply_by"`, `"divide_by"` | other columns, for example the price unit |
| `"null_when"`, `"null_when_same_as"` | null on a condition, or when equal to another column |
| `"pick"` | `min`, `max` (dates) or `first`, when a joined file has several values |
| `"optional"`, `"if_missing"` | the column may be absent; value to use then |

**A join**: `{"on": [{"main": ["EBELN"], "join": ["EBELN"]}], "optional": true, "unmatched": "null"}`. Leading zeros do not matter in the key. Without `unmatched: null`, a row with no partner is a problem. `"mode": "expand"` gives one row per partner; `"group_by"` with `"sum"` adds partners up first, and the sum is read as `"rseg:=NET"`.

## What the loader does not do

- Lists where one record takes two lines, or where the vendor stands in a heading above its rows. Use a one-line ALV layout.
- Cells left blank because they repeat the value above. Switch that off in the SAP layout.
- Old `.xls` files and web pages saved as `.xls`. Open them in Excel and save as `.xlsx`.
- Titles cut short by a narrow column. Widen the column or add the short title to `from`.
- Values Excel has already damaged: lost leading zeros in company codes, long account numbers turned into 1,2E+15. Format such columns as text. Shortened document and vendor numbers are caught; account numbers are not.
- Converting currencies.

## Scripting SAP GUI

`sap_guard.py` is the only file that may touch SAP. It allows a short list of display and list transactions and tables, filling selection fields, F8 once, and an export to a new file. It refuses everything else and logs each step.

The part that drives SAP (`GuardedSession`) is **UNTESTED: written without access to SAP**. The first run needs a person watching, on a selection of one PO. Expect wrong field ids: read them from a recording made in SAP GUI. If the guard refuses something, do not work around it and do not widen its lists on your own; ask the user. The guard only protects what goes through it, so a SAP user without posting rights is the real protection.
