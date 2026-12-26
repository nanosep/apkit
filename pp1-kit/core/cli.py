"""Run the core on a folder of JSON tables.

    python -m core.cli --tables <folder> --out <results.json> [--config cfg.json]
"""
import argparse
import json
import sys
from pathlib import Path

from contracts.validate import SPEC, validate_table
from core.config import load_config
from core.normalize import InputError
from core.stations import OPTIONAL, REQUIRED, classify


def load_tables(folder):
    """Read <table>.json for every table; companies may be absent. classify() checks them against the contract."""
    folder, tables = Path(folder), {}
    if not folder.is_dir():
        raise InputError(f"folder not found: {folder}")
    for name in REQUIRED + OPTIONAL:
        path = folder / f"{name}.json"
        if not path.exists():
            if name in OPTIONAL:
                continue
            raise InputError(f"table {name}: file not found: {path}")
        try:
            tables[name] = json.loads(path.read_text(encoding="utf-8-sig"))
        except ValueError as e:
            raise InputError(f"table {name}: {path} is not valid JSON ({e})") from None
    return tables


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m core.cli", description="Decide the sheet of every document.")
    parser.add_argument("--tables", required=True, help="folder with the JSON tables")
    parser.add_argument("--out", required=True, help="results file to write")
    parser.add_argument("--config", help="JSON config file")
    args = parser.parse_args(argv)
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(errors="replace")
    try:
        config = load_config(args.config) if args.config else {}
        tables = load_tables(args.tables)
        problems = validate_table("invoices", tables["invoices"], max_problems=5)  # classify forgives older rows
        if problems:
            raise InputError("table invoices is not valid: " + "; ".join(problems))
        results = classify(tables, config)
        problems = validate_table("results", results, max_problems=5)
        if problems:
            raise InputError("the results do not follow the contract (a fault in the core): " + "; ".join(problems))
        text = json.dumps(results, ensure_ascii=False, indent=1) + "\n"
        Path(args.out).write_bytes(text.encode("utf-8"))
    except (InputError, OSError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    sheets = next(f["values"] for f in SPEC["results"]["fields"] if f["name"] == "sheet")
    for sheet in sheets:
        print(f"{sheet}: {sum(r['sheet'] == sheet for r in results)}")
    print(f"total: {len(results)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
