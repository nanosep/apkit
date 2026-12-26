"""Check that a table has the shape written in tables.json.

    python contracts/validate.py <table name> <file.json>     -> prints problems, exit 0 only if none
    from contracts.validate import validate_table              -> list of problem strings

A table is a list of row objects. Every field named in tables.json must be present in every row; extra keys are a
problem too, so that a typo cannot hide. This file has no dependency outside the standard library.
"""
import datetime
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = json.loads((HERE / "tables.json").read_text(encoding="utf-8"))
DECIMAL = re.compile(r"^-?\d+(\.\d+)?$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DATETIME = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$")


def _real_date(text):
    try:
        datetime.date.fromisoformat(text[:10])
        return True
    except ValueError:
        return False


def table_names():
    return [k for k in SPEC if not k.startswith("_")]


def _check_value(value, field, where, out):
    t = field["type"]
    if value is None:
        if not field.get("null"):
            out.append(f"{where}: null is not allowed")
        return
    if t == "str":
        if not isinstance(value, str):
            out.append(f"{where}: expected text, got {type(value).__name__}")
    elif t == "bool":
        if not isinstance(value, bool):
            out.append(f"{where}: expected true/false, got {value!r}")
    elif t == "int":
        if not isinstance(value, int) or isinstance(value, bool):
            out.append(f"{where}: expected a whole number, got {value!r}")
    elif t == "number":
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 <= value <= 1:
            out.append(f"{where}: expected a number from 0 to 1, got {value!r}")
    elif t == "decimal":
        if not isinstance(value, str) or not DECIMAL.match(value):
            out.append(f"{where}: expected a decimal written as text like \"1284.50\", got {value!r}")
    elif t == "date":
        if not isinstance(value, str) or not DATE.match(value) or not _real_date(value):
            out.append(f"{where}: expected a real date as YYYY-MM-DD, got {value!r}")
    elif t == "datetime":
        if not isinstance(value, str) or not DATETIME.match(value) or not _real_date(value):
            out.append(f"{where}: expected an ISO date-time, got {value!r}")
    elif t == "enum":
        if value not in field["values"]:
            out.append(f"{where}: {value!r} is not one of {field['values']}")
    elif t == "list[str]":
        if not isinstance(value, list) or any(not isinstance(x, str) for x in value):
            out.append(f"{where}: expected a list of texts")
    elif t == "list[obj]":
        if not isinstance(value, list):
            out.append(f"{where}: expected a list")
        else:
            for i, item in enumerate(value):
                _check_row(item, field["fields"], f"{where}[{i}]", out)
    elif t == "obj":
        if not isinstance(value, dict):
            out.append(f"{where}: expected an object")
    else:
        out.append(f"{where}: unknown type {t} in tables.json")


def _check_row(row, fields, where, out):
    if not isinstance(row, dict):
        out.append(f"{where}: expected an object")
        return
    names = [f["name"] for f in fields]
    for f in fields:
        if f["name"] not in row:
            out.append(f"{where}: field {f['name']} is missing")
        else:
            _check_value(row[f["name"]], f, f"{where}.{f['name']}", out)
    for k in row:
        if k not in names:
            out.append(f"{where}: unexpected field {k}")


def validate_table(name, rows, max_problems=50):
    """Return a list of problems (empty when the table is valid)."""
    if name not in SPEC or name.startswith("_"):
        return [f"unknown table {name}; known: {table_names()}"]
    spec = SPEC[name]
    out = []
    if not isinstance(rows, list):
        return [f"{name}: expected a list of rows"]
    for i, row in enumerate(rows):
        _check_row(row, spec["fields"], f"{name}[{i}]", out)
        if len(out) >= max_problems:
            out.append("... more problems not shown")
            return out
    key = spec.get("key") or []
    if key:
        seen = {}
        for i, row in enumerate(rows):
            if isinstance(row, dict) and all(k in row for k in key):
                k = tuple(row[x] for x in key)
                if k in seen:
                    out.append(f"{name}[{i}]: same {'+'.join(key)} as row {seen[k]}: {k}")
                seen.setdefault(k, i)
    return out


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 2
    name, path = argv[1], Path(argv[2])
    problems = validate_table(name, json.loads(path.read_text(encoding="utf-8")))
    for p in problems:
        print(p)
    print(f"{path.name}: {'VALID' if not problems else str(len(problems)) + ' problem(s)'} as table {name}")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
