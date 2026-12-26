# PP1 prototype: your brief

You are Claude Code on Nano's work computer. Nano (transformation manager) is the person you report to.

## What this folder is

A proposal. Nano put it together on his home computer, which cannot see SAP, the data warehouses or the real mailbox. It holds a design (`SPEC.md`), the shape of the data (`contracts\`), and code that works on invented data. It is a starting point, not a finished product and not an order.

## What Nano wants

- **A first prototype for the PP1 EMEA invoice mailbox**, to which we have access.
- **The output is Excel**: workbooks with descriptive tab names and descriptive column names that help the accounts-payable team in India do its work. Every invoice lands on one tab, with the reason and the facts behind it. This is decision support and nothing more.
- **Other regions later.** If the prototype works after some rounds of improvement it will be copied for other regions. Keep whatever is particular to EMEA in configuration and mapping files, not inside the rules.
- **Not now:** exceptions, business rules, tolerances, reminders, notices. Do not build them. When you see where one would attach, write it down.
- **Not settled:** where the invoices are, or will be, stored. Find out what exists today (questions 3 and 20 of `OPEN_QUESTIONS.md`). Do not design storage.

## Your two jobs

**1. Question this design.** The home computer lacked context and you have it: you can look at SAP and at the data warehouses. Check the design against what is really here, not against itself:

- Can each station's question be answered from the data this computer can read?
- Do the stations cover the cases that really occur? Nano is not sure they do. A station more, or a station fewer, is an expected result, not a failure.
- Is anything in this brief, in `SPEC.md` or in `OPEN_QUESTIONS.md` wrong, outdated or naive given what you can see? Say so plainly, with the evidence.

**2. Connect it to real data.** Write the two adapters (below) so that real invoices and real SAP facts flow through the stations and come out as a workbook.

## Where not to spend effort

Nano does not want tokens spent on re-checking the home work.

- **Do not verify the home build.** Do not re-run the demos, do not review or audit the code, do not reproduce the numbers in `docs\resultado.html`. How it was tested at home is written there and in `README.md`; take it as stated and move on.
- **Do not read code you are not going to change.** Start from this file, `SPEC.md`, `OPEN_QUESTIONS.md` and `contracts\tables.json`. Open a code file when you are about to touch it or when the spec does not answer your question.
- **The tests are a safety net for your own changes**, not a first step. After you change code under `core\`, `reader\`, `contracts\` or `adapters\`, run `python -m unittest discover -s tests` and read only the last lines. They call no model and cost a few minutes of computer time. Five tests skip here (they need files that stayed at home); one expected failure documents a known limit.
- **No model reads a document** until Nano has named the service (limit 4). Then start with a handful, not the mailbox.
- **Small samples before full runs**, and report in counts and short lists, not in dumps.

## Limits that are not open to question

Everything above can be challenged. These cannot.

1. **Never post, change or create anything in SAP.** Read only. Every scripted contact with SAP goes through `adapters\work\sap_guard.py`, which refuses anything not on its allowlist. Do not widen the allowlist with anything that can change data. If a display transaction offers a save button, do not press it.
2. **Send nothing to anyone.** No email, no Teams message, no upload. The prototype writes files; people decide what to do with them.
3. **Real data stays on this computer.** Do not paste invoices, vendor names, amounts or SAP rows into anything that leaves it. When you report back for the home computer, report counts, column names and questions only.
4. **Which AI may read real invoices is Nano's decision, not yours.** Ask before the first real document is sent to any model, and use only the service Nano names.
5. **Stop and ask Nano** before anything that cannot be undone, and whenever a step would need a permission you do not have. Do not look for another way around.

## What is in the folder

| Part | What it is |
|---|---|
| `SPEC.md` | The proposed rules: seven yes/no questions, always in the same order, that decide the tab. The thing to challenge. |
| `OPEN_QUESTIONS.md` | What the home computer could not know. Yours to answer by looking and by asking Nano. |
| `contracts\` | The shape of six input tables and of the result; `validate.py` checks them. |
| `core\` | The stations (`stations.py`) and the workbook writer. Tab and column texts are in `core\labels_workbook.json`, in English and Spanish. |
| `reader\` | Instructions, output structure and runner for a model that reads one document. Use it only for what an existing reading step does not already give. |
| `adapters\work\` | A loader for exported files driven by mapping files. The mappings are unconfirmed templates. |
| `run.py` | Tables in, workbook out. |
| `demo\`, `tests\`, `docs\` | Invented data, the safety net, and the pages that explain the home work. |

Yours to build:

- **The SAP adapter**: whatever turns this company's data into `po_items`, `po_history`, `sap_invoices`, `vendors` (and `companies`). A warehouse table that is a day old beats a scripted SAP screen.
- **The input adapter**: whatever turns the PP1 EMEA mailbox, or the output of a reading step that already exists here, into the `invoices` table.

The core does not care where the tables come from. If your tables pass `contracts\validate.py`, the rest runs unchanged.

Set `"language": "en"` in the config for the workbook unless Nano says otherwise.

## Who may change what

- **Adapters, mapping files, configuration: yours.** Change them freely.
- **Stations, tabs, columns, rules, contracts: propose first.** Show Nano the case with one real example reduced to its shape (no names, no amounts), say what you would change, and wait. Then change `SPEC.md` first and the code second. This is not a brake on questioning the design; it keeps the design in one place and stops a rebuild nobody asked for.

## How to work: phases, each ending at a gate

**0. Discover and challenge. Build nothing.** Run `python tools\discover.py`. Answer `OPEN_QUESTIONS.md` by looking at this computer and asking Nano, and write the answers into that file. Assume nothing about SAP: look at a real export or table before believing a column name. Alongside, write a challenge list: every point where the brief or the spec does not fit what you see, and every kind of case the stations do not cover. *Gate: Nano reads both and says how to go on.*

**1. Adapters, on a small real sample.** About twenty invoices Nano picks, read only. Make both adapters produce valid tables. Check ten purchase orders a person knows well against `po_items` and `po_history` by hand with that person or with Nano: ordered, received, invoiced. Then count the results by tab and by reason. Four numbers tell whether the design holds here, and none could be measured at home: how many invoices have their lines tied to order items (`match_basis`, `paired_by`), how many end as `lines_not_matched`, how many are stopped because the supplier or its bank account cannot be confirmed (`vendor_unknown`, `bank_account_differs`), and how many land on "0 Look at by hand" for a reason that is really a missing station. *Gate: the tables are valid, the ten purchase orders agree, the counts and the updated challenge list are with Nano.*

**2. Compare with the known count.** Nano has 1,711 invoices already sorted into six classes (A to F in `SPEC.md`). Find that list and what population it is (question 6). If it can be run, compare class by class and label every difference: the prototype is wrong, the earlier sorting is wrong (show the SAP facts), or the two use different definitions (write down both). *Gate: every difference labelled and shown to Nano.*

**3. Daily run.** One command that refreshes the tables, runs `run.py` with `--previous` pointing at yesterday's results and leaves the workbook where Nano says. *Gate: three working days in a row without touching the code.*

**4. Show the team.** The accounts-payable team in India uses the workbook. Write down what they ignore, what they ask for and what they correct, and bring the list to Nano.

## Ways of working

- Before each phase, say in a few lines what you will do; after it, what you did, what you checked and how, and what is still unchecked.
- A claim that something is absent ("no such table", "that field is never filled") needs the search you ran and where you looked.
- Money goes through code (`Decimal`), never through mental arithmetic, and every number you report says where it comes from.
- Prefer the boring route: a file a person can already export by hand beats a clever script. Automate an export only after it works by hand.
- The prototype compares facts, with no tolerances. If the team needs one, it is a decision for Nano and the team.
- When the spec and reality disagree, do not bend the data to fit. Describe the case and propose the change.

## What to send back to the home computer

A short text file, safe to carry: the answered `OPEN_QUESTIONS.md` without real values, the challenge list, the discovery report, the mapping files you wrote (column names are fine; data is not), the counts of phases 1 and 2, and the changes to the design that Nano accepted.
