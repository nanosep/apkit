# PP1 kit

A prototype that sorts the invoices of the accounts-payable mailbox into one Excel workbook: one sheet per kind of situation, each row with the reason, who has to act and the SAP facts that prove it. It reads; it never posts, changes or sends anything.

Built on 2026-12-24 on a computer without access to SAP, on invented data. `CLAUDE.md` is the brief for the work computer: question the design against real data, then connect it.

## What is inside

| Path | What it is |
|---|---|
| `SPEC.md` | The rules: seven questions, ten sheets, what each row must prove. The source of truth. |
| `contracts\` | The shape of the six input tables and of the result; `validate.py` checks a file against it. |
| `core\` | The classifier (`stations.py`), the workbook writer (`workbook.py`), an HTML preview, the reason sentences in Spanish and English. Needs only Python and `openpyxl`. |
| `reader\` | The step where a language model reads one document and returns a fixed structure (`prompt.txt`, `schema.json`, `read.py`). `EVAL.md` holds its accuracy on invented mail. |
| `adapters\lab\` | Turns the invented SAP of the home lab into the contract tables. |
| `adapters\work\` | For the work computer: a loader that turns exported SAP lists into the contract tables through mapping files (templates to confirm), and a read-only guard for any scripted contact with SAP. Never run against a real system yet. |
| `tools\discover.py` | Looks at a computer, changes nothing, and reports what is installed. |
| `demo\synthetic\` | An invented backlog of 2,305 documents with a planted answer (106 different situations), including 1,711 invoices with a purchase order in the six classes that were counted at work. |
| `demo\lab\` | 233 documents read from 179 invented emails, the invented SAP they belong to, and a cross-check against an older answer key (`CROSSCHECK.md`). |
| `tests\` | `python -m unittest discover -s tests` from this folder. |
| `OPEN_QUESTIONS.md` | What only the work computer can answer. |
| `docs\` | Three pages in Spanish: the idea (`estaciones.html`), the design (`arquitectura.html`) and what was built and proven (`resultado.html`). The first two are the initial plan; where they differ from `SPEC.md`, `SPEC.md` is right. |

## Three commands

For a person who wants to see it work on invented data. They are not a first step on the work computer: `CLAUDE.md` says where effort goes there.

```
python -m unittest discover -s tests
python run.py --tables demo\synthetic\data --out demo\synthetic\out --answer demo\synthetic\data\answer.json
python run.py --tables demo\lab\tables --out demo\lab\out
```

The second must end with `different: 0`. Each run writes a workbook (`.xlsx`), the same content as a page (`.html`) and `results.json` into `--out`.

To read emails with the model (costs a little, needs the `claude` command line):

```
python -m reader.read --input <folder with .eml files> --out invoices.json
```

## What is proven and what is not

Proven here: the classifier and an independently written answer sheet agree on every one of the 2,305 synthetic documents; an independent reviewer attacked the rules in four rounds and the rules were rewritten after each (on its invented scenarios, documents wrongly on the ready-to-post sheet fell from 18 % to under 4 %, while two thirds of what can truly be posted still gets there; `tests\test_core_review.py` holds that review); on invented mail with a known answer, 151 of the 153 documents that the seven questions cover landed where a senior specialist would put them, and the six documents on the ready-to-post sheet that the specialist would not post all need rules this prototype leaves out on purpose (`demo\lab\CROSSCHECK.md`).

Not proven: anything about real SAP data, real mail or real volumes. The mapping templates in `adapters\work\` are guesses about column names until someone looks at a real export. The reader was measured only on clean, invented documents written by the same family of model that reads them.
