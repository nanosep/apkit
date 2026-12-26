"""One command: tables in, workbook out.

    python run.py --tables <folder> --out <folder> [--config cfg.json] [--previous results.json] [--answer answer.json]

<folder> holds the JSON tables of contracts/tables.json: invoices.json, po_items.json, po_history.json,
sap_invoices.json, vendors.json and, optionally, companies.json. A config.json in that folder is used when
--config is not given.

Writes into --out: results.json, the workbook (.xlsx), a preview (.html) and run_summary.json.
With --answer (a planted answer: rows of {doc_id, sheet, reason_code, shape}), it also compares the
results with it and exits 1 when any document differs.

This script never talks to SAP, to a mailbox or to a model: it only reads the tables it is given.
"""
import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from contracts.validate import validate_table  # noqa: E402

INPUT_TABLES = ["invoices", "po_items", "po_history", "sap_invoices", "vendors"]
OPTIONAL_TABLES = ["companies"]
SHEET_ORDER = ["A", "D", "C", "F", "E", "B", "3", "2", "1", "0"]


def load_tables(folder):
    tables = {}
    for name in INPUT_TABLES + OPTIONAL_TABLES:
        path = folder / f"{name}.json"
        if not path.is_file():
            if name in OPTIONAL_TABLES:
                continue
            raise SystemExit(f"STOP: {path} is missing")
        rows = json.loads(path.read_text(encoding="utf-8"))
        problems = validate_table(name, rows)
        if problems:
            shown = "\n  ".join(problems[:10])
            raise SystemExit(f"STOP: {path.name} does not have the shape of table '{name}':\n  {shown}")
        tables[name] = rows
    return tables


def compare_with_answer(results, answer):
    """Return (lines to print, number of differences)."""
    want = {a["doc_id"]: a for a in answer}
    got = {r["doc_id"]: r for r in results}
    lines, wrong = [], []
    for doc_id, a in want.items():
        r = got.get(doc_id)
        if r is None:
            wrong.append((doc_id, a, None))
        elif r["sheet"] != a["sheet"] or (a.get("reason_code") and r["reason_code"] != a["reason_code"]):
            wrong.append((doc_id, a, r))
    extra = [d for d in got if d not in want]
    by_sheet_want = Counter(a["sheet"] for a in want.values())
    by_sheet_ok = Counter(a["sheet"] for d, a in want.items() if d in got and got[d]["sheet"] == a["sheet"])
    lines.append("sheet  planted  same sheet")
    for s in SHEET_ORDER:
        if by_sheet_want.get(s):
            lines.append(f"  {s:4s} {by_sheet_want[s]:7d}  {by_sheet_ok.get(s, 0):7d}")
    lines.append(f"documents in the answer: {len(want)}; different: {len(wrong)}; results with no answer: {len(extra)}")
    if wrong:
        by_kind = Counter((a["sheet"], a.get("reason_code"), (r or {}).get("sheet"), (r or {}).get("reason_code"), a.get("shape"))
                          for _, a, r in wrong)
        lines.append("differences (planted sheet/reason -> got sheet/reason | shape : count)")
        for (ws, wr, gs, gr, shape), n in sorted(by_kind.items(), key=lambda kv: -kv[1])[:40]:
            lines.append(f"  {ws}/{wr} -> {gs}/{gr} | {shape} : {n}")
        lines.append("first examples: " + ", ".join(d for d, _, _ in wrong[:8]))
    return lines, len(wrong) + len(extra)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--tables", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--config")
    ap.add_argument("--previous", help="results.json of the previous run, for 'what changed'")
    ap.add_argument("--answer", help="planted answer to compare with")
    ap.add_argument("--name", default="PP1_worklists", help="base name of the workbook")
    a = ap.parse_args()

    from core.stations import classify
    from core.workbook import write_workbook
    try:
        from core.preview_html import write_preview
    except ImportError:  # the preview is a convenience, the workbook is the product
        write_preview = None

    folder, out = Path(a.tables), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    cfg_path = Path(a.config) if a.config else folder / "config.json"
    config = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.is_file() else {}
    previous = json.loads(Path(a.previous).read_text(encoding="utf-8")) if a.previous else None

    t0 = time.time()
    tables = load_tables(folder)
    t1 = time.time()
    results = classify(tables, config)
    t2 = time.time()
    problems = validate_table("results", results)
    if problems:
        shown = "\n  ".join(problems[:10])
        raise SystemExit(f"STOP: the core produced results that break the contract:\n  {shown}")
    if len(results) != len(tables["invoices"]):
        raise SystemExit(f"STOP: {len(tables['invoices'])} documents in, {len(results)} results out")

    (out / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    xlsx = out / f"{a.name}.xlsx"
    summary = write_workbook(results, xlsx, config, previous)
    if write_preview:
        write_preview(results, out / f"{a.name}.html", config, previous)
    t3 = time.time()

    counts = Counter(r["sheet"] for r in results)
    print(f"documents: {len(results)}   (load {t1 - t0:.1f}s, classify {t2 - t1:.1f}s, write {t3 - t2:.1f}s)")
    for s in SHEET_ORDER:
        print(f"  sheet {s}: {counts.get(s, 0)}")
    print(f"workbook: {xlsx}")

    exit_code = 0
    run_summary = {"documents": len(results), "per_sheet": {s: counts.get(s, 0) for s in SHEET_ORDER},
                   "seconds": {"load": round(t1 - t0, 2), "classify": round(t2 - t1, 2), "write": round(t3 - t2, 2)},
                   "workbook_summary": summary}
    if a.answer:
        lines, n_diff = compare_with_answer(results, json.loads(Path(a.answer).read_text(encoding="utf-8")))
        print("\n".join(lines))
        run_summary["answer_differences"] = n_diff
        exit_code = 1 if n_diff else 0
    (out / "run_summary.json").write_text(json.dumps(run_summary, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
